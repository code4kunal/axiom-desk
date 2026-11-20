"""One monitor pass: positions -> chains -> surface greeks -> book, VRP, OI, guards (U8, U9, R242).

Read-only. Guard alerts are labelled not backtested. A missing surface never falls back silently:
the leg uses broker greeks and raises a guard-blind breach (KTD4).
"""

import math
import re
from dataclasses import asdict
from datetime import date, datetime, time, timedelta
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from axiom_data.vendors.dhan import Chain, DhanError, Leg
from axiom_options.book import LegRisk, aggregate, future_leg, option_leg
from axiom_options.guards import AlertBook, Breach, check
from axiom_options.positioning import biggest_moves
from axiom_options.vol import realized_vol, vrp
from axiom_quant.forward import Quote
from axiom_quant.surface import Slice, Unavailable, fit_slice

from axiom_monitor.config import Config, Underlying

IST = ZoneInfo("Asia/Kolkata")


class DataSource(Protocol):
    """The read-only calls the monitor makes; DhanClient satisfies it."""

    def positions(self) -> list[Leg]: ...
    def expiries(self, scrip: int, seg: str) -> list[date]: ...
    def option_chain(self, scrip: int, seg: str, expiry: date) -> Chain: ...
    def daily_closes(
        self, security_id: int, seg: str, instrument: str, start: date, end: date
    ) -> list[float]: ...


CLOSE = time(15, 30)


def years_to_expiry(expiry: date, now: datetime) -> float:
    end = datetime.combine(expiry, CLOSE, IST)
    return max((end - now).total_seconds(), 60.0) / (365 * 24 * 3600)


def quotes_from(chain: Chain, low_quality_spread: float) -> list[Quote]:
    out: list[Quote] = []
    for strike, sides in sorted(chain.strikes.items()):
        mids: dict[str, float | None] = {"CE": None, "PE": None}
        bad = False
        for name, s in sides.items():
            if s.bid > 0 and s.ask >= s.bid:
                mid = (s.bid + s.ask) / 2
                mids[name] = mid
                bad = bad or (s.ask - s.bid) / mid > low_quality_spread or s.volume == 0
        out.append(Quote(strike, mids["CE"], mids["PE"], low_quality=bad))
    return out


