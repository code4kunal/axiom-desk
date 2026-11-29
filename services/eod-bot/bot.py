"""CLI: python bot.py {login|screen|strongstart|watch|order|sync|list|add|rm|status}.
Claude drives these commands."""

import argparse
import datetime as dt
from pathlib import Path

import store
import yaml


def next_weekday(d: dt.date) -> dt.date:
    # shortcut: ignores NSE holidays; watcher picks the latest batch <= today, so holidays just roll
    # over
    d += dt.timedelta(days=1)
    while d.weekday() >= 5:
        d += dt.timedelta(days=1)
    return d


def live_cmd(args: argparse.Namespace) -> None:
    import dhan_io
    import duckdb
    import live
    import notify
    import nse_eod

    con, today = live.connect(), dt.date.today().isoformat()
    if args.cmd == "live-sync":
        alerts = live.sync(con, live.HttpReads(), today)
        if alerts:
            notify.send("Dhan sync\n" + "\n".join(alerts))
    elif args.cmd == "adopt":
        print(live.adopt(con, args.symbol, args.stop))
    elif args.cmd == "live-list":
        for p in live.open_positions(con):
            print(
                f"{p['id']:>3} {p['symbol']:<12} {p['source']:<6} {p['state']:<9} x{p['qty']:<6} "
                f"avg {p['avg_price']:<9.2f} stop {p['stop']}  gtt {p['gtt_id']}"
            )
    else:
        reads = live.HttpReads()
        pending: dict[str, int] = {}
        if dhan_io.has_creds():  # working sells + GTTs we did not set: never stack a second sell
            pending = live.pending_sells(reads.get("/orders"))
            for sym, q in live.foreign_gtt_qty(
                con, live.parse_gtts(reads.get("/forever/orders"))
            ).items():
                pending[sym] = pending.get(sym, 0) + q
        dh = dhan_io.client()[0] if dhan_io.is_live(args.live) else None
        eod = duckdb.connect(str(nse_eod.DB), read_only=True)  # never holds the writer lock
        notify.send("\n".join(live.manage(con, eod, args.live, today, dh, pending)))


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("login")
    s = sub.add_parser("screen")
    s.add_argument("--config", default=str(Path(__file__).with_name("config.yaml")))
    s.add_argument("--market", choices=["nse", "fx"], default="nse")
    s.add_argument(
        "--source", choices=["bhavcopy", "kite"], default="bhavcopy", help="NSE data source"
    )
    s.add_argument("--sessions", type=int, default=300, help="bhavcopy sessions to keep synced")
    ss = sub.add_parser("strongstart", help="after the opening-range candle, before watch")
    ss.add_argument("--or-minutes", type=int, choices=[5, 15], default=5)
    ss.add_argument("--broker", choices=["dhan", "kite"], default="dhan")
    w = sub.add_parser("watch")
    w.add_argument("--market", choices=["nse", "fx"], default="nse")
    w.add_argument("--broker", choices=["dhan", "kite"], default="dhan")
    o = sub.add_parser(
        "order", help="Dhan Super Orders for today's strong-start setups (paper unless live)"
    )
    o.add_argument(
        "--risk",
        type=float,
        required=True,
        help="rupees risked per trade; qty = risk / (entry - stop)",
    )
    o.add_argument(
        "--trail-r",
        type=float,
        default=1.0,
        help="trailing jump as a multiple of per-share risk; 0 = off",
    )
    o.add_argument("--live", action="store_true", help="real orders; also needs env DHAN_LIVE=1")
    sub.add_parser("sync", help="Dhan Super Order book -> watchlist statuses; show positions")
    sub.add_parser("regime", help="market regime, exposure, hedge flag, sector rotation")
    sub.add_parser("paper", help="paper-trade recent setups with the backtested exit rules")
    ls = sub.add_parser("list")
    ls.add_argument("--date", default=dt.date.today().isoformat())
    a = sub.add_parser("add")
    a.add_argument("symbol", help="NSE symbol, or a forex pair like EUR/USD")
    a.add_argument("--entry", type=float, required=True)
    a.add_argument("--stop", type=float, required=True)
    a.add_argument("--target", type=float, required=True)
    a.add_argument("--side", choices=["long", "short"], default="long")
    a.add_argument(
        "--date",
        default=None,
        help="trading day it is valid for (default: next weekday)",
    )
    a.add_argument("--note")
    r = sub.add_parser("rm")
    r.add_argument("id", type=int)
    st = sub.add_parser("status")
    st.add_argument("id", type=int)
    st.add_argument(
        "status", choices=["pending", "triggered", "target", "stopped", "cancelled", "skipped"]
    )
    sub.add_parser("live-sync", help="Dhan holdings/positions/trades -> live.db (read-only)")
    lm = sub.add_parser(
        "live-manage", help="EOD: stops per the backtested plan (paper unless live)"
    )
    lm.add_argument("--live", action="store_true", help="real GTT changes; also needs DHAN_LIVE=1")
    ad = sub.add_parser("adopt", help="set the stop of a synced position and manage it")
    ad.add_argument("symbol")
    ad.add_argument("--stop", type=float, required=True)
    sub.add_parser("live-list", help="positions in live.db")
    args = p.parse_args(argv)

    if args.cmd in ("live-sync", "live-manage", "adopt", "live-list"):
        live_cmd(args)
        return

    if args.cmd == "list":
        con = store.connect()
        for row in store.latest_batch(con, args.date):
            print(
                f"{row['id']:>4} {row['market']:<3} {row['for_date']} {row['symbol']:<12} "
                f"{row['screener']:<14} {row['side']:<5} "
                f"E {row['entry']:<9} SL {row['stop']:<9} T {row['target']:<9} {row['status']}  "
                f"{row['note'] or ''}"
            )
        return
    if args.cmd == "rm":
        store.remove(store.connect(), args.id)
        return
    if args.cmd == "status":
        store.set_status(store.connect(), args.id, args.status)
        return
    if args.cmd == "add":
        sign = 1 if args.side == "long" else -1
        if not (sign * args.stop < sign * args.entry < sign * args.target):
            raise SystemExit("levels must be stop < entry < target (long) or reversed (short)")
        if "/" in args.symbol:  # forex pair: no instrument lookup, valid from today
            store.add(
                store.connect(),
                args.date or dt.date.today().isoformat(),
                args.symbol.upper(),
                0,
                "manual",
                args.side,
                args.entry,
                args.stop,
                args.target,
                args.note,
                market="FX",
            )
            return
    if getattr(args, "market", "nse") == "fx":
        import fx_io

        if args.cmd == "screen":
            cfg = yaml.safe_load(Path(args.config).read_text())["forex"]
            fx_io.run_screen(cfg, dt.date.today().isoformat())
        else:  # watch until the next 05:30 IST daily close, when the next screen runs
            now = dt.datetime.now()
            until = now.replace(hour=5, minute=30, second=0, microsecond=0)
            fx_io.run_watch(until if until > now else until + dt.timedelta(days=1))
        return

    after_screen = False
    if args.cmd == "screen" and args.source == "bhavcopy":
        import nse_eod

        cfg = yaml.safe_load(Path(args.config).read_text())
        nse_eod.sync(args.sessions)
        nse_eod.run_screen(cfg, next_weekday(dt.date.today()).isoformat())
        after_screen = True
        args.cmd = "paper"  # every EOD screen ends with paper status, then the market briefing
    if args.cmd == "paper":
        import notify
        import nse_eod
        import paper

        today = dt.date.today().isoformat()
        eod, wl = nse_eod.connect(), store.connect()
        notify.send(paper.report(paper.run(eod, wl, today), today))
        notify.send(paper.rotation_report(*paper.rotation_run(eod, wl)))
        if not after_screen:
            return
        args.cmd = "regime"
    if args.cmd == "regime":
        import notify
        import regime

        a, sec, industry = regime.run()
        rows = store.latest_batch(
            store.connect(), next_weekday(dt.date.today()).isoformat(), market="NSE"
        )
        text = regime.briefing(a, sec)
        if rows:
            text += "\n" + regime.setups_by_sector(regime.tag_setups(rows, industry, sec))
        notify.send(text)
        return

    if (
        args.cmd in ("strongstart", "watch", "order", "sync")
        and getattr(args, "broker", "dhan") == "dhan"
    ):
        import dhan_io

        if args.cmd == "strongstart":
            dhan_io.run_strong_start(args.or_minutes)
        elif args.cmd == "watch":
            dhan_io.run_watch()
        elif args.cmd == "order":
            dhan_io.run_order(args.risk, args.trail_r, live=args.live)
        else:
            dhan_io.sync()
        return

    import kite_io  # imported lazily so list/rm/status work without Kite credentials

    if args.cmd == "login":
        kite_io.login()
    elif args.cmd == "screen":
        cfg = yaml.safe_load(Path(args.config).read_text())
        kite_io.run_screen(cfg, next_weekday(dt.date.today()).isoformat())
    elif args.cmd == "strongstart":
        kite_io.run_strong_start(args.or_minutes)
    elif args.cmd == "watch":
        kite_io.run_watch()
    elif args.cmd == "add":
        k = kite_io.client()
        inst = [i for i in kite_io.universe(k, "all") if i["tradingsymbol"] == args.symbol.upper()]
        if not inst:
            raise SystemExit(f"{args.symbol} not found on NSE EQ")
        for_date = args.date or next_weekday(dt.date.today()).isoformat()
        store.add(
            store.connect(),
            for_date,
            inst[0]["tradingsymbol"],
            inst[0]["instrument_token"],
            "manual",
            args.side,
            args.entry,
            args.stop,
            args.target,
            args.note,
        )


if __name__ == "__main__":
    main()
