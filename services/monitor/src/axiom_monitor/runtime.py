"""The long-running monitor: feed events in, one compute loop, a snapshot, an outbox, a state file.

Read-only: nothing here places, changes or suggests an order. The feed thread only records prices
and builds 5-minute spot bars; every number is computed in the loop's pass. Each pass writes the
snapshot (served by /state, a pure read) and appends new guard alerts, insights and status
messages to the outbox (drained by /tick with a cursor). Outbox, alert book, insight holds and
the straddle reference are saved to the state file after each pass and after each acknowledgement,
so a restart re-sends only what n8n never acknowledged.
"""

import json
import os
import threading
import time as monotonic_clock
import traceback
from collections.abc import Callable
from dataclasses import asdict, replace
from datetime import date, datetime, time, timedelta
from typing import Any, Protocol

from axiom_chartmath.bars import Bar
from axiom_chartmath.indicators import compute
from axiom_data.nse_calendar import is_trading_day, previous_trading_day
from axiom_data.vendors import dhan
from axiom_data.vendors.dhan import DhanError
from axiom_data.vendors.dhan_feed import (
    Event,
    FeedState,
    Full,
    OpenInterest,
    PrevClose,
    Status,
    Ticker,
)
from axiom_data.vendors.dhan_feed import Quote as FeedQuote
from axiom_data.vendors.dhan_master import Contract, near_next_future
from axiom_data.vendors.nse_participant import (
    PARTICIPANTS,
    FetchResult,
    FetchStatus,
    ParticipantRow,
    change,
    fetch_day,
)
from axiom_options.guards import AlertBook
from axiom_options.insights import RULES, Inputs, InsightBook
from axiom_options.metrics import FutureQuote, basis, futures_buildup, locked_straddle, straddle

from axiom_monitor.config import Config
from axiom_monitor.tick import CLOSE, IST, DataSource, Monitor, quotes_from


class Source(DataSource, Protocol):
    """DataSource plus the history calls; DhanClient satisfies it."""

    def daily_bars(
        self, security_id: int, seg: str, instrument: str, start: date, end: date
    ) -> list[dhan.Bar]: ...
    def intraday_5m(
        self, security_id: int, seg: str, instrument: str, start: date, end: date
    ) -> list[dhan.Bar]: ...


OPEN = time(9, 15)
REF_AT = time(9, 20)  # the straddle reference locks at the first clean ATM mid from here
REF_LIVE_FOR = timedelta(minutes=5)  # after this a missing reference comes from trade history
EOD_FROM, EOD_TO = time(19, 0), time(22, 0)  # participant OI fetch window
EOD_EVERY = timedelta(minutes=10)
BAR = timedelta(minutes=5)
DAILY_DAYS = 900  # calendar days back: about 600 sessions, past the slow line's 300-bar warm-up
INTRADAY_DAYS = 14  # calendar days back: 8 sessions of 5-minute bars, the same warm-up
INTRADAY_SESSIONS, SERVED_SESSIONS = 8, 4
ATM_STRIKES = 10  # chain strikes each side of ATM put on the feed

OFF_TAIL = "Numbers and guards are off until it clears."
OFF_TEXT = {
    "feed_stale": "Live feed stale: no price from Dhan for {stale:g} s during market hours. "
    + OFF_TAIL,
    "token_expired": "Dhan token expired (feed code {code}): numbers and guards are off until "
    "a new token is written to DHAN_TOKEN_FILE.",
    "subscription_lapsed": "Dhan Data API subscription lapsed (feed code 806): numbers and "
    "guards are off until it is renewed and the monitor restarted.",
    "feed_halted": "Dhan live feed stopped with final code {code}: numbers and guards are off "
    "until the monitor is restarted.",
}
BACK_TEXT = "Live feed back: numbers and guards are running again."


def _bar(b: dhan.Bar) -> Bar:
    return Bar(b.ts, b.open, b.high, b.low, b.close, b.volume)


