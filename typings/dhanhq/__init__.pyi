from typing import Any

class DhanContext:
    def __init__(
        self, client_id: str, access_token: str, disable_ssl: bool = False, pool: Any = None
    ) -> None: ...

class dhanhq:
    def __init__(self, dhan_context: DhanContext) -> None: ...
    def get_positions(self) -> dict[str, Any]: ...
    def get_super_order_list(self) -> dict[str, Any]: ...
    def ticker_data(self, securities: dict[str, list[int]]) -> dict[str, Any]: ...
    def intraday_minute_data(
        self,
        security_id: str,
        exchange_segment: str,
        instrument_type: str,
        from_date: str,
        to_date: str,
        interval: int = 1,
        oi: bool = False,
    ) -> dict[str, Any]: ...
    def historical_daily_data(
        self,
        security_id: str,
        exchange_segment: str,
        instrument_type: str,
        from_date: str,
        to_date: str,
        expiry_code: int = 0,
        oi: bool = False,
    ) -> dict[str, Any]: ...
    def place_super_order(
        self,
        security_id: str,
        exchange_segment: str,
        transaction_type: str,
        quantity: int,
        order_type: str,
        product_type: str,
        price: float,
        targetPrice: float = 0.0,
        stopLossPrice: float = 0.0,
        trailingJump: float = 0.0,
        tag: str | None = None,
    ) -> dict[str, Any]: ...
