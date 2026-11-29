from collections.abc import Callable
from typing import Any

class KiteConnect:
    def __init__(
        self,
        api_key: str,
        access_token: str | None = None,
        root: str | None = None,
        debug: bool = False,
        timeout: float | None = None,
        proxies: dict[str, str] | None = None,
        pool: Any = None,
        disable_ssl: bool = False,
    ) -> None: ...
    def login_url(self) -> str: ...
    def generate_session(self, request_token: str, api_secret: str) -> dict[str, Any]: ...
    def set_access_token(self, access_token: str) -> None: ...
    def instruments(self, exchange: str | None = None) -> list[dict[str, Any]]: ...
    def historical_data(
        self,
        instrument_token: int,
        from_date: Any,
        to_date: Any,
        interval: str,
        continuous: bool = False,
        oi: bool = False,
    ) -> list[dict[str, Any]]: ...

class KiteTicker:
    MODE_LTP: str
    on_connect: Callable[..., Any] | None
    on_ticks: Callable[..., Any] | None
    on_error: Callable[..., Any] | None
    on_reconnect: Callable[..., Any] | None
    def __init__(
        self,
        api_key: str,
        access_token: str,
        debug: bool = False,
        root: str | None = None,
        reconnect: bool = True,
        reconnect_max_tries: int = 50,
        reconnect_max_delay: int = 60,
        connect_timeout: int = 30,
    ) -> None: ...
    def subscribe(self, instrument_tokens: list[int]) -> None: ...
    def set_mode(self, mode: str, instrument_tokens: list[int]) -> None: ...
    def connect(
        self, threaded: bool = False, disable_ssl_verification: bool = False, proxy: Any = None
    ) -> None: ...
    def close(self, code: int | None = None, reason: str | None = None) -> None: ...
