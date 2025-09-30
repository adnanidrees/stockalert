import io, os, time, math, datetime as dt
import pandas as pd
import numpy as np
import streamlit as st

st.set_page_config(page_title="StockAlert — Price Watch & Alerts", page_icon="📈", layout="wide")
st.title("📈 StockAlert — Price Watch & Alerts")
st.caption("Upload watchlist CSV → fetch live prices (Yahoo Finance) → evaluate rules → export alerts CSV + WA/SMS text.")

# ---- Optional: Yahoo Finance
YF_OK = True
try:
    import yfinance as yf
except Exception:
    YF_OK = False

# ---------- Helpers ----------
def now_ts(tz="Asia/Karachi"):
    try:
        import pytz
        return dt.datetime.now(pytz.timezone(tz))
    except Exception:
        return dt.datetime.utcnow()

def normalize_symbol(row):
    """
    Tries to map user-friendly crypto tickers to Yahoo-style symbols.
    If 'yahoo' column provided in CSV, that takes priority.
    """
    ysym = str(row.get("yahoo") or "").strip()
    if ysym:
        return ysym
    typ  = (str(row.get("type") or "")).strip().lower()  # equity|crypto|fund|index
    sym  = (str(row.get("symbol") or "")).strip()
    if not sym: return ""
    if typ == "crypto":
        s = sym.upper()
        if "-USD" in s or "-USDT" in s:
            return s
        return f"{s}-USD"  # default USD pair
    return sym  # equities/funds: user should supply Yahoo symbol e.g., AAPL, MSFT, TSLA, ^GSPC, etc.

def fetch_price(symbol):
    if not YF_OK or not symbol:
        return None, "yfinance not available or symbol missing"
    try:
        tk = yf.Ticker(symbol)
        # Try fast live price
        p = tk.fast_info.get("last_price", None)
        if p is None:
            # Fallback to recent close
            hist = tk.history(period="1d", interval="1m")
            if hist is not None and len(hist) > 0:
                p = float(hist["Close"].iloc[-1])
        if p is None:
            return None, "price unavailable"
        return float(p), None
    except Exception as e:
        return None, str(e)

def eval_rule(direction, price, threshold):
    if price is None or threshold is None:
        return False
    d = (direction or "").lower().strip()
    if d in ("above", ">", "gte", "≥", "at/above"):
        return price >= threshold
    if d in ("below", "<", "lte", "≤", "at/below"):
        return price <= threshold
    return False

def fmt_money(x):
    try:
        return f"{float(x):,.2f}"
    except Exception:
        return str(x)

# ---------- UI: CSV Upload ----------
st.markdown("**CSV columns (suggested):** `symbol,type,direction,threshold,note,yahoo(optional)`")
st.code("""symbol,type,direction,threshold,note
AAPL,equity,above,210,Apple breakout watch
TSLA,equity,below,220,Buy-the-dip area
BTC,crypto,below,60000,Add more
ETH,crypto,above,2800,Take profit partial
^GSPC,index,below,5400,Macro risk-off
""", language="csv")

file = st.file_uploader("Upload watchlist CSV", type=["csv"])

with st.sidebar:
    st.header("Settings")
    tz = st.text_input("Timezone", "Asia/Karachi")
    batch_limit = st.slider("Max rows to check (preview)", 10, 2000, 200, step=10)
    throttle_s = st.slider("Delay between symbols (seconds)", 0, 5, 0)
    st.caption("Yahoo API polite use: big lists per minute me break rakhna behtar hai.")

    wa_prefix = st.text_input("WA/SMS prefix", "[ALERT]")
    add_change = st.checkbox("Include % change vs threshold", True)
    dry_run = st.checkbox("Dry run (simulate prices)", False)
    sim_price = st.number_input("If Dry run ON → Simulated price", 123.45, step=1.0)

st.markdown("---")

