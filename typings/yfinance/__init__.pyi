from typing import Any

import pandas as pd

class Ticker:
    quarterly_income_stmt: pd.DataFrame
    income_stmt: pd.DataFrame
    balance_sheet: pd.DataFrame
    def __init__(self, ticker: str, session: Any = None) -> None: ...
    def history(self, *args: Any, **kwargs: Any) -> pd.DataFrame: ...
