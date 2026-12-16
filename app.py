import io
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import requests
import streamlit as st
import yfinance as yf

st.set_page_config(page_title="NIFTY 500 RED #3 AVWAP Scanner", layout="wide")
IST = ZoneInfo("Asia/Kolkata")

st.title("NIFTY 500 — Weekly RED #3 MIDAS AVWAP Scanner")
st.caption("Scans completed weekly candles and lists closes above the RED #3 highest-anchor VWAP.")

st.warning(
    "Market data is sourced from Yahoo Finance via yfinance (unofficial). "
    "Verify important prices with NSE/your broker. The scanner is not investment advice."
)

NIFTY500_URL = "https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv"

@st.cache_data(ttl=24 * 60 * 60, show_spinner=False)
def load_constituents():
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Accept": "text/csv,application/csv,*/*",
        "Referer": "https://www.nseindia.com/"
    }
    r = requests.get(NIFTY500_URL, headers=headers, timeout=25)
    r.raise_for_status()
    df = pd.read_csv(io.BytesIO(r.content))
    if "Symbol" not in df.columns:
        raise ValueError("NIFTY 500 CSV did not contain a Symbol column.")
    out = df[["Symbol"]].dropna().drop_duplicates()
    out["Symbol"] = out["Symbol"].astype(str).str.strip()
    out["Ticker"] = out["Symbol"] + ".NS"
    return out.reset_index(drop=True)

@st.cache_data(ttl=6 * 60 * 60, show_spinner=False)
def download_weekly(tickers_tuple, period="5y"):
    tickers = list(tickers_tuple)
    if not tickers:
        return pd.DataFrame()
    data = yf.download(
        tickers=tickers,
        period=period,
        interval="1wk",
        auto_adjust=False,
        group_by="ticker",
        threads=True,
        progress=False
    )
    return data

@st.cache_data(ttl=6 * 60 * 60, show_spinner=False)
def download_index():
    return yf.download(
        tickers="^NSEI",
        period="5y",
        interval="1wk",
        auto_adjust=False,
        progress=False
    )

def extract_ticker_frame(raw, ticker, multi):
    if raw is None or raw.empty:
        return pd.DataFrame()
    if multi:
        if ticker not in raw.columns.get_level_values(0):
            return pd.DataFrame()
        frame = raw[ticker].copy()
    else:
        frame = raw.copy()
    needed = ["High", "Close", "Volume"]
    if not all(c in frame.columns for c in needed):
        return pd.DataFrame()
    frame = frame[needed].dropna(subset=["High", "Close"])
    frame.index = pd.to_datetime(frame.index)
    if frame.index.tz is not None:
        frame.index = frame.index.tz_convert(IST).tz_localize(None)
    return frame.sort_index()

def is_completed_week(ts, now_ist):
    # Weekly bars are labelled by Yahoo with a date within the week.
    # Exclude the current calendar week until it has fully ended.
    local_date = pd.Timestamp(ts).date()
    monday = local_date - timedelta(days=local_date.weekday())
    current_monday = now_ist.date() - timedelta(days=now_ist.weekday())
    return monday < current_monday

def red3_series(frame, length=305):
    """Reproduce Nubia's getMidas(highestbars, true) / getVwap(high, len, volume)."""
    highs = frame["High"].astype(float).to_numpy()
    volumes = frame["Volume"].fillna(0).astype(float).to_numpy()
    result = [float("nan")] * len(frame)
    for i in range(len(frame)):
        start = max(0, i - length + 1)
        window = highs[start:i + 1]
        if len(window) == 0 or pd.isna(window).all():
            continue
        max_high = float(pd.Series(window).max())
        # highestbars() resolves equal highs to the most recent occurrence.
        anchor_candidates = [j for j in range(i, start - 1, -1)
                             if pd.notna(highs[j]) and highs[j] == max_high]
        if not anchor_candidates:
            continue
        anchor_idx = anchor_candidates[0]
        bars_back = i - anchor_idx
        # Original Pine getVwap() returns na when len < 1.
        if bars_back < 1:
            continue
        first = i - bars_back + 1
        numerator = 0.0
        denominator = 0.0
        for j in range(i, first - 1, -1):
            v = volumes[j]
            h = highs[j]
            if pd.notna(h) and pd.notna(v):
                numerator += h * v
                denominator += v
        if denominator > 0:
            result[i] = numerator / denominator
    return pd.Series(result, index=frame.index, name="RED #3 AVWAP")

def week_key(ts):
    d = pd.Timestamp(ts).date()
    monday = d - timedelta(days=d.weekday())
    return monday.isoformat()

def run_scan(symbols, batch_size, period, lookback_weeks, mode, progress_bar, status_box):
    now = datetime.now(IST)
    all_rows = []
    errors = []
    index_close_map = {}

    try:
        idx = download_index()
        if not idx.empty and "Close" in idx.columns:
            idx = idx[["Close"]].dropna()
            idx.index = pd.to_datetime(idx.index)
            if idx.index.tz is not None:
                idx.index = idx.index.tz_convert(IST).tz_localize(None)
            for dt, row in idx.iterrows():
                if is_completed_week(dt, now):
                    index_close_map[week_key(dt)] = float(row["Close"])
    except Exception as e:
        errors.append(f"NIFTY 50 index data unavailable: {e}")

    total = len(symbols)
    for start in range(0, total, batch_size):
        batch = symbols[start:start + batch_size]
        try:
            raw = download_weekly(tuple(batch), period)
            multi = isinstance(raw.columns, pd.MultiIndex)
            for ticker in batch:
                try:
                    frame = extract_ticker_frame(raw, ticker, multi)
                    if frame.empty or len(frame) < 306:
                        errors.append(f"{ticker}: insufficient weekly history ({len(frame)} bars)")
                        continue
                    frame = frame.loc[[is_completed_week(d, now) for d in frame.index]].copy()
                    if frame.empty:
                        errors.append(f"{ticker}: no completed weekly candles")
                        continue
                    frame["RED3"] = red3_series(frame, 305)
                    frame["WeekKey"] = [week_key(d) for d in frame.index]
                    frame["NIFTY50 Close"] = frame["WeekKey"].map(index_close_map)
                    frame["Difference"] = frame["Close"] - frame["RED3"]
                    frame = frame.dropna(subset=["RED3", "Close"])
                    if frame.empty:
                        errors.append(f"{ticker}: RED #3 value not available yet")
                        continue
                    if mode == "Latest weekly status":
                        frame = frame.tail(1)
                    else:
                        frame = frame.tail(lookback_weeks)
                    above = frame["Close"] > frame["RED3"]
                    if mode == "New cross above":
                        previous = frame["Close"].shift(1) <= frame["RED3"].shift(1)
                        qualifying = above & previous
                    else:
                        qualifying = above
                    hits = frame.loc[qualifying]
                    for dt, row in hits.iterrows():
                        all_rows.append({
                            "Symbol": ticker.replace(".NS", ""),
                            "Weekly date": pd.Timestamp(dt).strftime("%d-%b-%Y"),
                            "Weekly close": round(float(row["Close"]), 2),
                            "RED #3 AVWAP": round(float(row["RED3"]), 2),
                            "NIFTY 50 weekly close": round(float(row["NIFTY50 Close"]), 2)
                                if pd.notna(row["NIFTY50 Close"]) else None,
                            "Close − AVWAP": round(float(row["Difference"]), 2)
                        })
                except Exception as e:
                    errors.append(f"{ticker}: {e}")
        except Exception as e:
            errors.append(f"Batch starting {batch[0]} failed: {e}")
        done = min(start + batch_size, total)
        progress_bar.progress(done / total)
        status_box.info(f"Processed {done} of {total} stocks…")
        time.sleep(0.15)

    result = pd.DataFrame(all_rows)
    if not result.empty:
        result["_date"] = pd.to_datetime(result["Weekly date"], format="%d-%b-%Y")
        result = result.sort_values(["_date", "Symbol"], ascending=[False, True]).drop(columns="_date")
    return result, errors

with st.sidebar:
    st.header("Scan settings")
    mode = st.radio("Show results", ["Latest weekly status", "All weeks above", "New cross above"], index=0)
    weeks = st.slider("History to display", min_value=4, max_value=52, value=52)
    batch_size = st.select_slider("Stocks per batch", options=[10, 20, 30, 40, 50], value=20)
    period = st.selectbox("Market history download", ["max", "10y", "5y"], index=0)
    st.caption("305 weekly bars are required for the RED #3 anchor calculation.")

if "scan_result" not in st.session_state:
    st.session_state.scan_result = None
if "scan_errors" not in st.session_state:
    st.session_state.scan_errors = []

if st.button("Run NIFTY 500 scan", type="primary", use_container_width=True):
    progress = st.progress(0)
    status = st.empty()
    try:
        constituents = load_constituents()
        symbols = constituents["Ticker"].tolist()
        results, errors = run_scan(symbols, batch_size, period, weeks, mode, progress, status)
        st.session_state.scan_result = results
        st.session_state.scan_errors = errors
        status.success(f"Scan finished. {len(results)} matching rows found.")
    except Exception as e:
        st.error(f"Unable to start scan: {e}")

results = st.session_state.scan_result
if results is not None:
    st.subheader(f"Matching stocks and weeks: {len(results)}")
    if results.empty:
        st.info("No stocks matched the selected condition, or market data was unavailable. Check the scan diagnostics below.")
    else:
        query = st.text_input("Search stock symbol")
        display = results.copy()
        if query.strip():
            display = display[display["Symbol"].str.contains(query.strip().upper(), na=False)]
        st.dataframe(display, use_container_width=True, hide_index=True)
        csv = display.to_csv(index=False).encode("utf-8")
        st.download_button("Download results as CSV", csv, "nifty500_red3_avwap_scan.csv", "text/csv")
    with st.expander(f"Scan diagnostics ({len(st.session_state.scan_errors)} messages)"):
        if st.session_state.scan_errors:
            st.text("\n".join(st.session_state.scan_errors[:500]))
        else:
            st.success("No data errors reported.")
else:
    st.info("Choose the scan settings and click **Run NIFTY 500 scan**.")

st.caption("This app reports completed weekly candles only. The latest in-progress week is excluded.")
