"""CreditLens web app: type a ticker, get an explainable credit scorecard.

Run locally:   streamlit run app.py
Deploy free:   Streamlit Community Cloud, pointed at this repo.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import streamlit as st

from creditlens.edgar import EdgarClient, EdgarError
from creditlens.explain import rationale
from creditlens.metrics import extract
from creditlens.report import GRADE_COLORS, to_dict
from creditlens.scoring import assess

EXAMPLE_FILE = Path(__file__).parent / "examples" / "example_facts.json"
SUGGESTIONS = ["AAPL", "F", "DAL", "MCD", "NFLX", "CCL"]

st.set_page_config(page_title="CreditLens", page_icon="📊", layout="centered")


def user_agent() -> str:
    """The SEC wants a name and email with every request. On Streamlit Cloud
    set it under Settings → Secrets as SEC_USER_AGENT = "Name email"."""
    try:
        if "SEC_USER_AGENT" in st.secrets:
            return st.secrets["SEC_USER_AGENT"]
    except Exception:  # no secrets file when running locally
        pass
    return os.environ.get("SEC_USER_AGENT", "")


@st.cache_resource
def client() -> EdgarClient:
    return EdgarClient(user_agent())


# Cache results for a day so repeat lookups never hit the SEC again.
@st.cache_data(ttl=24 * 3600, show_spinner=False)
def score(ticker: str) -> dict:
    if ticker == "DEMO":
        facts = json.loads(EXAMPLE_FILE.read_text())
    else:
        facts = client().company_facts(ticker)
    a = assess(extract(facts, ticker))
    text, src = rationale(a)  # template only: no API key on a public site
    return to_dict(a, text, src)


# ---- page ----------------------------------------------------------------

st.title("CreditLens")
st.caption("Explainable credit scorecards from public SEC filings. "
           "Every number links to the filing it came from.")

if "ticker" not in st.session_state:
    # Shareable links: /?ticker=F opens straight to Ford's scorecard.
    st.session_state.ticker = st.query_params.get("ticker", "").strip().upper()

with st.form("lookup"):
    col1, col2 = st.columns([3, 1])
    typed = col1.text_input("US stock ticker", value=st.session_state.ticker,
                            placeholder="e.g. AAPL", label_visibility="collapsed")
    submitted = col2.form_submit_button("Score it", use_container_width=True)
if submitted:
    st.session_state.ticker = typed.strip().upper()

def _pick_suggestion():
    choice = st.session_state.get("suggestion")
    if choice:
        st.session_state.ticker = choice
        st.session_state.suggestion = None  # so the same chip can be picked again


st.pills("Try one:", SUGGESTIONS + ["DEMO"], key="suggestion",
         on_change=_pick_suggestion)

ticker = st.session_state.ticker
if ticker:
    st.query_params["ticker"] = ticker
if not ticker:
    st.info("Enter a ticker to see its scorecard. Banks and insurers aren't "
            "supported: their balance sheets work differently.")
    st.stop()

if ticker != "DEMO" and "@" not in user_agent():
    st.error("This app isn't configured yet: set SEC_USER_AGENT to your name "
             "and email (see the README).")
    st.stop()

try:
    with st.spinner(f"Reading {ticker}'s filings from SEC EDGAR…"):
        r = score(ticker)
except EdgarError as exc:
    st.error(str(exc))
    st.stop()
except ValueError as exc:
    st.warning(f"Couldn't score {ticker}: {exc}")
    st.stop()
except Exception:
    st.error("Something went wrong talking to the SEC. Try again in a minute.")
    st.stop()

# Header: company and grade
left, right = st.columns([3, 1])
with left:
    st.subheader(f"{r['company']} ({r['ticker'] or 'demo'})")
    st.caption(f"Fiscal year ending {r['fiscal_year_end']} · CIK {r['cik']}")
with right:
    color = GRADE_COLORS.get(r["grade"], "#555")
    st.markdown(
        f"<div style='background:{color};color:#fff;border-radius:10px;"
        f"padding:8px;text-align:center;font-size:28px;font-weight:700;"
        f"line-height:1.1'>{r['grade']}<div style='font-size:12px;"
        f"font-weight:500'>{r['score']:.0f}/100</div></div>",
        unsafe_allow_html=True)

if ticker == "DEMO":
    st.info("This is a made-up example company, so its filing links won't open.")

st.write(r["rationale"])

st.markdown("#### Factors")
for f in r["factors"]:
    pts = f["points"]
    c1, c2 = st.columns([3, 1])
    c1.markdown(f"**{f['name']}** · weight {f['weight'] * 100:.0f}%")
    c2.markdown(f"<div style='text-align:right'><b>{f['display']}</b></div>",
                unsafe_allow_html=True)
    if pts is not None:
        st.progress(int(round(pts)), text=f"{pts:.0f} points")
    st.caption(f["explanation"])

with st.expander(f"Sources: {len(r['facts'])} facts from SEC filings"):
    for x in r["facts"]:
        st.markdown(
            f"**{x['id']}** `{x['concept']}` = {x['value']:,.0f} USD "
            f"(period ending {x['period_end']}, {x['form']} filed {x['filed']}) · "
            f"[filing]({x['url']})")

for note in r["notes"]:
    st.caption(f"Note: {note}")

st.divider()
st.caption("Illustrative scorecard, not an official credit rating or investment "
           "advice. XBRL tagging varies by company, so check the linked filings. "
           "[Source code](https://github.com/YOURNAME/creditlens)")
