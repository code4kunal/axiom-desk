from collections.abc import Callable, Sequence
from typing import Any

from dhanhq import DhanContext

class MarketFeed:
    NSE: int
    Ticker: int
    def __init__(
        self,
        dhan_context: DhanContext,
        instruments: Sequence[tuple[int, str, int]],
        version: str = "v2",
        on_connect: Callable[..., Any] | None = None,
        on_message: Callable[..., Any] | None = None,
        on_close: Callable[..., Any] | None = None,
        on_error: Callable[..., Any] | None = None,
        on_ticks: Callable[..., Any] | None = None,
    ) -> None: ...
    def start(self) -> None: ...
    def close_connection(self) -> None: ...
