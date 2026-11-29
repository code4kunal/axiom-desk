"""Swing options desk CLI: ranked defined-risk ideas for NSE index and stock options.

    axiom-swing scan  [--snapshot FILE] [--save-snapshot FILE] [--top N]
    axiom-swing watch [--snapshot FILE] [--every SECONDS] [--once]
    axiom-swing track RANK | untrack ID | paper

Read-only and paper only: no order endpoint is called anywhere. Live data needs DHAN_CLIENT_ID and
DHAN_ACCESS_TOKEN (or DHAN_TOKEN_FILE); without them pass --snapshot. Optional Telegram alerts read
TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID. Secrets are never printed or stored.
"""

import argparse
import http.client
import json
import math
import os
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from datetime import time as dtime
from pathlib import Path
from typing import Any, Protocol

from axiom_data.nse_calendar import is_trading_day
from axiom_data.vendors.dhan import (
    CHAIN_MIN_INTERVAL_S,
    Chain,
    DhanClient,
    DhanError,
    TokenProvider,
    parse_chain,
)
from axiom_options.metrics import max_pain, pcr
from axiom_options.swing import (
    ExitPlan,
    Expiry,
    Idea,
    OptLeg,
    allowed_kinds,
    candidates,
    check_exit,
    evaluate,
    iv_percentile,
    iv_rank,
    oi_walls,
    rank,
    risk_reversal_25,
    trend,
)
from axiom_options.vol import realized_vol, vrp
from axiom_quant.surface import Slice, fit_slice

from axiom_monitor.tick import IST, quotes_from, years_to_expiry

DEFAULT_CONFIG = Path(__file__).resolve().parents[2] / "swing.example.json"
STATE = Path.home() / ".axiom-monitor" / "swing.json"
OPEN, CLOSE = dtime(9, 15), dtime(15, 30)
TELEGRAM_API = "https://api.telegram.org/bot{token}/sendMessage"
DISCLAIMER = "Paper ideas from model numbers; not investment advice, not SEBI-registered research."


@dataclass(frozen=True, slots=True)
class Und:
    name: str
    scrip: int
    seg: str
    instrument: str
    lot: int
    vix_rank: bool  # IV rank from India VIX history instead of the local ATM IV history


@dataclass(frozen=True, slots=True)
class SwingConfig:
    rate: float
    vix: tuple[int, str, str] | None
    underlyings: tuple[Und, ...]
    dte_min: int
    dte_max: int
    max_expiries: int
    low_quality_spread: float
    alert_min_score: float


def load_config(path: Path) -> SwingConfig:
    raw = json.loads(path.read_text())
    v = raw.get("vix")
    return SwingConfig(
        rate=float(raw["rate"]),
        vix=(int(v["scrip"]), v["seg"], v["instrument"]) if v else None,
        underlyings=tuple(
            Und(
                u["name"],
                int(u["scrip"]),
                u["seg"],
                u["instrument"],
                int(u["lot"]),
                bool(u.get("vix_rank", False)),
            )
            for u in raw["underlyings"]
        ),
        dte_min=int(raw.get("dte_min", 14)),
        dte_max=int(raw.get("dte_max", 60)),
        max_expiries=int(raw.get("max_expiries", 2)),
        low_quality_spread=float(raw.get("low_quality_spread", 0.2)),
        alert_min_score=float(raw.get("alert_min_score", 0.05)),
    )


class Source(Protocol):
    synthetic: bool

    def expiries(self, u: Und) -> list[date]: ...
    def chain(self, u: Und, expiry: date) -> Chain: ...
    def closes(self, name: str, scrip: int, seg: str, instrument: str) -> list[float]: ...
    def iv_history(self, name: str) -> list[float]: ...


class SnapshotSource:
    """A saved scan: raw Dhan chain payloads, expiry lists and daily closes."""

    def __init__(self, path: Path) -> None:
        self.raw: dict[str, Any] = json.loads(path.read_text())
        self.synthetic = bool(self.raw.get("synthetic"))
        self.as_of = datetime.fromisoformat(self.raw["as_of"])

    def _u(self, name: str) -> dict[str, Any]:
        return self.raw["underlyings"][name]

    def expiries(self, u: Und) -> list[date]:
        return [date.fromisoformat(d) for d in self._u(u.name)["expiries"]]

    def chain(self, u: Und, expiry: date) -> Chain:
        return parse_chain(self._u(u.name)["chains"][expiry.isoformat()])

    def closes(self, name: str, scrip: int, seg: str, instrument: str) -> list[float]:
        return [float(c) for c in self.raw["closes"][name]]

    def iv_history(self, name: str) -> list[float]:
        return [float(x) for x in self.raw.get("iv_history", {}).get(name, [])]


