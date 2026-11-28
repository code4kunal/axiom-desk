"""Everything that talks to Zerodha. Needs KITE_API_KEY and KITE_API_SECRET in env."""

import datetime as dt
import os
import time
from pathlib import Path

import core
import notify
import pandas as pd
import store
from kiteconnect import KiteConnect, KiteTicker
from kiteconnect.exceptions import DataException, InputException, NetworkException
from requests.exceptions import RequestException

TOKEN_FILE = Path(__file__).with_name(".kite_token")
HIST_SLEEP = 0.35  # Kite historical API allows ~3 req/s


def login():
    """Manual daily login: open URL, log in, paste request_token from the redirect URL."""
    k = KiteConnect(os.environ["KITE_API_KEY"])
    print("Open and log in:\n", k.login_url())
    request_token = input("Paste request_token from the redirect URL: ").strip()
    session = k.generate_session(request_token, api_secret=os.environ["KITE_API_SECRET"])
    TOKEN_FILE.write_text(session["access_token"])
    TOKEN_FILE.chmod(0o600)
    print("Logged in; token saved.")


def _access_token():
    if not TOKEN_FILE.exists():
        raise SystemExit("No token. Run: python bot.py login")
    return TOKEN_FILE.read_text().strip()


def client():
    k = KiteConnect(os.environ["KITE_API_KEY"])
    k.set_access_token(_access_token())
    return k


def universe(k, spec):
    eq = [i for i in k.instruments("NSE") if i["segment"] == "NSE" and i["instrument_type"] == "EQ"]
    if spec == "all":
        return eq
    wanted = {s.strip().upper() for s in Path(spec).read_text().split() if s.strip()}
    found = [i for i in eq if i["tradingsymbol"] in wanted]
    missing = wanted - {i["tradingsymbol"] for i in found}
    if missing:
        print(f"warning: not found on NSE EQ: {sorted(missing)}")
    return found


def candles(k, token, days):
    to = dt.date.today()
    rows = k.historical_data(token, to - dt.timedelta(days=days), to, "day")
    return pd.DataFrame(rows)


def run_screen(cfg, for_date):
    k = client()
    con = store.connect()
    hits = []
    insts = universe(k, cfg.get("universe", "all"))
    for n, inst in enumerate(insts, 1):
        try:
            df = candles(k, inst["instrument_token"], cfg.get("history_days", 400))
        # one bad symbol must not abort a 2,000-symbol scan; TokenException still aborts
        except (DataException, InputException, NetworkException, RequestException) as e:
            print(f"skip {inst['tradingsymbol']}: {type(e).__name__}: {e}")
            time.sleep(HIST_SLEEP)
            continue
        for sc in cfg["screeners"]:
            setup = core.screen_one(df, sc, tick=inst["tick_size"] or 0.05)
            if setup:
                store.add(
                    con,
                    for_date,
                    inst["tradingsymbol"],
                    inst["instrument_token"],
                    **setup,
                )
                hits.append((inst["tradingsymbol"], setup))
        if n % 200 == 0:
            print(f"{n}/{len(insts)} scanned, {len(hits)} hits")
        time.sleep(HIST_SLEEP)
    lines = [
        f"{s}  {x['screener']} {x['side']}  E {x['entry']}  SL {x['stop']}  T {x['target']}"
        for s, x in hits
    ]
    notify.send(f"Watchlist for {for_date}: {len(hits)} setups\n" + "\n".join(lines))
    return hits


def with_tokens(k, rows):
    """Rows screened from NSE bhavcopy carry token 0; fill Kite instrument tokens by symbol."""
    rows = [dict(r) for r in rows]
    if any(not r["token"] for r in rows):
        m = {i["tradingsymbol"]: i["instrument_token"] for i in universe(k, "all")}
        for r in rows:
            r["token"] = r["token"] or m.get(r["symbol"], 0)
    missing = [r["symbol"] for r in rows if not r["token"]]
    if missing:
        print(f"no Kite instrument for: {missing}")
    return [r for r in rows if r["token"]]


def run_watch(until=dt.time(15, 31)):
    con = store.connect()
    today = dt.date.today().isoformat()
    rows = store.active(con, today)
    if not rows:
        print("Nothing to watch.")
        return
    state = {r["id"]: r for r in with_tokens(client(), rows)}
    by_token = {}
    for r in state.values():
        by_token.setdefault(r["token"], []).append(r)
    tokens = list(by_token)

    kws = KiteTicker(os.environ["KITE_API_KEY"], _access_token())

    def on_connect(ws, _resp):
        ws.subscribe(tokens)
        ws.set_mode(ws.MODE_LTP, tokens)
        print(f"Watching {len(state)} setups on {len(tokens)} symbols")

    def on_ticks(ws, ticks):
        for t in ticks:
            for r, event in core.advance(by_token.get(t["instrument_token"], []), t["last_price"]):
                store.set_status(con, r["id"], r["status"])
                notify.alert(event, r, t["last_price"])

    def on_error(ws, code, reason):
        print(f"ticker error {code}: {reason}")

    def on_reconnect(ws, attempts):
        print(f"ticker reconnecting, attempt {attempts}")

    kws.on_connect, kws.on_ticks, kws.on_error, kws.on_reconnect = (
        on_connect,
        on_ticks,
        on_error,
        on_reconnect,
    )
    kws.connect(threaded=True)
    try:
        while dt.datetime.now().time() < until:
            time.sleep(5)
    finally:
        kws.close()
        print("Watcher stopped.")


def run_strong_start(or_minutes=5):
    """Run after the opening-range candle closes (09:20 for 5-min, 09:30 for 15-min), before
    `watch`.
    Strong start -> move setup to opening-range levels; weak start -> mark it skipped."""
    import entries

    k = client()
    con = store.connect()
    today = dt.date.today()
    ticks = {i["instrument_token"]: i["tick_size"] or 0.05 for i in k.instruments("NSE")}
    interval = (
        f"{or_minutes}minute"  # UNVERIFIED: Kite interval names (minute, 5minute, 15minute, ...)
    )
    lines = []
    for r in with_tokens(k, store.active(con, today.isoformat())):
        if r["side"] != "long" or r["status"] != "pending":
            continue
        bars = pd.DataFrame(
            k.historical_data(
                r["token"], today - dt.timedelta(days=20), dt.datetime.now(), interval
            )
        )
        time.sleep(HIST_SLEEP)
        if bars.empty:
            continue
        tick = ticks.get(r["token"], 0.05)
        sig = entries.strong_start(bars, tick=tick, adr=entries.daily_range(bars))
        if sig["ok"]:
            target = entries.retarget(
                sig["entry"], sig["stop"], r["entry"], r["stop"], r["target"], tick
            )
            store.update_levels(
                con,
                r["id"],
                sig["entry"],
                sig["stop"],
                target,
                f"strong start gap {sig['gap']:.1%} rvol {sig['rvol']:.1f}",
            )
            lines.append(
                f"STRONG {r['symbol']}  E {sig['entry']} SL {sig['stop']} T {target} "
                f"({sig['sl_pct']:.1%} risk)"
            )
        else:
            store.set_status(con, r["id"], "skipped")
            lines.append(f"skip {r['symbol']}: {sig['reason']}")
    notify.send(f"Strong start {today} ({or_minutes}-min OR)\n" + "\n".join(lines))
