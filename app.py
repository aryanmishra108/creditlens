"""CreditLens web app: type a ticker, get an explainable credit scorecard.

Run locally:   streamlit run app.py
Deploy free:   Streamlit Community Cloud, pointed at this repo.
"""

from __future__ import annotations

import json
import os
from datetime import date
from html import escape
from pathlib import Path

import streamlit as st

from creditlens.edgar import EdgarClient, EdgarError
from creditlens.explain import rationale
from creditlens.metrics import extract
from creditlens.report import to_dict
from creditlens.scoring import GRADES, assess

EXAMPLE_FILE = Path(__file__).parent / "examples" / "example_facts.json"
EXAMPLES = {
    "Apple": "AAPL", "Ford": "F", "Delta": "DAL", "McDonald's": "MCD",
    "Netflix": "NFLX", "Carnival": "CCL", "Sample company": "DEMO",
}
SCALE = [g for _, g in GRADES]          # AAA ... CC
INVESTMENT_GRADE = {"AAA", "AA", "A", "BBB"}

st.set_page_config(page_title="CreditLens", page_icon="📊", layout="centered")

# ---- look and feel --------------------------------------------------------
# Public Sans is the US government's typeface, a nod to where the data comes
# from. Spectral sets the written rationale like an analyst's note.
CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Public+Sans:wght@400;500;600;700&family=Spectral:ital,wght@0,400;0,500;1,400&display=swap');

:root {
  --ink: #14213D;      /* navy ink: headings, bars */
  --slate: #4A5670;    /* body text */
  --mist: #8A94A8;     /* quiet text */
  --rule: #D5DBE5;     /* lines */
  --page: #F3F5F8;     /* page */
  --sheet: #FFFFFF;    /* the scorecard sheet */
  --ig: #1F6F6B;       /* investment grade */
  --spec: #8E2C3A;     /* speculative grade */
  --note: #26324D;     /* rationale text */
  --track: #E7EBF1;    /* empty part of a bar */
  --ig-soft: #BFD8D6;
  --spec-soft: #E3C3C8;
  --field: #E6EAF0;    /* input background */
}
.stApp { background: var(--page); }
[data-testid="stWidgetLabel"] p, .stSpinner, .stSpinner p { color: var(--slate) !important; }
[data-testid="stTextInput"] input { background: var(--field) !important; color: var(--ink) !important;
  -webkit-text-fill-color: var(--ink) !important; }
[data-testid="stTextInput"] input::placeholder { color: var(--mist) !important;
  -webkit-text-fill-color: var(--mist) !important; }
[data-testid="stFormSubmitButton"] button { background: var(--ink) !important;
  border-color: var(--ink) !important; color: var(--page) !important; }
[data-testid="stFormSubmitButton"] button p { color: var(--page) !important; }
[data-testid="stButtonGroup"] button { background: transparent !important;
  border-color: var(--rule) !important; color: var(--ink) !important; }
[data-testid="stButtonGroup"] button p { color: var(--ink) !important; }
[data-testid="stToggle"] p { color: var(--slate) !important; }
html, body, [class*="st-"], .stMarkdown, button, input {
  font-family: 'Public Sans', system-ui, sans-serif !important;
}
header[data-testid="stHeader"], #MainMenu, footer, [data-testid="stHeaderActionElements"] { display: none !important; }
.block-container { padding-top: 3rem; max-width: 760px; }

.cl-brand { font-size: 2.6rem; font-weight: 700; color: var(--ink) !important;
  letter-spacing: -0.03em; line-height: 1; margin: 0; }
.cl-tagline { color: var(--slate); font-size: 1.05rem; margin: .5rem 0 1.5rem; }

.cl-sheet { background: var(--sheet); border: 1px solid var(--rule);
  border-radius: 4px; padding: 2rem 2rem 1.5rem; margin-top: 1.5rem; color: var(--slate); }
.cl-company { color: var(--ink); font-size: 1.6rem; font-weight: 700;
  letter-spacing: -0.02em; margin: 0; line-height: 1.2; }
.cl-meta { color: var(--mist); font-size: .9rem; margin-top: .25rem; }

.cl-verdict { display: flex; align-items: baseline; gap: 1rem; margin: 1.75rem 0 .75rem; }
.cl-grade { font-size: 3.6rem; font-weight: 700; line-height: .9; letter-spacing: -0.04em; }
.cl-score { color: var(--slate); font-size: 1rem; }
.cl-score b { color: var(--ink); font-variant-numeric: tabular-nums; }

/* The rating scale: the one bold element on the page. */
.cl-scale { display: grid; grid-template-columns: repeat(8, 1fr); margin: .5rem 0 .4rem; }
.cl-step { text-align: center; font-size: .8rem; font-weight: 600; padding: .45rem 0;
  color: var(--mist); border-top: 3px solid var(--rule); }
