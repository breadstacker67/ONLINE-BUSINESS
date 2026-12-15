Drop TradingView chart exports here for the Backtesting Lab.

1. In TradingView open **MNQ1!** (or NQ1!) on the **5-minute** chart. Scroll left to load as much history as your plan allows.
2. Chart menu (the arrow next to the layout name) → **Export chart data…** → Time format: ISO or UNIX → Export.
3. Save the CSV in this folder. The lab always uses the newest CSV here:

```
python run.py lab                    # Silver Bullet on the newest export, with the Topstep check
python run.py lab --source "inputs/tradingview/my-export.csv"
```

The CSVs stay on your Mac (they aren't committed).
