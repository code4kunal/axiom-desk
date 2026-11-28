"""Telegram notifier. Reads TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID from env; prints if unset."""

import json
import os
import sys
import urllib.request
from collections.abc import Mapping
from typing import Any


def send(text: str) -> None:
    token, chat = (
        os.environ.get("TELEGRAM_BOT_TOKEN"),
        os.environ.get("TELEGRAM_CHAT_ID"),
    )
    print(text)
    if not (token and chat):
        return
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=json.dumps({"chat_id": chat, "text": text}).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        urllib.request.urlopen(req, timeout=10).read()
    except (
        OSError
    ) as e:  # URLError/timeouts; alert failure must not kill the watcher, it is printed above
        print(f"telegram send failed: {type(e).__name__}", file=sys.stderr)


def alert(event: str, r: Mapping[str, Any], price: float) -> None:
    send(
        f"{event} {r['symbol']} @ {price}  "
        f"({r['screener']}, E {r['entry']} SL {r['stop']} T {r['target']})"
    )
