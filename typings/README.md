Hand-written stubs for untyped SDKs, limited to the members this repo calls. Signatures copied from
`inspect.signature` on the pinned versions (dhanhq 2.2.0, kiteconnect 5.2.2, yfinance 1.8.0, imageio-ffmpeg 0.8.1).
Response payloads stay `dict[str, Any]`: the SDKs return raw JSON. Add a member here before using it.
Pyright reads this folder by default (`stubPath` = `typings`).