.cl-step.ig { border-top-color: var(--ig-soft); }
.cl-step.spec { border-top-color: var(--spec-soft); }
.cl-step.cut { box-shadow: inset 2px 0 0 var(--ink); }
.cl-step.on { color: var(--sheet); border-radius: 0 0 3px 3px; }
.cl-step.on.ig { background: var(--ig); border-top-color: var(--ig); }
.cl-step.on.spec { background: var(--spec); border-top-color: var(--spec); }
.cl-scale-key { display: flex; justify-content: space-between; font-size: .8rem; color: var(--mist); }
.cl-scale-key span:first-child { width: 50%; }

.cl-note { font-family: 'Spectral', Georgia, serif; font-size: 1.12rem;
  line-height: 1.65; color: var(--note); margin: 1.75rem 0 2rem; max-width: 64ch; }

.cl-h { color: var(--ink); font-size: 1rem; font-weight: 700; margin: 0 0 .25rem; }
.cl-factor { display: grid; grid-template-columns: 1fr 5.5rem 9rem; gap: 1rem;
  padding: 1rem 0; border-top: 1px solid var(--rule); align-items: start; }
.cl-fname { color: var(--ink); font-weight: 600; }
.cl-fname small { color: var(--mist); font-weight: 400; margin-left: .35rem; }
.cl-fwhy { font-size: .88rem; line-height: 1.5; margin-top: .2rem; }
.cl-fval { color: var(--ink); font-weight: 600; text-align: right;
  font-variant-numeric: tabular-nums; }
.cl-bar { height: 6px; background: var(--track); border-radius: 3px; margin-top: .55rem; }
.cl-bar i { display: block; height: 100%; background: var(--ink); border-radius: 3px; }
.cl-pts { font-size: .8rem; color: var(--mist); margin-top: .3rem; font-variant-numeric: tabular-nums; }

.cl-sources { margin-top: 1.25rem; border-top: 1px solid var(--rule); padding-top: .9rem; font-size: .88rem; }
.cl-sources summary { cursor: pointer; color: var(--ink); font-weight: 600; }
.cl-sources ol { padding-left: 1.3rem; margin: .75rem 0 0; }
.cl-sources code { color: var(--ink); background: var(--track); }
.cl-sources li { margin: .35rem 0; font-variant-numeric: tabular-nums; }
.cl-sources a, .cl-foot a { color: var(--ig); }
.cl-notes { font-size: .85rem; color: var(--mist); margin-top: 1rem; }
.cl-credit { font-size: .9rem; color: var(--slate); margin: 0 0 2rem; }
.cl-credit a { color: var(--ig); }
.cl-foot { font-size: .8rem; color: var(--mist); margin: 2rem 0 1rem; line-height: 1.5; }