class Monitor:
    def __init__(self, client: DataSource, config: Config) -> None:
        self.client = client
        self.config = config
        self.alerts = AlertBook(config.limits.escalation)
        self._expiries: dict[str, tuple[date, list[date]]] = {}
        self._rv: dict[str, tuple[date, float]] = {}

    def _expiry_list(self, u: Underlying, today: date) -> list[date]:
        cached = self._expiries.get(u.name)
        if cached is None or cached[0] != today:
            cached = (today, self.client.expiries(u.scrip, u.seg))
            self._expiries[u.name] = cached
        return cached[1]

    def _rv20(self, u: Underlying, today: date) -> float:
        cached = self._rv.get(u.name)
        if cached is None or cached[0] != today:
            closes = self.client.daily_closes(
                u.scrip, u.seg, u.instrument, today - timedelta(days=60), today
            )
            cached = (today, realized_vol(closes, 20))
            self._rv[u.name] = cached
        return cached[1]

    def tick(self, now: datetime | None = None) -> dict[str, Any]:
        now = now or datetime.now(IST)
        today = now.date()
        errors: list[str] = []
        try:
            legs = self.client.positions()
        except DhanError as e:
            hint = (
                " (token expired? regenerate it on web.dhan.co)" if e.status in (401, 403) else ""
            )
            return self._failed(now, f"positions: {e}{hint}")
        matched: set[int] = set()
        books: list[dict[str, Any]] = []
        breaches: list[Breach] = []
        oi_report: list[dict[str, Any]] = []
        vol_report: dict[str, Any] = {}
        scopes: set[str] = set()
        for u in self.config.underlyings:
            try:
                book, leg_ids, b, oi, vol = self._underlying(u, legs, now, today)
            except (DhanError, ValueError, KeyError) as e:
                errors.append(f"{u.name}: {e}")
                continue
            scopes.add(u.name)
            matched |= leg_ids
            books.append(book)
            breaches += b
            oi_report += oi
            vol_report[u.name] = vol
        pnl = sum(leg.realized + leg.unrealized for leg in legs)
        breaches += check("ALL", pnl, 0.0, 0.0, 0.0, None, (), self.config.limits)
        scopes.add("ALL")
        new = self.alerts.update(breaches, scopes)
        unmatched = [leg.symbol for leg in legs if leg.security_id not in matched]
        return {
            "time": now.isoformat(timespec="seconds"),
            "ok": not errors,
            "pnl": round(pnl, 2),
            "books": books,
            "vol": vol_report,
            "oi": oi_report,
            "alerts_new": [asdict(a) for a in new],
            "alerts_active": [f"{g} on {s}" for g, s in self.alerts.active()],
            "unmatched_legs": unmatched,
            "errors": errors,
        }

    def _failed(self, now: datetime, error: str) -> dict[str, Any]:
        return {
            "time": now.isoformat(timespec="seconds"),
            "ok": False,
            "errors": [error],
            "alerts_new": [],
            "books": [],
        }

    def _underlying(
        self, u: Underlying, legs: list[Leg], now: datetime, today: date
    ) -> tuple[dict[str, Any], set[int], list[Breach], list[dict[str, Any]], dict[str, Any]]:
        expiries = [e for e in self._expiry_list(u, today) if e >= today]
        wanted: set[date] = {
            leg.expiry
            for leg in legs
            if leg.option and leg.expiry is not None and leg.expiry in expiries
        }
        if u.watch_nearest_expiry and expiries:
            wanted.add(min(expiries))
        risks: list[LegRisk] = []
        ids: set[int] = set()
        oi: list[dict[str, Any]] = []
        atm_iv: float | None = None
        for expiry in sorted(wanted):
            chain = self.client.option_chain(u.scrip, u.seg, expiry)
            t = years_to_expiry(expiry, now)
            fit = fit_slice(quotes_from(chain, self.config.low_quality_spread), t, self.config.rate)
            by_id = {
                s.security_id: (k, name, s)
                for k, sides in chain.strikes.items()
                for name, s in sides.items()
            }
            mine = [leg for leg in legs if leg.security_id in by_id]
            for leg in mine:
                strike, name, side = by_id[leg.security_id]
                ids.add(leg.security_id)
                label = f"{u.name} {expiry:%d%b} {strike:g}{name}"
                if isinstance(fit, Slice):
                    g = fit.greeks(strike, name == "CE")
                    risks.append(option_leg(label, leg.net_qty, g.delta, g.gamma, g.vega, g.theta))
                else:
                    risks.append(
                        LegRisk(
                            label,
                            leg.net_qty,
                            leg.net_qty * side.broker_delta,
                            0.0,
                            0.0,
                            0.0,
                            "broker",
                        )
                    )
            if expiry == min(wanted) and isinstance(fit, Slice):
                atm_iv = fit.iv(fit.forward)
            rows = [
                (k, name, s.oi, s.prev_oi, s.ltp, s.prev_close)
                for k, sides in chain.strikes.items()
                for name, s in sides.items()
            ]
            user = {by_id[leg.security_id][0] for leg in mine}
            for m in biggest_moves(rows, chain.spot, user, u.strike_step):
                oi.append({"underlying": u.name, "expiry": expiry.isoformat(), **asdict(m)})
            if isinstance(fit, Unavailable) and mine:
                oi.append(
                    {"underlying": u.name, "expiry": expiry.isoformat(), "surface": fit.reason}
                )
        # shortcut: Dhan's F&O trading-symbol format is UNVERIFIED; a future matches when its symbol
        # starts with the underlying name not followed by a letter (NIFTY yes, NIFTYNXT50 no).
        # Unmatched legs are listed in every tick so a miss is visible.
        for leg in legs:
            if leg.option is None and re.match(
                rf"{re.escape(u.name)}(?![A-Z])", leg.symbol.upper()
            ):
                ids.add(leg.security_id)
                risks.append(future_leg(leg.symbol, leg.net_qty))
        book = aggregate(risks)
        rv = self._rv20(u, today)
        v = vrp(atm_iv, rv) if atm_iv is not None else None
        pnl = sum(leg.realized + leg.unrealized for leg in legs if leg.security_id in ids)
        # loss is guarded once for the whole book (scope ALL); per underlying only greeks and VRP
        breaches = (
            check(
                u.name,
                0.0,
                book.delta,
                book.gamma,
                book.vega,
                v,
                book.blind_legs,
                self.config.limits,
            )
            if risks
            else []
        )
        vol = {"atm_iv": _r(atm_iv), "rv20": _r(rv), "vrp": _r(v)}
        out = {
            "underlying": u.name,
            "pnl": round(pnl, 2),
            **{k: round(x, 2) for k, x in asdict(book).items() if isinstance(x, float)},
            "legs": [asdict(r) for r in risks],
            "blind_legs": list(book.blind_legs),
        }
        return out, ids, breaches, oi, vol


def _r(x: float | None) -> float | None:
    return None if x is None or math.isnan(x) else round(x, 4)