class LiveSource:
    """DhanClient reads; records what it fetched so a scan can be saved as a snapshot."""

    synthetic = False

    def __init__(self, client: DhanClient, history: Path, today: date) -> None:
        self.client, self.history, self.today = client, history, today
        self._last_chain = -1e9
        self.record: dict[str, Any] = {"underlyings": {}, "closes": {}, "iv_history": {}}

    def _rec(self, name: str) -> dict[str, Any]:
        return self.record["underlyings"].setdefault(name, {"expiries": [], "chains": {}})

    def expiries(self, u: Und) -> list[date]:
        out = self.client.expiries(u.scrip, u.seg)
        self._rec(u.name)["expiries"] = [d.isoformat() for d in out]
        return out

    def chain(self, u: Und, expiry: date) -> Chain:
        # shortcut: Dhan allows one chain request per 3 s; the client spaces repeats of one key
        # only, so space every chain call here too. Parallel fetching would need a shared limiter.
        wait = CHAIN_MIN_INTERVAL_S - (time.monotonic() - self._last_chain)
        if wait > 0:
            time.sleep(wait)
        self._last_chain = time.monotonic()
        c = self.client.option_chain(u.scrip, u.seg, expiry)
        self._rec(u.name)["chains"][expiry.isoformat()] = to_payload(c)
        return c

    def closes(self, name: str, scrip: int, seg: str, instrument: str) -> list[float]:
        start = self.today - timedelta(days=400)
        out = self.client.daily_closes(scrip, seg, instrument, start, self.today + timedelta(1))
        self.record["closes"][name] = out
        return out

    def iv_history(self, name: str) -> list[float]:
        out = list(_read_json(self.history).get(name, {}).values())
        self.record["iv_history"][name] = out
        return out


def to_payload(c: Chain) -> dict[str, Any]:
    """Chain back to the Dhan response shape parse_chain reads, for snapshots."""
    oc = {
        f"{k:.6f}": {
            n.lower(): {
                "security_id": s.security_id,
                "top_bid_price": s.bid,
                "top_ask_price": s.ask,
                "last_price": s.ltp,
                "previous_close_price": s.prev_close,
                "oi": s.oi,
                "previous_oi": s.prev_oi,
                "volume": s.volume,
                "implied_volatility": s.broker_iv,
                "greeks": {"delta": s.broker_delta},
            }
            for n, s in sides.items()
        }
        for k, sides in c.strikes.items()
    }
    return {"data": {"last_price": c.spot, "oc": oc}}


def _read_json(path: Path) -> dict[str, Any]:
    try:
        out: dict[str, Any] = json.loads(path.read_text())
        return out
    except FileNotFoundError:
        return {}


