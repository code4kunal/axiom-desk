# Forward, surface and greeks

Code: `packages/quant/src/axiom_quant/` (`pricing.py`, `greeks.py`, `forward.py`, `surface.py`). Goldens: `specs/quant/golden/pricing/`, `specs/quant/golden/surface/`. Test: `uv run pytest packages/quant -m golden`.

**Status: draft, not quant-signed.** Platform U9 requires a quant's signature before merge (gate G4).

## Rules

- **Pricing:** Black-76 on the forward, discounted at a flat continuously compounded rate. t is in years. Greeks: delta per unit forward, vega per 1.00 of sigma, theta per year of calendar time.
- **Forward:** the median of `K + e^{rT}(C - P)` over the 3 strikes with the smallest |C - P|. Only strikes with a clean call and a clean put count. The future price is a cross-check, never the input.
- **Inputs to a fit:** one OTM mid per strike (puts below the forward, calls at or above it). Low-quality quotes (R230) are excluded. A quote that breaks call-price convexity or monotonicity is dropped, worst first. A price outside no-arbitrage bounds is dropped. Every dropped strike is reported.
- **Slice:** SSVI, `w(k) = θ/2 (1 + ρφk + sqrt((φk + ρ)² + 1 − ρ²))`. θ is seeded from the interpolated ATM total variance; θ, ρ and φ are fitted by least squares on total variance. φ is held strictly inside the Gatheral–Jacquier (2014, Thm 4.2) no-butterfly bounds.
- **Unavailable** (never raw per-strike IV, R68):
  - fewer than 5 usable strikes;
  - strikes that do not straddle the forward;
  - RMS fit error above 1 vol point;
  - Gatheral's g(k) < 0 anywhere on k ∈ [−3, 3];
  - total variance below an earlier expiry's anywhere on that grid (calendar), which marks the later slice.

## Golden sources

`generate.py` prices Nifty-like chains (weekly, monthly, stock monthly) from known SSVI parameters with scipy's normal CDF. It runs outside the project environment: `uv run --no-project specs/quant/golden/surface/generate.py`. Pinned: scipy 1.14.1, numpy 2.1.3. The fit must recover the generating θ (rel 1e-6), ρ (abs 1e-4) and φ (rel 1e-4).

Published Black-76 examples (`golden/pricing/black76_published.json`): Haug (options on futures) and Hull (futures put), checked at their printed precision.
