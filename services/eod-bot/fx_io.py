"""Global spot forex via Twelve Data: daily candles + live price WebSocket. ALERTS ONLY.

Needs TWELVEDATA_API_KEY in env. Never places orders: spot forex via offshore brokers is
not permitted for Indian residents (RBI Alert List).
"""

import datetime as dt
import json
import os
import threading
import time
from typing import Any

import core
import notify
import pandas as pd
import requests
import store
import websocket

REST = "https://api.twelvedata.com/time_series"
WS = "wss://ws.twelvedata.com/v1/quotes/price"
FX_SLEEP = 8  # shortcut: Basic plan = 8 credits/min (1 per symbol), lower it on a paid plan


def tick_for(symbol: str) -> float:
    if symbol.startswith(("XAU", "XAG")):
        return 0.01
    return 0.001 if "JPY" in symbol else 0.00001


def parse_series(payload: dict[str, Any]) -> pd.DataFrame:
    """Twelve Data time_series JSON -> oldest-first DataFrame; raises on API error payload."""
    if payload.get("status") != "ok":
        raise RuntimeError(f"twelvedata: {payload.get('code')} {payload.get('message')}")
    df = pd.DataFrame(payload["values"])
    df["datetime"] = pd.to_datetime(df["datetime"])
    for col in ("open", "high", "low", "close"):
        df[col] = df[col].astype(float)
    # forex has no volume; NaN makes any volume rule evaluate False instead of crashing
    df["volume"] = df["volume"].astype(float) if "volume" in df else float("nan")
    return df.sort_values("datetime").reset_index(drop=True)


def candles(symbol: str, days: int) -> pd.DataFrame:
    r = requests.get(
        REST,
        params={"symbol": symbol, "interval": "1day", "outputsize": days},
        headers={"X-TD-APIKEY": os.environ["TWELVEDATA_API_KEY"]},
        timeout=20,
    )
    r.raise_for_status()
    return parse_series(r.json())


def run_screen(fx_cfg: dict[str, Any], for_date: str) -> list[tuple[str, core.Setup]]:
    con = store.connect()
    hits: list[tuple[str, core.Setup]] = []
    for sym in fx_cfg["symbols"]:
        try:
            df = candles(sym, fx_cfg.get("history_days", 400))
        except (
            requests.RequestException,
            RuntimeError,
        ) as e:  # one bad pair must not abort the scan
            print(f"skip {sym}: {e}")
            time.sleep(FX_SLEEP)
            continue
        for sc in fx_cfg["screeners"]:
            setup = core.screen_one(df, sc, tick=tick_for(sym))
            if setup:
                store.add(con, for_date, sym, 0, **setup, market="FX")
                hits.append((sym, setup))
        time.sleep(FX_SLEEP)
    lines = [
        f"{s}  {x['screener']} {x['side']}  E {x['entry']}  SL {x['stop']}  T {x['target']}"
        for s, x in hits
    ]
    notify.send(f"FX watchlist for {for_date}: {len(hits)} setups\n" + "\n".join(lines))
    return hits


def run_watch(until: dt.datetime) -> None:
    con = store.connect()
    rows = store.active(con, dt.date.today().isoformat(), market="FX")
    if not rows:
        print("Nothing to watch.")
        return
    by_symbol: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_symbol.setdefault(r["symbol"], []).append(dict(r))
    sub = json.dumps({"action": "subscribe", "params": {"symbols": ",".join(by_symbol)}})

    def on_open(ws: websocket.WebSocketApp) -> None:
        ws.send(sub)
        print(f"Watching {len(rows)} FX setups on {len(by_symbol)} pairs")

    def on_message(ws: websocket.WebSocketApp, msg: str) -> None:
        m: dict[str, Any] = json.loads(msg)
        if m.get("event") == "price" and m.get("symbol") in by_symbol:
            for r, event in core.advance(by_symbol[m["symbol"]], float(m["price"])):
                store.set_status(con, r["id"], r["status"])
                notify.alert(event, r, m["price"])
        elif m.get("event") == "subscribe-status" and m.get("fails"):
            print(f"subscribe failed for: {m['fails']}")  # e.g. plan lacks WebSocket for that pair

    def on_error(ws: websocket.WebSocketApp, err: Exception) -> None:
        print(f"ws error: {err}")

    # websocket-client is only partly annotated (run_forever/close); Any at this boundary
    app: Any = websocket.WebSocketApp(
        WS,
        header={"X-TD-APIKEY": os.environ["TWELVEDATA_API_KEY"]},
        on_open=on_open,
        on_reconnect=on_open,  # resubscribe after a dropped connection
        on_message=on_message,
        on_error=on_error,
    )
    threading.Thread(target=app.run_forever, kwargs={"reconnect": 5}, daemon=True).start()
    try:
        while dt.datetime.now() < until:
            time.sleep(10)
            if app.sock and app.sock.connected:
                app.send(json.dumps({"action": "heartbeat"}))  # Twelve Data asks for one every ~10s
    finally:
        app.close()
        print("FX watcher stopped.")