def _bucket(t: datetime) -> datetime:
    t = t.astimezone(IST)
    m = t.hour * 60 + t.minute - (OPEN.hour * 60 + OPEN.minute)
    start = OPEN.hour * 60 + OPEN.minute + m // 5 * 5
    return t.replace(hour=start // 60, minute=start % 60, second=0, microsecond=0)


def _day(b: Bar) -> date:
    return b.ts.astimezone(IST).date()


def _bar_json(b: Bar) -> dict[str, Any]:
    return {
        "t": b.ts.isoformat(),
        "o": b.open,
        "h": b.high,
        "l": b.low,
        "c": b.close,
        "v": b.volume,
    }


def _round(x: float | None, nd: int = 2) -> float | None:
    return None if x is None else round(x, nd)


class Runtime:
    def __init__(
        self,
        source: Source,
        config: Config,
        *,
        contracts: dict[int, Contract] | None = None,
        participant: Callable[[date], FetchResult] = fetch_day,
        wall: Callable[[], datetime] = lambda: datetime.now(IST),
        mono: Callable[[], float] = monotonic_clock.monotonic,
    ) -> None:
        self.source = source
        self.config = config
        self.u = config.underlyings[0]  # shortcut: the runtime follows one underlying (Nifty)
        self.contracts = contracts or {}
        self.participant = participant
        self.wall = wall
        self.mono = mono
        self.monitor = Monitor(source, config)
        self.insights = InsightBook(config.insight_rules)
        self._lock = threading.Lock()
        self.outbox: list[dict[str, Any]] = []
        # seeded from the clock so a lost state file never reuses a cursor n8n already holds
        self.seq = int(wall().timestamp() * 1000)
        self.ref: dict[str, Any] | None = None
        self.participant_done: date | None = None
        self.off: str | None = None
        self._pt_late_told: date | None = None
        self._pt_view: dict[str, Any] | None = None
        self._load()
        self._alerts_saved = self._alerts_rows()  # copied in the loop thread, which owns the book
        self.snapshot: dict[str, Any] = {}
        self.prices: dict[int, dict[str, float]] = {}
        self.last_packet: datetime | None = None
        self.feed_state: FeedState | None = None
        self.feed_code: int | None = None
        self.bars5: list[Bar] = []
        self.forming: Bar | None = None
        self.daily: list[Bar] = []
        self.started: datetime | None = None
        self.last_pass_wall: datetime | None = None
        self.last_pass_mono: float | None = None
        self._loop_started: float | None = None
        self.loop_error: str | None = None
        self._thread: threading.Thread | None = None
        self._trading: tuple[date, bool] | None = None
        self._near_next: tuple[date, tuple[Contract, Contract] | LookupError] | None = None
        self._last_saved: str | None = None
        self._evaluated_until: datetime | None = None
        self._ref_retry: datetime | None = None
        self._pt_next: datetime | None = None
        self._pt_rows: dict[date, dict[str, ParticipantRow]] = {}
        self._start_errors: list[str] = []
        self._told_errors: set[tuple[date, str]] = set()
        self._saved_seq = self.seq  # /tick serves only items already in the state file
        self._grace_from: datetime | None = None

    def _load(self) -> None:
        path = self.config.state_file
        if not path.exists():
            return
        raw: dict[str, Any] = json.loads(path.read_text())  # a corrupt file stops the start
        self.seq = int(raw["seq"])
        self.outbox = list(raw["outbox"])
        self.monitor.alerts = AlertBook(
            self.config.limits.escalation,
            {(str(g), str(s)): float(v) for g, s, v in raw["alerts"]},
        )
        self.insights = InsightBook.from_json(
            json.dumps(raw["insights"]), self.config.insight_rules
        )
        self.ref = raw.get("straddle_ref")
        done = raw.get("participant_done")
        self.participant_done = date.fromisoformat(done) if done else None
        self.off = raw.get("off")
        late = raw.get("participant_late_told")
        self._pt_late_told = date.fromisoformat(late) if late else None
        self._pt_view = raw.get("participant_view")

    def _alerts_rows(self) -> list[list[Any]]:
        active: dict[tuple[str, str], float] = asdict(self.monitor.alerts)["_active"]
        return [[g, s, v] for (g, s), v in sorted(active.items())]

    def _save(self) -> None:
        path = self.config.state_file
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "seq": self.seq,
            "outbox": self.outbox,
            "alerts": self._alerts_saved,
            "insights": json.loads(self.insights.to_json()),
            "straddle_ref": self.ref,
            "participant_done": None
            if self.participant_done is None
            else self.participant_done.isoformat(),
            "off": self.off,
            "participant_view": self._pt_view,
            "participant_late_told": None
            if self._pt_late_told is None
            else self._pt_late_told.isoformat(),
        }
        text = json.dumps(data, sort_keys=True)
        if text != self._last_saved:
            tmp = path.with_suffix(".tmp")
            tmp.write_text(text)
            os.replace(tmp, path)
            self._last_saved = text
        self._saved_seq = self.seq

    def _push(self, now: datetime, kind: str, text: str, **extra: Any) -> None:
        self.seq += 1
        self.outbox.append(
            {"seq": self.seq, "kind": kind, "at": now.isoformat(timespec="seconds"), "text": text}
            | extra
        )

    def start(self, now: datetime) -> None:
        """Load daily and 5-minute history so both Kalman lines start past their warm-up."""
        self.started = now
        self._is_trading(now.date())  # the feed thread reads this cache, never the calendar
        u = self.u
        try:
            got = self.source.daily_bars(
                u.scrip, u.seg, u.instrument, now.date() - timedelta(days=DAILY_DAYS), now.date()
            )
            self.daily = [_bar(b) for b in got]
        except (DhanError, OSError, ValueError) as e:
            self._start_errors.append(f"daily history: {e}")
        self._fill(now)
        if self.bars5:
            self._evaluated_until = self.bars5[-1].ts + BAR

    def _fill(self, now: datetime) -> None:
        """Merge 5-minute history for the last sessions; closed history bars beat feed bars."""
        u = self.u
        try:
            got = self.source.intraday_5m(
                u.scrip, u.seg, u.instrument, now.date() - timedelta(days=INTRADAY_DAYS), now.date()
            )
        except (DhanError, OSError, ValueError) as e:
            self._start_errors.append(f"5-minute history: {e}")
            return
        with self._lock:
            # a feed bar cut short by sleep or an outage is incomplete; Dhan's closed bar is not
            merged = {b.ts: b for b in self.bars5}
            merged |= {b.ts: b for b in (_bar(x) for x in got) if b.ts + BAR <= now}
            bars = sorted(merged.values(), key=lambda b: b.ts)
            keep = sorted({_day(b) for b in bars})[-INTRADAY_SESSIONS:]
            self.bars5 = [b for b in bars if _day(b) in keep]

    def instruments(self) -> list[tuple[str, int]]:
        """Spot, near and next futures, the user's legs and the chain strikes near ATM."""
        u = self.u
        out: list[tuple[str, int]] = [(u.seg, u.scrip)]
        today = (self.started or self.wall()).date()
        out += [("NSE_FNO", c.security_id) for c in self._futures(today)]
        out += [(leg.segment, leg.security_id) for leg in self.monitor.legs]
        nearest = self.monitor.nearest.get(u.name)
        if nearest is not None:
            chain = nearest[1]
            band = ATM_STRIKES * u.strike_step
            for k, sides in sorted(chain.strikes.items()):
                if abs(k - chain.spot) <= band:
                    out += [("NSE_FNO", s.security_id) for s in sides.values()]
        return list(dict.fromkeys(out))

    def _futures(self, day: date) -> list[Contract]:
        """Near and next month futures; none without a scrip master (each pass says so)."""
        try:
            return list(self._near_next_future(day))
        except LookupError:
            return []

    def _near_next_future(self, day: date) -> tuple[Contract, Contract]:
        if self._near_next is None or self._near_next[0] != day:
            try:
                found: tuple[Contract, Contract] | LookupError = near_next_future(
                    self.contracts, self.u.name, day
                )
            except LookupError as e:
                found = e
            self._near_next = (day, found)
        if isinstance(self._near_next[1], LookupError):
            raise self._near_next[1]
        return self._near_next[1]

    def _is_trading(self, day: date) -> bool:
        if self._trading is None or self._trading[0] != day:
            self._trading = (day, is_trading_day(day))
        return self._trading[1]

    def _in_session(self, t: datetime) -> bool:
        cached = self._trading
        return (
            cached is not None
            and cached[0] == t.date()
            and cached[1]
            and OPEN <= t.astimezone(IST).time() < CLOSE
        )

    def on_event(self, ev: Event) -> None:
        """Feed-thread callback: record prices and status, build 5-minute spot bars."""
        with self._lock:
            if isinstance(ev, Status):
                renewed = ev.state is not FeedState.WAIT_TOKEN
                if self.feed_state is FeedState.WAIT_TOKEN and renewed:
                    # a renewed token: give the feed time to reconnect
                    self._grace_from = self.wall()
                self.feed_state, self.feed_code = ev.state, ev.code
                return
            t = self.wall()
            self.last_packet = t
            p = self.prices.setdefault(ev.security_id, {})
            if isinstance(ev, PrevClose):
                p["prev_close"], p["prev_oi"] = ev.prev_close, float(ev.prev_oi)
            elif isinstance(ev, OpenInterest):
                p["oi"] = float(ev.oi)
            elif isinstance(ev, Ticker | FeedQuote):
                p["ltp"], p["at"] = ev.ltp, t.timestamp()
                if isinstance(ev, Full):
                    p["oi"] = float(ev.oi)
                if ev.security_id == self.u.scrip and self._in_session(t):
                    self._on_spot(t, ev.ltp)

    def _on_spot(self, t: datetime, px: float) -> None:
        b = _bucket(t)
        f = self.forming
        if f is not None and f.ts == b:
            self.forming = replace(f, high=max(f.high, px), low=min(f.low, px), close=px)
            return
        if f is not None:
            self._close_forming()
        self.forming = Bar(b, px, px, px, px, 0.0)

    def _close_forming(self) -> None:
        f = self.forming
        self.forming = None
        if f is not None and all(b.ts != f.ts for b in self.bars5[-3:]):
            self.bars5.append(f)

    def _off_reason(self, now: datetime, in_session: bool) -> str | None:
        if self.feed_state is FeedState.HALTED:
            return "subscription_lapsed" if self.feed_code == 806 else "feed_halted"
        if self.feed_state is FeedState.WAIT_TOKEN:
            return "token_expired"
        if (
            self.off is not None
            and self.last_packet is None
            and (in_session or self.off != "feed_stale")
        ):
            return self.off  # restored from the state file: only a packet proves the feed is back
        if in_session:
            base = self.last_packet or self.started or now
            base = max(base, datetime.combine(now.date(), OPEN, IST), self._grace_from or base)
            if (now - base).total_seconds() >= self.config.feed_stale_s:
                return "feed_stale"
        return None

    def step(self, now: datetime) -> None:
        """One compute pass at wall time `now`."""
        today = now.date()
        trading = self._is_trading(today)
        in_session = self._in_session(now)
        once = list(self._start_errors)
        self._start_errors.clear()
        with self._lock:
            prev = self.last_pass_wall
            wake = prev is not None and (now - prev).total_seconds() >= self.config.sleep_gap_s
            if wake and prev is not None:
                self._grace_from = now  # the feed reconnects after a wake: no stale message yet
                self._push(
                    now,
                    "status",
                    f"Laptop asleep from {prev:%H:%M} to {now:%H:%M} IST ({prev:%d %b}): numbers "
                    "and guards were off. Missed 5-minute bars are being refilled from Dhan.",
                    status="wake",
                )
            reason = self._off_reason(now, in_session)
            refill = wake
            if reason != self.off:
                if reason is not None:
                    text = OFF_TEXT[reason].format(
                        code=self.feed_code, stale=self.config.feed_stale_s
                    )
                    self._push(now, "status", text, status=reason)
                else:
                    refill = True  # bars missed while off, even when the close ends a stale feed
                    if in_session or self.off != "feed_stale":  # the close is not a recovery
                        self._push(now, "status", BACK_TEXT, status="feed_back")
                self.off = reason
            if self.forming is not None and now >= self.forming.ts + BAR:
                self._close_forming()
        snap = self.monitor.tick(now, guards=self.off is None)
        if refill and trading:
            self._fill(now)
        once += self._reference(now, trading)
        once += self._participant_pass(now)
        with self._lock:
            # a one-pass error leaves the snapshot before n8n polls: queue it, once per text a day
            for e in once:
                if (today, e) not in self._told_errors:
                    self._told_errors.add((today, e))
                    self._push(now, "status", f"Monitor error: {e}", status="error")
            market = snap["market"].get(self.u.name, {})
            errors = self._feed_numbers(now, market)  # one-pass errors go to the outbox only
            self._locked(now, market)
            trend = self._trend()
            for a in snap["alerts_new"]:
                self._push(now, "alert", a["text"], guard=a["guard"], scope=a["scope"])
            if trading and self.off is None:
                self._daily_close(now)
                self._evaluate(now, market, trend, snap)
            snap["errors"] = snap["errors"] + errors
            snap["ok"] = not snap["errors"]
            snap["market"] = market
            snap["trend"] = {tf: v["now"] for tf, v in trend.items()}
            snap["session"] = "open" if in_session else "closed" if trading else "holiday"
            snap["feed"] = None if self.feed_state is None else str(self.feed_state)
            snap["participant"] = self._pt_view
            del snap["alerts_new"]
            self.snapshot = snap
            self.last_pass_wall = now
            self.last_pass_mono = self.mono()
            self._alerts_saved = self._alerts_rows()
            self._save()

    def _reference(self, now: datetime, trading: bool) -> list[str]:
        """Lock the straddle strike at the first clean ATM mid from 09:20, or fill it late."""
        today = now.date()
        start = datetime.combine(today, REF_AT, IST)
        nearest = self.monitor.nearest.get(self.u.name)
        if not trading or now < start or nearest is None:
            return []
        if self._ref_retry is not None and now < self._ref_retry:
            return []
        if self.ref is not None and self.ref["day"] == today.isoformat():
            return []
        expiry, chain = nearest
        # running at 09:20: wait for a clean mid; history is only for a start after the window
        if now < start + REF_LIVE_FOR or (self.started is not None and self.started <= start):
            st = straddle(chain, expiry, now)
            q = {x.strike: x for x in quotes_from(chain, self.config.low_quality_spread)}
            if not st.from_ltp and not q[st.strike].low_quality:
                self.ref = self._ref(today, expiry, st.strike, st.premium, "mid")
            return []
        # late start: the 09:20 bars are trades, not bid/ask mids, and say so
        spot = next((b for b in self.bars5 if b.ts == start), None)
        try:
            if spot is None:
                raise ValueError("no 09:20 spot bar in the history")
            step = self.u.strike_step
            strike = round(spot.open / step) * step
            premium = 0.0
            for side in chain.strikes[strike].values():
                bars = self.source.intraday_5m(side.security_id, "NSE_FNO", "OPTIDX", today, today)
                premium += next(b.open for b in bars if b.ts == start)
        except (DhanError, OSError, ValueError, KeyError, StopIteration) as e:
            self._ref_retry = now + BAR  # one try per bar; the error text is told once a day
            return [f"straddle reference: {str(e) or type(e).__name__}"]
        self.ref = self._ref(today, expiry, strike, premium, "trade-based reference")
        return []

    @staticmethod
    def _ref(day: date, expiry: date, strike: float, premium: float, kind: str) -> dict[str, Any]:
        return {
            "day": day.isoformat(),
            "expiry": expiry.isoformat(),
            "strike": strike,
            "premium": round(premium, 2),
            "basis": kind,
        }

    def _locked(self, now: datetime, market: dict[str, Any]) -> None:
        nearest = self.monitor.nearest.get(self.u.name)
        ref = self.ref
        market["locked_straddle"] = None
        if nearest is None or ref is None or ref["day"] != now.date().isoformat():
            return
        expiry, chain = nearest
        if ref["expiry"] != expiry.isoformat() or ref["strike"] not in chain.strikes:
            return
        ls = locked_straddle(chain, ref["strike"], ref["premium"], expiry, now)
        market["locked_straddle"] = {
            "strike": ls.strike,
            "premium": round(ls.premium, 2),
            "ref_premium": ls.ref_premium,
            "decay": round(ls.decay, 2),
            "decay_pct": round(ls.decay_pct, 4),
            "basis": ref["basis"],
        }

    def _feed_numbers(self, now: datetime, market: dict[str, Any]) -> list[str]:
        """Basis and build-up from the feed's futures quotes (intraday, a proxy)."""
        market["basis"] = market["buildup"] = None
        today = now.date()
        try:
            near, nxt = self._near_next_future(today)
        except LookupError as e:
            return [f"futures: {e} (scrip master missing or stale)"]
        if self.off is not None:
            return ["futures: live feed off, basis and build-up are off until it clears"]
        stale = self.config.feed_stale_s
        sp = self.prices.get(self.u.scrip, {})
        fresh_spot = "ltp" in sp and now.timestamp() - sp["at"] <= stale
        spot = sp["ltp"] if fresh_spot else market.get("spot")
        n, x = self.prices.get(near.security_id, {}), self.prices.get(nxt.security_id, {})
        if spot is None or "ltp" not in n:
            return ["futures: no live price yet for spot or the near-month future"]
        age = round(now.timestamp() - n["at"], 1)
        if age > stale and self._in_session(now):
            return [f"futures: near-month price is {age:g} s old; basis and build-up are off"]
        b = basis(spot, n["ltp"], near.expiry, today, now)
        market["basis"] = {
            "expiry": near.expiry.isoformat(),
            "points": round(b.points, 2),
            "annualised_pct": _round(b.annualised_pct),
            "label": "intraday, a proxy",
            "age_s": age,
        }

        def quote(q: dict[str, float], expiry: date) -> FutureQuote | None:
            keys = ("ltp", "prev_close", "oi", "prev_oi")
            if not all(k in q for k in keys):
                return None
            return FutureQuote(q["ltp"], q["prev_close"], q["oi"], q["prev_oi"], expiry)

        nq, xq = quote(n, near.expiry), quote(x, nxt.expiry)
        week = (near.expiry - today).days < 7
        if nq is None or (week and xq is None):
            return ["build-up: waiting for futures OI and previous close from the feed"]
        bu = futures_buildup(nq, xq, week, now)
        market["buildup"] = {
            "label": bu.label,
            "scope": bu.scope,
            "oi_change": bu.oi_change,
            "price_change": round(bu.price_change, 2),
            "note": "intraday OI, a proxy",
            "age_s": age,
        }
        return []

    def _trend(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for tf, bars in (("5m", self.bars5), ("daily", self.daily)):
            empty: dict[str, list[float | None]] = {"fast": [], "slow": [], "trend_up": []}
            k = compute("kalman_trend", bars) if bars else empty
            fast = k["fast"][-1] if k["fast"] else None
            slow = k["slow"][-1] if k["slow"] else None
            up = k["trend_up"][-1] if k["trend_up"] else None
            out[tf] = {
                "series": k,
                "now": {
                    "fast": _round(fast),
                    "slow": _round(slow),
                    "trend_up": None if up is None else up == 1.0,
                    "status": "warming up" if fast is None or slow is None else "ok",
                    "label": "not backtested",
                    "bar": bars[-1].ts.isoformat() if bars else None,
                },
            }
        return out

    def _daily_close(self, now: datetime) -> None:
        """Each closed session's 5-minute bars become its daily bar, missed closes included."""
        today = now.date()
        last = _day(self.daily[-1]) if self.daily else date.min
        closed = now.astimezone(IST).time() >= CLOSE
        days = sorted(
            d for d in {_day(b) for b in self.bars5} if d > last and (d < today or closed)
        )
        for d in days:
            bars = [b for b in self.bars5 if _day(b) == d]
            self.daily.append(
                Bar(
                    datetime.combine(d, OPEN, IST),
                    bars[0].open,
                    max(b.high for b in bars),
                    min(b.low for b in bars),
                    bars[-1].close,
                    sum(b.volume for b in bars),
                )
            )
            k = compute("kalman_trend", self.daily)
            close = datetime.combine(d, CLOSE, IST)
            inputs = {"kalman_fast_daily": k["fast"][-1], "kalman_slow_daily": k["slow"][-1]}
            self._insight(now, "kalman_cross_daily", close, inputs)

    def _insight(self, now: datetime, rule_id: str, close: datetime, inputs: Inputs) -> None:
        ins = self.insights.evaluate(rule_id, close, inputs)
        if ins is not None:
            self._push(now, "insight", ins.text, rule_id=ins.rule_id, value=ins.value)

    def _evaluate(
        self,
        now: datetime,
        market: dict[str, Any],
        trend: dict[str, dict[str, Any]],
        snap: dict[str, Any],
    ) -> None:
        """Intraday rules, once per newly closed 5-minute bar of today."""
        if not self.bars5:
            return
        last = self.bars5[-1]
        close = last.ts + BAR
        if _day(last) != now.date() or (
            self._evaluated_until is not None and close <= self._evaluated_until
        ):
            return
        self._evaluated_until = close
        ls, b, bu = market.get("locked_straddle"), market.get("basis"), market.get("buildup")
        k5 = trend["5m"]["now"]
        inputs: dict[str, float | str | None] = {
            "kalman_fast_5m": k5["fast"],
            "kalman_slow_5m": k5["slow"],
            "straddle_decay_pct": ls["decay_pct"] if ls else None,
            "straddle_premium": ls["premium"] if ls else None,
            "pcr_oi": market["pcr"]["oi"] if "pcr" in market else None,
            "max_pain_strike": market.get("max_pain"),
            "basis_points": b["points"] if b else None,
            "buildup_label": bu["label"] if bu else None,
            "buildup_scope": bu["scope"] if bu else None,
            "buildup_oi_change": bu["oi_change"] if bu else None,
            "buildup_price_change": bu["price_change"] if bu else None,
            "vrp": snap["vol"].get(self.u.name, {}).get("vrp"),
        }
        for rule in RULES:
            if rule.eod or rule.id == "kalman_cross_daily":
                continue
            self._insight(now, rule.id, close, inputs)

    def _participant_pass(self, now: datetime) -> list[str]:
        """Fetch the NSE participant file 19:00-22:00 every 10 minutes, and missed days."""
        if self._pt_next is not None and now < self._pt_next:
            return []
        today, clock = now.date(), now.astimezone(IST).time()
        latest = today if self._is_trading(today) and clock >= EOD_FROM else None
        latest = latest or previous_trading_day(today)
        days: list[date] = []
        d = latest
        while (self.participant_done is None and not days) or (
            self.participant_done is not None and d > self.participant_done and len(days) < 5
        ):
            days.insert(0, d)
            d = previous_trading_day(d)
        errors: list[str] = []
        for day in days:
            late = day == today and clock > EOD_TO
            if late and self._pt_late_told == today:
                break  # told once already: stop asking NSE for tonight
            try:
                cur = self._pt_fetch(day)
                if cur is None:
                    self._pt_view = {"as_of": day.isoformat(), "status": "late"}
                    if late:
                        self._pt_late_told = today
                        with self._lock:
                            self._push(
                                now,
                                "status",
                                f"NSE participant OI file for {day.isoformat()} was not "
                                "published by 22:00 IST; positioning stays at the previous day.",
                                status="participant_late",
                            )
                    break
                prev = self._pt_fetch(previous_trading_day(day))
            except (RuntimeError, OSError, ValueError) as e:
                errors.append(f"participant OI: {e}")
                break
            if prev is None:
                errors.append(f"participant OI: previous day file for {day} missing")
                break
            with self._lock:
                self._pt_report(now, day, change(prev, cur))
        self._pt_next = now + EOD_EVERY
        return errors

    def _pt_fetch(self, day: date) -> dict[str, ParticipantRow] | None:
        if day in self._pt_rows:
            return self._pt_rows[day]
        res = self.participant(day)
        if res.status is FetchStatus.OK and res.rows is not None:
            self._pt_rows[day] = res.rows
            return res.rows
        return None

    def _pt_report(self, now: datetime, day: date, ch: dict[str, Any]) -> None:
        self.participant_done = day
        parts: list[str] = []
        for p in PARTICIPANTS:
            c = ch[p]
            parts.append(
                f"{p} net index futures {c.net_index_futures:+,}, calls {c.net_index_calls:+,}, "
                f"puts {c.net_index_puts:+,}"
            )
        self._push(
            now,
            "participant",
            f"Participant OI as of {day.isoformat()} (end-of-day NSE file), day-on-day change in "
            "net contracts: " + "; ".join(parts) + ".",
            as_of=day.isoformat(),
        )
        self._pt_view = {
            "as_of": day.isoformat(),
            "status": "ok",
            "change": {p: asdict(ch[p]) for p in PARTICIPANTS},
        }
        close = datetime.combine(day, CLOSE, IST)
        inputs = {
            "fii_net_futures_change": float(ch["FII"].net_index_futures),
            "dii_net_futures_change": float(ch["DII"].net_index_futures),
        }
        for rule in self.config.insight_rules:
            if rule.eod:
                self._insight(now, rule.id, close, inputs)

    def health(self) -> dict[str, Any]:
        alive = self._thread is not None and self._thread.is_alive()
        since = self.last_pass_mono if self.last_pass_mono is not None else self._loop_started
        age = None if since is None else self.mono() - since
        ok = alive and age is not None and age <= self.config.loop_stale_s
        error = None
        if not alive:
            error = "compute loop stopped" + (f": {self.loop_error}" if self.loop_error else "")
        elif not ok:
            error = f"compute loop stale: last pass {age if age is None else round(age)} s ago"
        return {"alive": alive, "pass_age_s": _round(age, 1), "ok": ok, "error": error}

    def drain(self, after: int | None) -> dict[str, Any]:
        """Items after the cursor; items at or below it are acknowledged, dropped and saved."""
        with self._lock:
            if after is not None:
                keep = [i for i in self.outbox if i["seq"] > after]
                if len(keep) != len(self.outbox):
                    self.outbox = keep
                    self._save()
            # an item pushed after the last save would get its seq again after a crash
            items = [i for i in self.outbox if i["seq"] <= self._saved_seq]
            snap = self.snapshot
            return {
                "time": self.wall().isoformat(timespec="seconds"),
                "items": items,
                "last_seq": items[-1]["seq"] if items else self._saved_seq,
                "loop": self.health(),
                "off": self.off,
                "errors": snap.get("errors", []),
                "unmatched_legs": snap.get("unmatched_legs", []),
            }

    def state(self) -> dict[str, Any]:
        """Snapshot plus the bars and Kalman lines a screen needs to draw after a reload."""
        with self._lock:
            trend = self._trend()
            days = sorted({_day(b) for b in self.bars5})[-SERVED_SESSIONS:]
            n5 = sum(1 for b in self.bars5 if _day(b) in days)
            served = self.bars5[len(self.bars5) - n5 :]

            def tail(tf: str, n: int) -> dict[str, list[float | None]]:
                s = trend[tf]["series"]
                return {
                    "fast": s["fast"][len(s["fast"]) - n :],
                    "slow": s["slow"][len(s["slow"]) - n :],
                }

            return {
                "snapshot": self.snapshot | {"straddle_ref": self.ref, "off": self.off},
                "bars_5m": [_bar_json(b) for b in served],
                "bars_daily": [_bar_json(b) for b in self.daily],
                "kalman": {"5m": tail("5m", len(served)), "daily": tail("daily", len(self.daily))},
                "outbox_pending": len(self.outbox),
                "loop": self.health(),
            }

    def run_loop(self, stop: threading.Event) -> None:
        while not stop.is_set():
            try:
                self.step(self.wall())
            except Exception as e:
                # recorded, then the thread ends: /tick turns 503 and n8n sends MONITOR DOWN
                self.loop_error = f"{type(e).__name__}: {e}"
                traceback.print_exc()
                return
            stop.wait(self.config.pass_s)

    def start_loop(self, stop: threading.Event) -> threading.Thread:
        self._loop_started = self.mono()
        self._thread = threading.Thread(target=self.run_loop, args=(stop,), daemon=True)
        self._thread.start()
        return self._thread
