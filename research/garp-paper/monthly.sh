#!/bin/bash
# Monthly GARP paper basket (frozen rules, research/garp/basket.py).
# Run by launchd job com.axiom.garp-paper at 00:30 on the 1st: the previous month's last session
# is the as-of date; trade the basket at that day's open, as the backtest filled.
set -u
GARP="${GARP:-$(cd "$(dirname "$0")/../garp" && pwd)}"  # research/garp in this repo
cd "$GARP" || { osascript -e 'display notification "GARP dir missing" with title "GARP paper basket"'; exit 1; }
mkdir -p paper
log="paper/run_$(date +%Y-%m).log"
if .venv/bin/python basket.py >"$log" 2>&1; then
  msg=$(grep -o 'as of .* picks' "$log" | tail -1)
else
  msg="FAILED, see $GARP/$log"
fi
osascript -e "display notification \"${msg:-basket run finished}\" with title \"GARP paper basket\""