# ---------- Core action ----------
if file and st.button("🚀 Check now", type="primary", use_container_width=True):
    df = pd.read_csv(file).fillna("")
    if df.empty:
        st.error("CSV empty."); st.stop()

    # Normalize columns
    for c in ["symbol","type","direction","threshold","note","yahoo"]:
        if c not in df.columns: df[c] = ""
    # Coerce threshold numeric
    def num(x):
        try: return float(str(x).replace(",","").strip())
        except: return np.nan
    df["threshold_num"] = df["threshold"].apply(num)

    rows = df.to_dict(orient="records")[:batch_limit]
    out_rows = []
    errors = []

    with st.spinner("Fetching prices & evaluating…"):
        for i, r in enumerate(rows, 1):
            ysym = normalize_symbol(r)
            if dry_run:
                price, err = float(sim_price), None
            else:
                price, err = fetch_price(ysym)
            hit = eval_rule(r.get("direction"), price, r.get("threshold_num"))

            # Optional % difference vs threshold
            pct = None
            if add_change and price is not None and r.get("threshold_num"):
                try:
                    pct = round( (price - float(r["threshold_num"])) / float(r["threshold_num"]) * 100.0, 2)
                except Exception:
                    pct = None

            out_rows.append({
                **r,
                "yahoo_symbol": ysym,
                "last_price": price,
                "meets_rule": bool(hit),
                "delta_pct_vs_threshold": pct,
                "checked_at": now_ts(tz).strftime("%Y-%m-%d %H:%M:%S"),
                "error": err or "",
            })

            if throttle_s and not dry_run:
                time.sleep(throttle_s)

    out = pd.DataFrame(out_rows)
    st.success(f"Checked {len(out)} symbols.")
    st.dataframe(out[[
        "symbol","type","yahoo_symbol","direction","threshold","last_price","delta_pct_vs_threshold","meets_rule","note","error","checked_at"
    ]], use_container_width=True)

    # Hits first
    hits = out[out["meets_rule"] == True]
    misses = out[out["meets_rule"] != True]

    st.subheader("✅ Alerts triggered")
    st.dataframe(hits, use_container_width=True)

    with st.expander("All (including not-triggered)"):
        st.dataframe(misses, use_container_width=True)

    # Downloads
    buf = io.BytesIO(); out.to_csv(buf, index=False, encoding="utf-8")
    st.download_button("⬇️ Download alerts_all.csv", buf.getvalue(), "alerts_all.csv", "text/csv")

    if len(hits):
        buf2 = io.BytesIO(); hits.to_csv(buf2, index=False, encoding="utf-8")
        st.download_button("⬇️ Download alerts_only.csv", buf2.getvalue(), "alerts_only.csv", "text/csv")

        # WA/SMS helper text
        lines = []
        for rr in hits.to_dict(orient="records"):
            msg = f"{wa_prefix} {rr['symbol']} {rr['direction']} {rr['threshold']} → last {fmt_money(rr['last_price'])}"
            if add_change and rr.get("delta_pct_vs_threshold") is not None:
                msg += f" ({rr['delta_pct_vs_threshold']}%)"
            if rr.get("note"):
                msg += f" — {rr['note']}"
            lines.append(msg)
        st.download_button("⬇️ Download wa_sms.txt", "\n".join(lines).encode("utf-8"), "wa_sms.txt", "text/plain")

st.markdown("---")
st.subheader("Notes & Tips")
st.markdown("""
- **Yahoo symbol override**: Agar aapke market (e.g., PSX) ka exact Yahoo symbol pata ho to `yahoo` column me direct put kar dein.
- **Crypto**: `BTC, ETH …` ko app automatic `BTC-USD, ETH-USD` bana deta hai. Agar aapko USDT pair chahiye to CSV me `yahoo=BTC-USDT` de dein.
- **No background jobs**: Ye app sirf “Check now” par evaluate karta hai. Scheduling chahiye to aap OS cron/Windows Task Scheduler se browser open kara sakte ho (later, separate setup).
""")