@media (max-width: 560px) {
  .block-container { padding-top: 1.5rem; }
  .cl-sheet { padding: 1.25rem 1rem; }
  .cl-factor { grid-template-columns: 1fr auto; }
  .cl-factor .cl-fbar { grid-column: 1 / -1; }
  .cl-step { font-size: .7rem; }
  .cl-fname small { display: block; margin-left: 0; }
}
</style>
"""
DARK_CSS = """
<style>
:root {
  --ink: #E6EBF3; --slate: #B4BED0; --mist: #8290A8; --rule: #2B3856;
  --page: #0E1626; --sheet: #16213A; --ig: #5CB8AF; --spec: #E58A98;
  --note: #D6DDEA; --track: #26324D; --ig-soft: #2E5753; --spec-soft: #5C3440;
  --field: #1E2A45;
}
</style>
"""

st.markdown(CSS, unsafe_allow_html=True)
if st.session_state.get("dark"):
    st.markdown(DARK_CSS, unsafe_allow_html=True)


# ---- data -----------------------------------------------------------------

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


# ---- rendering ------------------------------------------------------------

def flat(html: str) -> str:
    """Strip indentation, or Markdown would show the HTML as a code block."""
    return "".join(line.strip() for line in html.splitlines())


def long_date(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.strftime('%B')} {d.day}, {d.year}"


def scale_html(grade: str) -> str:
    steps = []
    for g in SCALE:
        cls = ["cl-step", "ig" if g in INVESTMENT_GRADE else "spec"]
        if g == "BB":
            cls.append("cut")           # the investment-grade line
        if g == grade:
            cls.append("on")
        steps.append(f'<div class="{" ".join(cls)}">{g}</div>')
    return (f'<div class="cl-scale">{"".join(steps)}</div>'
            '<div class="cl-scale-key"><span>Investment grade</span>'
            '<span>Speculative grade</span></div>')


def sheet_html(r: dict, demo: bool) -> str:
    color = "var(--ig)" if r["grade"] in INVESTMENT_GRADE else "var(--spec)"
    who = "Made-up sample company" if demo else f"{escape(r['ticker'])}, SEC CIK {r['cik']}"

    factors = []
    for f in r["factors"]:
        pts = f["points"]
        bar = (f'<div class="cl-bar"><i style="width:{pts:.0f}%"></i></div>'
               f'<div class="cl-pts">{pts:.0f} of 100 points</div>'
               if pts is not None else '<div class="cl-pts">Not scored</div>')
        factors.append(f"""
        <div class="cl-factor">
          <div><div class="cl-fname">{escape(f['name'])}<small>{f['weight'] * 100:.0f}% of score</small></div>
               <div class="cl-fwhy">{escape(f['explanation'])}</div></div>
          <div class="cl-fval">{escape(f['display'])}</div>
          <div class="cl-fbar">{bar}</div>
        </div>""")

    sources = "".join(
        f"<li><code>{escape(x['concept'])}</code>: ${x['value']:,.0f}, "
        f"period ending {long_date(x['period_end'])}, from the {escape(x['form'])} "
        f"filed {long_date(x['filed'])}. "
        + ("" if demo else f'<a href="{escape(x["url"])}" target="_blank">Open filing</a>')
        + "</li>" for x in r["facts"])
    notes = "".join(f"<div>{escape(n)}</div>" for n in r["notes"])
    demo_note = ("<div>This sample company is made up, so it has no filings to open.</div>"
                 if demo else "")

    return f"""
    <div class="cl-sheet">
      <div class="cl-company">{escape(r['company'])}</div>
      <div class="cl-meta">{who}. Fiscal year ended {long_date(r['fiscal_year_end'])}.</div>

      <div class="cl-verdict">
        <div class="cl-grade" style="color:{color}">{escape(r['grade'])}</div>
        <div class="cl-score">Scorecard grade, <b>{r['score']:.0f}</b> out of 100</div>
      </div>
      {scale_html(r['grade'])}

      <div class="cl-note">{escape(r['rationale'])}</div>

      <div class="cl-h">How the score is built</div>
      {''.join(factors)}

      <details class="cl-sources">
        <summary>Where every number comes from ({len(r['facts'])} values)</summary>
        <ol>{sources}</ol>
      </details>
      <div class="cl-notes">{notes}{demo_note}</div>
    </div>"""


# ---- page -----------------------------------------------------------------

head, switch = st.columns([4, 1], vertical_alignment="center")
switch.toggle("Dark mode", key="dark")
head.markdown('<h1 class="cl-brand">CreditLens</h1>', unsafe_allow_html=True)
st.markdown(''
            '<p class="cl-tagline">Credit scorecards built from a company\'s own SEC '
            'filings, with every number traced back to its source.</p>',
            unsafe_allow_html=True)

if "ticker" not in st.session_state:
    # Shareable links: /?ticker=F opens straight to Ford's scorecard.
    st.session_state.ticker = st.query_params.get("ticker", "").strip().upper()

with st.form("lookup", border=False):
    col1, col2 = st.columns([3, 1], vertical_alignment="bottom")
    typed = col1.text_input("Stock ticker", value=st.session_state.ticker,
                            placeholder="For example, F for Ford")
    submitted = col2.form_submit_button("Score company", type="primary",
                                        use_container_width=True)
if submitted:
    st.session_state.ticker = typed.strip().upper()


def _pick_example():
    choice = st.session_state.get("example")
    if choice:
        st.session_state.ticker = EXAMPLES[choice]
        st.session_state.example = None   # so the same one can be picked again


st.pills("Or try", list(EXAMPLES), key="example", on_change=_pick_example)

ticker = st.session_state.ticker
if ticker:
    st.query_params["ticker"] = ticker
else:
    st.markdown('<div class="cl-foot">Works for US companies that file 10-K reports. '
                'Banks and insurers aren\'t supported, because borrowing is their '
                'business and the ratios mean something else.</div>',
                unsafe_allow_html=True)
    st.stop()

if ticker != "DEMO" and "@" not in user_agent():
    st.error("The site isn't set up yet. Add SEC_USER_AGENT (your name and email) "
             "to the app's secrets, as described in the README.")
    st.stop()

try:
    with st.spinner(f"Reading {ticker}'s filings from SEC EDGAR"):
        r = score(ticker)
except EdgarError as exc:
    st.error(str(exc))
    st.stop()
except ValueError as exc:
    st.warning(f"{ticker} can't be scored: {exc}")
    st.stop()
except Exception:
    st.error("The SEC didn't respond. Wait a minute and score the company again.")
    st.stop()

st.markdown(flat(sheet_html(r, demo=(ticker == "DEMO"))), unsafe_allow_html=True)

st.markdown(
    '<div class="cl-foot">This is an illustrative scorecard, not an official credit '
    'rating or investment advice. Companies tag their filings differently, so check '
    'the linked filings before relying on a number. '
    '<a href="https://github.com/YOURNAME/creditlens">Source code on GitHub</a>.</div>'
    '<div class="cl-credit">Built by Aryan Mishra, BITS Pilani. '
    '<a href="mailto:mishra.aryan618@gmail.com">mishra.aryan618@gmail.com</a></div>',
    unsafe_allow_html=True)