def _write_json(path: Path, obj: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # unique tmp per write: `watch` and `track` in two shells never rename each other's file
    with tempfile.NamedTemporaryFile("w", dir=path.parent, suffix=".tmp", delete=False) as f:
        f.write(json.dumps(obj, indent=1, default=str))
    Path(f.name).replace(path)  # atomic: a crash mid-write never truncates the paper book


def clean_quotes(chain: Chain, lq: float) -> dict[tuple[float, bool], tuple[float, float]]:
    """(strike, is_call) -> (mid, half spread) for two-sided, traded, tight quotes only."""
    out: dict[tuple[float, bool], tuple[float, float]] = {}
    for k, sides in chain.strikes.items():
        for n, s in sides.items():
            if s.bid > 0 and s.ask >= s.bid and s.volume > 0:
                mid = (s.bid + s.ask) / 2
                if (s.ask - s.bid) / mid <= lq:
                    out[(k, n == "CE")] = (mid, (s.ask - s.bid) / 2)
    return out


def _r(x: float | None, nd: int = 4) -> float | None:
    return None if x is None or math.isnan(x) else round(x, nd)


def scan(src: Source, cfg: SwingConfig, now: datetime) -> dict[str, Any]:
    today = now.date()
    vix_closes: list[float] = []
    notes: list[str] = []
    if cfg.vix:
        try:
            vix_closes = src.closes("INDIA VIX", *cfg.vix)
        except (KeyError, OSError, ValueError, DhanError) as e:
            notes.append(f"India VIX: {e}")
    markets: dict[str, Any] = {}
    ideas: list[Idea] = []
    for u in cfg.underlyings:
        try:
            m, found = _underlying(src, cfg, u, now, today, vix_closes)
        except (KeyError, OSError, ValueError, DhanError) as e:
            notes.append(f"{u.name}: {e}")
            continue
        markets[u.name] = m
        ideas += found
    return {
        "as_of": now.isoformat(timespec="minutes"),
        "synthetic": src.synthetic,
        "india_vix": vix_closes[-1] if vix_closes else None,
        "markets": markets,
        "ideas": rank(ideas),
        "notes": notes,
    }


def _underlying(
    src: Source, cfg: SwingConfig, u: Und, now: datetime, today: date, vix: list[float]
) -> tuple[dict[str, Any], list[Idea]]:
    window = [e for e in src.expiries(u) if cfg.dte_min <= (e - today).days <= cfg.dte_max]
    closes = src.closes(u.name, u.scrip, u.seg, u.instrument)
    rvs = {w: realized_vol(closes, w) for w in (10, 20, 30)}
    exs: list[Expiry] = []
    chains: list[Chain] = []
    term: list[dict[str, Any]] = []
    for e in sorted(window)[: cfg.max_expiries]:
        chain = src.chain(u, e)
        t = years_to_expiry(e, now)
        fit = fit_slice(quotes_from(chain, cfg.low_quality_spread), t, cfg.rate)
        if not isinstance(fit, Slice):
            term.append({"expiry": e.isoformat(), "surface": fit.reason})
            continue
        exs.append(
            Expiry(
                e.isoformat(), (e - today).days, fit, clean_quotes(chain, cfg.low_quality_spread)
            )
        )
        chains.append(chain)
        term.append(
            {"expiry": e.isoformat(), "dte": (e - today).days, "atm_iv": _r(fit.iv(fit.forward))}
        )
    if not exs:
        raise ValueError(f"no fitted expiry within {cfg.dte_min}-{cfg.dte_max} DTE: {term}")
    front, chain = exs[0], chains[0]
    atm = front.slice.iv(front.slice.forward)
    if u.vix_rank and vix:
        hist, now_iv, src_name = vix[-253:-1], vix[-1], "India VIX 1y"
    else:
        hist, now_iv, src_name = src.iv_history(u.name)[-252:], atm, "local ATM IV"
    ivr, ivp = iv_rank(now_iv, hist), iv_percentile(now_iv, hist)
    v = vrp(atm, rvs[20])
    kinds = allowed_kinds(v, ivr)
    direction = trend(closes)
    rows = [(k, n, s.oi, s.prev_oi) for k, sides in chain.strikes.items() for n, s in sides.items()]
    walls = oi_walls(rows)
    exp0 = date.fromisoformat(front.label)
    p = pcr(chain, exp0, now)
    market = {
        "spot": chain.spot,
        "forward": round(front.slice.forward, 2),
        "atm_iv": _r(atm),
        "rv": {str(w): _r(x) for w, x in rvs.items()},
        "vrp": _r(v),
        "iv_rank": _r(ivr, 1),
        "iv_pctile": _r(ivp, 1),
        "iv_rank_source": f"{src_name} (n={len(hist)})",
        "rr25": _r(risk_reversal_25(front.slice)),
        "term": term,
        "pcr_oi": _r(p.by_oi, 3),
        "max_pain": max_pain(chain, exp0, now).strike,
        "walls": {k: [(w.strike, w.oi, w.change) for w in ws] for k, ws in walls.items()},
        "trend": direction,
        "regime": sorted(kinds) or ["stand aside"],
    }
    found: list[Idea] = []
    for i, ex in enumerate(exs):
        back = exs[i + 1] if i + 1 < len(exs) else None
        for kind, name, legs in candidates(ex, u.lot, back, direction, kinds):
            idea = evaluate(u.name, kind, name, legs, ex, list(rvs.values()), cfg.rate)
            if idea:
                found.append(idea)
    return market, found


def render(rep: dict[str, Any], top: int) -> str:
    out: list[str] = []
    tag = " [SYNTHETIC SNAPSHOT: not market data]" if rep["synthetic"] else ""
    out.append(f"Swing options desk  as of {rep['as_of']}{tag}")
    if rep["india_vix"] is not None:
        out.append(f"India VIX {rep['india_vix']:.2f}")
    for name, m in rep["markets"].items():
        rv = m["rv"]
        out.append(
            f"\n{name}  spot {m['spot']:,.2f}  fwd {m['forward']:,.2f}  trend {m['trend']:+d}"
            f"  regime {','.join(m['regime'])}"
        )
        out.append(
            f"  ATM IV {_pct(m['atm_iv'])}  RV10/20/30 {_pct(rv['10'])}/{_pct(rv['20'])}/"
            f"{_pct(rv['30'])}  VRP {_pts(m['vrp'])}  IVR {m['iv_rank']}  IVP {m['iv_pctile']}"
            f"  ({m['iv_rank_source']})"
        )
        term = "  ".join(
            f"{t['expiry']}:{_pct(t['atm_iv'])}" if "atm_iv" in t else f"{t['expiry']}:n/a"
            for t in m["term"]
        )
        out.append(f"  RR25 {_pts(m['rr25'])}  term {term}")
        w = m["walls"]
        out.append(
            f"  PCR(OI) {m['pcr_oi']}  max pain {m['max_pain']:g}"
            f"  call walls {_walls(w['CE_oi'])}  put walls {_walls(w['PE_oi'])}"
        )
        out.append(
            f"  OI adds: calls {_walls(w['CE_change'], 2)}  puts {_walls(w['PE_change'], 2)}"
        )
    ideas: list[Idea] = rep["ideas"][:top]
    out.append(
        f"\nRanked swing ideas ({len(rep['ideas'])} with positive EV at RV; top {len(ideas)})"
    )
    if not ideas:
        out.append("  none: no structure has positive expected value at realised vol")
    for n, i in enumerate(ideas, 1):
        pr = i.profile
        cd = f"credit {i.credit:,.0f}" if i.credit >= 0 else f"debit {-i.credit:,.0f}"
        out.append(
            f"\n#{n} {i.underlying} {i.name} ({i.kind})  exp {i.expiry} ({i.dte} DTE)"
            f"  score {i.score:.3f}"
        )
        out += [f"    {leg.label} @ {leg.premium:.2f}" for leg in i.legs]
        be = ", ".join(f"{b:,.1f}" for b in pr.breakevens)
        out.append(
            f"    {cd}  max profit {pr.max_profit:,.0f}  max loss {pr.max_loss:,.0f}  BE {be}"
        )
        out.append(
            f"    PoP {pr.pop:.0%} (IV) / {i.pop_rv:.0%} (RV)  EV@RV {i.ev_rv:,.0f} net of spread"
            f"  margin ~{i.margin:,.0f} (est.)"
        )
        p = i.plan
        out.append(
            f"    exit: TP +{p.take_profit:,.0f}  SL -{p.stop_loss:,.0f}  by {p.exit_dte} DTE"
            + (f"  adjust |delta|>{p.adjust_delta}" if p.adjust_delta else "")
        )
        out += [f"      - {x}" for x in p.notes]
    for x in rep["notes"]:
        out.append(f"note: {x}")
    out.append(f"\n{DISCLAIMER}")
    return "\n".join(out)


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{100 * x:.1f}%"


def _pts(x: float | None) -> str:
    return "n/a" if x is None else f"{100 * x:+.1f}pt"


def _walls(ws: list[tuple[float, float, float]], col: int = 1) -> str:
    return ",".join(f"{w[0]:g}({w[col] / 1e5:.1f}L)" for w in ws)


# ---- paper book and alerts ----


def idea_to_json(i: Idea) -> dict[str, Any]:
    return {**asdict(i), "key": i.key}


def _legs(d: dict[str, Any]) -> list[OptLeg]:
    return [OptLeg(**x) for x in d["legs"]]


def _plan(d: dict[str, Any]) -> ExitPlan:
    p = dict(d["plan"])
    p["notes"] = tuple(p["notes"])
    return ExitPlan(**p)


def mark(
    pos: dict[str, Any], src: Source, cfg: SwingConfig, now: datetime
) -> tuple[float, int, list[float]]:
    """(P&L, DTE to nearest leg expiry, short legs' |delta|) at current chain mids."""
    u = next(x for x in cfg.underlyings if x.name == pos["underlying"])
    legs = _legs(pos)
    chains: dict[str, Chain] = {}
    pnl, shorts = 0.0, list[float]()
    for leg in legs:
        if leg.expiry not in chains:
            chains[leg.expiry] = src.chain(u, date.fromisoformat(leg.expiry))
        chain = chains[leg.expiry]
        s = chain.strikes[leg.strike]["CE" if leg.is_call else "PE"]
        mid = (s.bid + s.ask) / 2 if s.bid > 0 and s.ask >= s.bid else s.ltp
        pnl += leg.qty * (mid - leg.premium)
        if leg.qty < 0:
            t = years_to_expiry(date.fromisoformat(leg.expiry), now)
            fit = fit_slice(quotes_from(chain, cfg.low_quality_spread), t, cfg.rate)
            d = (
                fit.greeks(leg.strike, leg.is_call).delta
                if isinstance(fit, Slice)
                else s.broker_delta
            )
            shorts.append(abs(d))
    dte = min((date.fromisoformat(x.expiry) - now.date()).days for x in legs)
    return pnl, dte, shorts


def telegram(text: str, environ: Mapping[str, str] = os.environ) -> None:
    tok, chat = environ.get("TELEGRAM_BOT_TOKEN"), environ.get("TELEGRAM_CHAT_ID")
    if not (tok and chat):
        return
    body = urllib.parse.urlencode({"chat_id": chat, "text": text[:4000]}).encode()
    try:
        with urllib.request.urlopen(TELEGRAM_API.format(token=tok), data=body, timeout=10):
            pass
    # InvalidURL (a token with whitespace) quotes the URL, token included: caught and redacted
    except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
        print(f"telegram send failed: {str(e).replace(tok, '<redacted>')}", file=sys.stderr)


def watch_pass(
    src: Source,
    cfg: SwingConfig,
    now: datetime,
    state: dict[str, Any],
    alert: Callable[[str], None],
) -> dict[str, Any]:
    """One scan: alert setups not yet alerted today, and paper positions that hit an exit."""
    rep = scan(src, cfg, now)
    day = now.date().isoformat()
    seen: list[str] = state.setdefault("alerted", {}).setdefault(day, [])
    state["alerted"] = {day: seen}  # keep today only
    for n, i in enumerate(rep["ideas"], 1):
        if i.score >= cfg.alert_min_score and i.key not in seen:
            seen.append(i.key)
            legs = "; ".join(f"{x.label}@{x.premium:.2f}" for x in i.legs)
            alert(
                f"SETUP #{n} {i.underlying} {i.name} {i.expiry}: {legs}"
                f" | max P {i.profile.max_profit:,.0f} / max L {i.profile.max_loss:,.0f}"
                f" | PoP {i.profile.pop:.0%} | score {i.score:.3f}"
            )
    for pid, pos in state.get("paper", {}).items():
        try:
            pnl, dte, shorts = mark(pos, src, cfg, now)
        except (KeyError, OSError, ValueError, StopIteration, DhanError) as e:
            alert(f"PAPER {pid}: cannot mark ({e})")
            continue
        pos["last"] = {"time": now.isoformat(timespec="minutes"), "pnl": round(pnl, 2), "dte": dte}
        hits = check_exit(_plan(pos), pnl, dte, shorts)
        fired = pos.setdefault("fired", [])
        new = [h for h in hits if h.split(":")[0] not in fired]
        if new:
            fired += [h.split(":")[0] for h in new]
            alert(f"EXIT {pid} {pos['underlying']} {pos['name']}: " + "; ".join(new))
    state["last_scan"] = [idea_to_json(i) for i in rep["ideas"]]
    return rep


def merge_pass(disk: dict[str, Any], ran: Mapping[str, Any]) -> dict[str, Any]:
    """A pass's results onto the state file as it is now: a `track`/`untrack` run while the
    pass was scanning keeps its paper positions; only marks of still-open ones are copied."""
    for k in ("alerted", "last_scan"):
        if k in ran:
            disk[k] = ran[k]
    for pid, pos in disk.get("paper", {}).items():
        for k in ("last", "fired"):
            if k in ran.get("paper", {}).get(pid, {}):
                pos[k] = ran["paper"][pid][k]
    return disk


def market_open(now: datetime) -> bool:
    return is_trading_day(now.date()) and OPEN <= now.time() <= CLOSE


def _source(args: argparse.Namespace, today: date) -> tuple[Source, datetime]:
    if args.snapshot:
        s = SnapshotSource(Path(args.snapshot))
        return s, s.as_of
    client_id = os.environ.get("DHAN_CLIENT_ID", "")
    try:
        tokens = TokenProvider.from_env()
    except ValueError:
        sys.exit(
            "set DHAN_CLIENT_ID and DHAN_ACCESS_TOKEN (or DHAN_TOKEN_FILE), or pass --snapshot"
        )
    if not client_id:
        sys.exit("set DHAN_CLIENT_ID, or pass --snapshot")
    return LiveSource(
        DhanClient(client_id, tokens), STATE.with_name("swing-iv.json"), today
    ), datetime.now(IST)


def _save_iv(src: Source, rep: dict[str, Any], now: datetime) -> None:
    if not isinstance(src, LiveSource):
        return
    hist = _read_json(src.history)
    for name, m in rep["markets"].items():
        if m["atm_iv"] is not None:
            hist.setdefault(name, {})[now.date().isoformat()] = m["atm_iv"]
    _write_json(src.history, hist)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="axiom-swing", description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--config", default=str(DEFAULT_CONFIG))
    ap.add_argument("--state", default=str(STATE))
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("scan", "watch"):
        p = sub.add_parser(name)
        p.add_argument("--snapshot", help="saved scan JSON instead of live Dhan data")
        p.add_argument("--top", type=int, default=8)
        if name == "scan":
            p.add_argument("--save-snapshot", help="write the live data used to this file")
        else:
            p.add_argument("--every", type=float, default=300.0)
            p.add_argument("--once", action="store_true")
    sub.add_parser("track").add_argument("rank", type=int)
    sub.add_parser("untrack").add_argument("id")
    sub.add_parser("paper")
    args = ap.parse_args(argv)
    cfg = load_config(Path(args.config))
    state_path = Path(args.state)
    state = _read_json(state_path)

    if args.cmd == "track":
        last = state.get("last_scan", [])
        if not 1 <= args.rank <= len(last):
            sys.exit(f"rank {args.rank} not in the last scan ({len(last)} ideas); run scan first")
        pid = f"P{len(state.get('paper', {})) + 1}-{datetime.now(IST):%m%d%H%M}"
        state.setdefault("paper", {})[pid] = last[args.rank - 1]
        _write_json(state_path, state)
        print(f"paper position {pid} opened (no order sent): {last[args.rank - 1]['key']}")
        return
    if args.cmd == "untrack":
        if state.get("paper", {}).pop(args.id, None) is None:
            sys.exit(f"no paper position {args.id}")
        _write_json(state_path, state)
        print(f"paper position {args.id} closed")
        return
    if args.cmd == "paper":
        for pid, pos in state.get("paper", {}).items():
            print(pid, pos["key"], pos.get("last", "not marked yet"))
        return

    src, now = _source(args, datetime.now(IST).date())
    if args.cmd == "scan":
        rep = scan(src, cfg, now)
        state["last_scan"] = [idea_to_json(i) for i in rep["ideas"]]
        _write_json(state_path, state)
        _save_iv(src, rep, now)
        if args.save_snapshot and isinstance(src, LiveSource):
            _write_json(
                Path(args.save_snapshot),
                {"synthetic": False, "as_of": now.isoformat(), **src.record},
            )
        print(render(rep, args.top))
        return

    def alert(msg: str) -> None:
        print(f"[{datetime.now(IST):%H:%M:%S}] ALERT {msg}", flush=True)
        telegram(msg)

    while True:
        if args.snapshot or market_open(now):
            state = _read_json(state_path)  # pick up track/untrack since the last pass
            rep = watch_pass(src, cfg, now, state, alert)
            state = merge_pass(_read_json(state_path), state)
            _write_json(state_path, state)
            _save_iv(src, rep, now)
            print(
                f"[{now:%H:%M}] pass ok: {len(rep['ideas'])} ideas,"
                f" {len(state.get('paper', {}))} paper",
                flush=True,
            )
        else:
            print(f"[{now:%H:%M}] market closed; sleeping", flush=True)
        if args.once:
            return
        time.sleep(args.every)
        now = datetime.now(IST)
        if not args.snapshot:
            src, now = _source(args, now.date())  # fresh record each pass


if __name__ == "__main__":
    main()
