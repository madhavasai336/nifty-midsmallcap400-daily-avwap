import io
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import requests
import streamlit as st
import yfinance as yf

st.set_page_config(page_title="NIFTY MidSmallcap 400 Daily RED #3 AVWAP Scanner", layout="wide")
IST = ZoneInfo("Asia/Kolkata")

st.title("NIFTY MidSmallcap 400 — DAILY RED #3 MIDAS AVWAP Scanner")
st.caption("Scans completed daily candles and lists closes above the RED #3 highest-anchor MIDAS AVWAP.")

st.warning(
    "Market data is sourced from Yahoo Finance via yfinance (unofficial). "
    "Verify important prices with NSE/your broker. This scanner is not investment advice."
)

INDEX_URL = "https://nsearchives.nseindia.com/content/indices/ind_niftymidsmallcap400list.csv"
NIFTY_SYMBOL = "^NSEI"
LOOKBACK = 305

def fetch_constituents():
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Accept": "text/csv,*/*",
        "Referer": "https://www.nseindia.com/",
    }
    response = requests.get(INDEX_URL, headers=headers, timeout=25)
    response.raise_for_status()
    df = pd.read_csv(io.BytesIO(response.content))
    symbol_col = next((c for c in df.columns if str(c).strip().upper() == "SYMBOL"), None)
    if symbol_col is None:
        raise ValueError("Could not find SYMBOL column in the NSE constituent file.")
    symbols = df[symbol_col].dropna().astype(str).str.strip().unique().tolist()
    symbols = [s for s in symbols if s and s.upper() != "SYMBOL"]
    if len(symbols) < 350:
        raise ValueError(f"NSE returned only {len(symbols)} constituents; expected approximately 400.")
    return symbols

def normalize_download(raw, ticker):
    if raw is None or raw.empty:
        return pd.DataFrame()
    if isinstance(raw.columns, pd.MultiIndex):
        # yfinance may return either (field, ticker) or (ticker, field)
        if ticker in raw.columns.get_level_values(-1):
            raw = raw.xs(ticker, axis=1, level=-1)
        elif ticker in raw.columns.get_level_values(0):
            raw = raw.xs(ticker, axis=1, level=0)
        else:
            raw.columns = raw.columns.get_level_values(0)
    raw = raw.copy()
    raw.columns = [str(c).title() for c in raw.columns]
    needed = [c for c in ["High", "Close", "Volume"] if c in raw.columns]
    if len(needed) != 3:
        return pd.DataFrame()
    raw = raw[needed].dropna()
    if getattr(raw.index, "tz", None) is not None:
        raw.index = raw.index.tz_localize(None)
    return raw

def red3_value(df):
    # Mirrors the supplied Nubia getVwap(high, bars_back, volume) logic:
    # anchor is the highest high in the most recent 305 bars; bars_back=0 => na.
    if len(df) < LOOKBACK:
        return None
    window = df.tail(LOOKBACK)
    highs = window["High"].astype(float)
    volumes = window["Volume"].astype(float)
    anchor_pos = int(highs.to_numpy().argmax())
    bars_back = len(window) - 1 - anchor_pos
    if bars_back < 1:
        return None
    # Original Pine loop uses current bar through bars_back-1 prior bars,
    # excluding the anchor candle itself.
    used = window.iloc[-bars_back:]
    vol = used["Volume"].astype(float)
    high = used["High"].astype(float)
    total_vol = vol.sum()
    if total_vol <= 0:
        return None
    return float((high * vol).sum() / total_vol)

def download_prices(tickers, period="5y", batch_size=20):
    output = {}
    errors = []
    progress = st.progress(0)
    status = st.empty()
    batches = [tickers[i:i+batch_size] for i in range(0, len(tickers), batch_size)]
    for bi, batch in enumerate(batches):
        status.write(f"Downloading batch {bi+1}/{len(batches)} ({len(batch)} symbols)…")
        try:
            raw = yf.download(
                tickers=batch, period=period, interval="1d",
                auto_adjust=False, group_by="ticker", progress=False,
                threads=True, timeout=30
            )
            for ticker in batch:
                one = normalize_download(raw, ticker) if len(batch) > 1 else normalize_download(raw, ticker)
                if not one.empty:
                    output[ticker] = one
        except Exception as exc:
            errors.append(f"Batch {bi+1}: {exc}")
        progress.progress((bi + 1) / max(1, len(batches)))
        time.sleep(0.15)
    status.empty()
    progress.empty()
    return output, errors

with st.sidebar:
    st.header("Scan settings")
    mode = st.radio("Show results", ["Latest daily status", "All days above", "New cross above"])
    history_days = st.slider("History to display (completed trading days)", 1, 1000, 500)
    batch_size = st.slider("Stocks per batch", 5, 50, 20, 5)
    st.caption("RED #3 requires 305 daily bars. Current in-progress daily candle is excluded.")

if st.button("Run NIFTY MidSmallcap 400 DAILY scan", type="primary", use_container_width=True):
    try:
        with st.spinner("Loading NIFTY MidSmallcap 400 constituents…"):
            symbols = fetch_constituents()
        st.success(f"Loaded {len(symbols)} constituents.")
        tickers = [s + ".NS" for s in symbols]
        with st.spinner("Downloading NIFTY 50 and constituent daily data. This may take several minutes…"):
            market_raw = yf.download(NIFTY_SYMBOL, period="5y", interval="1d",
                                     auto_adjust=False, progress=False, threads=False)
            market = normalize_download(market_raw, NIFTY_SYMBOL)
            price_data, errors = download_prices(tickers, batch_size=batch_size)

        if market.empty:
            st.error("Could not download NIFTY 50 (^NSEI) data. Please try again later.")
            st.stop()

        market = market[["Close"]].rename(columns={"Close": "NIFTY 50 Close"})
        market.index = pd.to_datetime(market.index)
        rows = []
        completed_date = pd.Timestamp.now(tz=IST).date()
        for ticker, df in price_data.items():
            df = df.copy()
            df.index = pd.to_datetime(df.index)
            # Exclude today's candle while the Indian market session is in progress.
            if len(df) and df.index[-1].date() >= completed_date:
                df = df.iloc[:-1]
            if len(df) < LOOKBACK + 1:
                continue
            df["RED #3 AVWAP"] = pd.NA
            start = max(LOOKBACK - 1, len(df) - history_days - 1)
            for i in range(start, len(df)):
                val = red3_value(df.iloc[:i+1])
                if val is not None:
                    df.iloc[i, df.columns.get_loc("RED #3 AVWAP")] = val
            df = df.dropna(subset=["RED #3 AVWAP"])
            if df.empty:
                continue
            joined = df.join(market, how="left").dropna(subset=["NIFTY 50 Close"])
            joined["Above"] = joined["Close"] > joined["RED #3 AVWAP"]
            joined["Previous Above"] = joined["Above"].shift(1).fillna(False)
            if mode == "Latest daily status":
                selected = joined.tail(1)
            elif mode == "All days above":
                selected = joined[joined["Above"]].tail(history_days)
            else:
                selected = joined[joined["Above"] & ~joined["Previous Above"]].tail(history_days)
            for date, r in selected.iterrows():
                if mode == "Latest daily status" and not bool(r["Above"]):
                    continue
                rows.append({
                    "Symbol": ticker.replace(".NS", ""),
                    "Daily Date": date.strftime("%Y-%m-%d"),
                    "Daily Close": round(float(r["Close"]), 2),
                    "RED #3 AVWAP": round(float(r["RED #3 AVWAP"]), 2),
                    "NIFTY 50 Close": round(float(r["NIFTY 50 Close"]), 2),
                    "Difference": round(float(r["Close"] - r["RED #3 AVWAP"]), 2),
                })

        result = pd.DataFrame(rows)
        if result.empty:
            st.info("No matching stocks found for the selected scan mode, or sufficient history was unavailable.")
        else:
            result = result.sort_values(["Daily Date", "Symbol"], ascending=[False, True])
            st.success(f"Found {len(result)} matching rows.")
            search = st.text_input("Search symbol")
            if search:
                result = result[result["Symbol"].str.contains(search.strip(), case=False)]
            st.dataframe(result, use_container_width=True, hide_index=True)
            st.download_button(
                "Download results as CSV",
                result.to_csv(index=False).encode("utf-8"),
                file_name="nifty_midsmallcap400_daily_red3_avwap.csv",
                mime="text/csv",
            )
        if errors:
            with st.expander(f"Download warnings ({len(errors)})"):
                for err in errors:
                    st.write(err)
        st.caption("Yahoo Finance data is unofficial. Cross-check results with NSE/your broker and TradingView.")
    except Exception as exc:
        st.error(f"Scan could not be completed: {exc}")
        st.exception(exc)
else:
    st.info("Choose the scan settings and click Run NIFTY MidSmallcap 400 DAILY scan.")
