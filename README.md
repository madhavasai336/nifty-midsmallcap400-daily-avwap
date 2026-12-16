# NIFTY 500 RED #3 MIDAS AVWAP Scanner

A Streamlit website that scans NIFTY 500 stocks for completed weekly closes above the RED #3 highest-anchor MIDAS AVWAP.

## What it displays
- Stock symbol
- Weekly candle date
- Weekly closing price
- RED #3 MIDAS AVWAP
- NIFTY 50 weekly close for the same calendar week
- Difference between stock close and RED #3 AVWAP
- CSV export and symbol search

## Important calculation note
The RED #3 calculation is implemented from the supplied Nubia MIDAS logic:
- 305-week highest-high anchor lookback
- `highestbars(305)`-style most-recent highest high selection
- volume-weighted average of weekly highs using the original `getVwap(high, len, volume)` window
- the original `len < 1` behavior returns `na`

Please compare several sample values against TradingView before relying on the scanner.

## Data and limitations
- Data is downloaded from Yahoo Finance through `yfinance`; this is an unofficial source and may be delayed, incomplete, rate-limited, or change without notice.
- The NIFTY 500 constituents are fetched from the NSE archive CSV endpoint. NSE may block automated requests at times.
- The NIFTY 50 weekly close is fetched from Yahoo Finance ticker `^NSEI`. If unavailable, that column is left blank and the diagnostics will report the issue.
- Only completed weekly candles are included.
- The app requires enough weekly history to calculate the 305-week anchor.

## Run locally
1. Install Python 3.10 or newer.
2. Open a terminal in this folder.
3. Run:
   ```bash
   pip install -r requirements.txt
   streamlit run app.py
   ```

## Publish a free website with Streamlit Community Cloud
1. Create a GitHub account if you do not already have one.
2. Create a new public GitHub repository.
3. Upload `app.py` and `requirements.txt` (README is optional).
4. Open https://share.streamlit.io/ and sign in with GitHub.
5. Choose the repository, branch, and `app.py` as the main file.
6. Deploy. Streamlit will provide a public website URL.

The first full scan can take several minutes. If the data provider throttles requests, reduce the stocks-per-batch setting and try again.
