# kalman_trend

Two scalar Kalman filters over the close: fast (length 50) and slow (length 150). `trend_up` is 1.0 when fast > slow, else 0.0.

## Recursion (per line, length L)

R = 0.01 * L, Q = 0.1 / L, P starts at 1. Each bar:

    K = P / (P + R)
    estimate = estimate + K * (close - estimate)
    P = (1 - K) * P + Q

Bar 0 emits nothing: its close seeds the estimate, and P still takes that bar's update (K = 1/(1+R)). The first estimate is bar 1.

Steady-state gain solves R*K^2 + Q*K - Q = 0: 0.0613 for L = 50, 0.0209 for L = 150.

## Warm-up

Each line is shown from bar 2*L (fast 100, slow 300); `trend_up` needs both, so from 300. The seed carries about 4% weight after L bars and about 0.2% after 2*L, so by 2*L the start value has washed out. Earlier bars are computed but not emitted.

## Golden

`golden/indicators/kalman_trend.json`, written by `golden/indicators/generate_kalman_trend.py` from `bars.csv` (500 synthetic daily bars, seed 20261114, first bar 2025-06-02). TA-Lib has no Kalman filter, so the reference is the recursion above, written independently of the package. No real Nifty daily series exists in the repo fixtures, so the golden is synthetic only.
