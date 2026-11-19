# /// script
# requires-python = ">=3.12"
# dependencies = ["scipy==1.14.1", "numpy==2.1.3"]
# ///
"""Writes ssvi_chains.json: Nifty-like chains priced from known SSVI parameters.

Prices use scipy's normal CDF.

Runs outside the project environment so scipy is never a project dependency:
    uv run --no-project specs/quant/golden/surface/generate.py
"""

import json
from pathlib import Path

import numpy as np
from scipy.stats import norm

RATE = 0.065
CASES = [
    # name, forward, t (years), theta (ATM total variance), rho, phi
    ("nifty_weekly", 24150.0, 6 / 365, 0.13**2 * 6 / 365, -0.35, 60.0),
    ("nifty_monthly", 24210.0, 27 / 365, 0.14**2 * 27 / 365, -0.45, 18.0),
    ("stock_monthly", 1512.0, 27 / 365, 0.28**2 * 27 / 365, -0.25, 7.0),
]


def w(k, theta, rho, phi):
    z = phi * k + rho
    return 0.5 * theta * (1 + rho * phi * k + np.sqrt(z * z + 1 - rho * rho))


def black76(f, k, t, r, sigma, call):
    sd = sigma * np.sqrt(t)
    d1 = (np.log(f / k) + 0.5 * sd * sd) / sd
    d2 = d1 - sd
    df = np.exp(-r * t)
    return (
        df * (f * norm.cdf(d1) - k * norm.cdf(d2))
        if call
        else df * (k * norm.cdf(-d2) - f * norm.cdf(-d1))
    )


out = []
for name, f, t, theta, rho, phi in CASES:
    step = 50.0 if f > 5000 else 10.0
    strikes = np.arange(round(f * 0.9 / step) * step, f * 1.1, step)
    quotes = []
    for k in strikes:
        vol = float(np.sqrt(w(np.log(k / f), theta, rho, phi) / t))
        quotes.append(
            {
                "strike": float(k),
                "call_mid": float(black76(f, k, t, RATE, vol, True)),
                "put_mid": float(black76(f, k, t, RATE, vol, False)),
            }
        )
    out.append(
        {
            "name": name,
            "forward": f,
            "t": t,
            "rate": RATE,
            "theta": theta,
            "rho": rho,
            "phi": phi,
            "quotes": quotes,
        }
    )

Path(__file__).with_name("ssvi_chains.json").write_text(
    json.dumps({"generator": "scipy 1.14.1 norm.cdf", "cases": out}, indent=1)
)
