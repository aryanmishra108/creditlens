"""Write the results as JSON and as a single self-contained HTML page."""

from __future__ import annotations

import json
import re
from datetime import date
from html import escape

from .explain import fact_table
from .scoring import Assessment

GRADE_COLORS = {"AAA": "#1a7f37", "AA": "#2d8f47", "A": "#4c9a2a", "BBB": "#9a7b0a",
                "BB": "#c2620a", "B": "#c4410b", "CCC": "#b42318", "CC": "#8f1d14"}


def to_dict(a: Assessment, rationale: str, source: str) -> dict:
    fin = a.financials
    return {
        "company": fin.name, "ticker": fin.ticker, "cik": fin.cik,
        "fiscal_year_end": fin.fiscal_year_end,
        "score": a.score, "grade": a.grade,
        "rationale": rationale, "rationale_source": source,
        "factors": [
            {"key": f.key, "name": f.name, "weight": f.weight, "value": f.value,
             "display": f.display, "points": None if f.score is None else round(f.score, 1),
             "explanation": f.explanation}
            for f in a.factors
        ],
        "facts": fact_table(a),
        "notes": a.notes,
    }


def _linkify(text: str, facts: list[dict]) -> str:
    urls = {f["id"]: f["url"] for f in facts}
    def repl(m: re.Match) -> str:
        fid = m.group(1)
        if fid in urls:
            return f'<a class="cite" href="{escape(urls[fid])}" title="Open the filing">[{fid}]</a>'
        return m.group(0)
    return re.sub(r"\[(F\d+)\]", repl, escape(text))


def _card(d: dict) -> str:
    color = GRADE_COLORS.get(d["grade"], "#555")
    rows = []
    for f in d["factors"]:
        pts = "—" if f["points"] is None else f"{f['points']:.0f}"
        bar = 0 if f["points"] is None else f["points"]
        rows.append(f"""
        <tr>
          <td><strong>{escape(f['name'])}</strong><div class="muted">{escape(f['explanation'])}</div></td>
          <td class="num">{escape(f['display'])}</td>
          <td class="num">{f['weight'] * 100:.0f}%</td>
          <td class="pts"><div class="bar"><span style="width:{bar}%"></span></div>{pts}</td>
        </tr>""")
    facts = "".join(
        f"""<li><strong>{escape(x['id'])}</strong> {escape(x['concept'])} =
        {x['value']:,.0f} USD (period ending {escape(x['period_end'])},
        {escape(x['form'])} filed {escape(x['filed'])}) ·
        <a href="{escape(x['url'])}">filing</a></li>""" for x in d["facts"])
    notes = "".join(f"<li>{escape(n)}</li>" for n in d["notes"])
    source = "Written by Claude from the facts below" if d["rationale_source"] == "llm" \
        else "Generated from the scorecard"
    return f"""
  <section class="card">
    <header>
      <div>
        <h2>{escape(d['company'])} <span class="muted">{escape(d['ticker'])}</span></h2>
        <div class="muted">Fiscal year ending {escape(d['fiscal_year_end'])} · CIK {d['cik']}</div>
      </div>
      <div class="grade" style="background:{color}">{escape(d['grade'])}<small>{d['score']:.0f}/100</small></div>
    </header>
    <p class="rationale">{_linkify(d['rationale'], d['facts'])}</p>
    <p class="muted small">{source}.</p>
    <table>
      <thead><tr><th>Factor</th><th class="num">Value</th><th class="num">Weight</th><th>Points</th></tr></thead>
      <tbody>{''.join(rows)}</tbody>
    </table>
    <details><summary>Sources ({len(d['facts'])} facts from SEC filings)</summary><ol>{facts}</ol></details>
    {f'<ul class="notes">{notes}</ul>' if notes else ''}
  </section>"""


def to_html(results: list[dict]) -> str:
    summary = ""
    if len(results) > 1:
        rows = "".join(
            f"<tr><td>{escape(r['company'])}</td><td>{escape(r['ticker'])}</td>"
            f"<td class='num'>{r['score']:.0f}</td>"
            f"<td><span class='chip' style='background:{GRADE_COLORS.get(r['grade'], '#555')}'>"
            f"{escape(r['grade'])}</span></td></tr>"
            for r in sorted(results, key=lambda r: -r["score"]))
        summary = f"""<section class="card"><h2>Comparison</h2><table>
        <thead><tr><th>Company</th><th>Ticker</th><th class="num">Score</th><th>Grade</th></tr></thead>
        <tbody>{rows}</tbody></table></section>"""
    cards = "".join(_card(r) for r in results)
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CreditLens report</title>
<style>
  :root {{ --fg:#1d2433; --muted:#667085; --line:#e4e7ec; --bg:#f7f8fa; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
         color:var(--fg); background:var(--bg); }}
  main {{ max-width:900px; margin:0 auto; padding:32px 16px 64px; }}
  h1 {{ margin:0 0 4px; font-size:26px; }}
  h2 {{ margin:0; font-size:20px; }}
  .muted {{ color:var(--muted); font-weight:normal; }}
  .small {{ font-size:13px; }}
  .card {{ background:#fff; border:1px solid var(--line); border-radius:12px; padding:20px; margin-top:20px; }}
  .card header {{ display:flex; justify-content:space-between; align-items:flex-start; gap:12px; }}
  .grade {{ color:#fff; border-radius:10px; padding:8px 14px; font-size:26px; font-weight:700;
            text-align:center; line-height:1.1; min-width:84px; }}
  .grade small {{ display:block; font-size:12px; font-weight:500; opacity:.9; }}
  .rationale {{ font-size:16px; margin:16px 0 4px; }}
  table {{ width:100%; border-collapse:collapse; margin-top:12px; }}
  th, td {{ text-align:left; padding:10px 8px; border-top:1px solid var(--line); vertical-align:top; }}
  th {{ font-size:12px; text-transform:uppercase; letter-spacing:.04em; color:var(--muted); border-top:none; }}
  td .muted {{ font-size:13px; margin-top:2px; }}
  .num {{ text-align:right; white-space:nowrap; }}
  .pts {{ white-space:nowrap; width:130px; }}
  .bar {{ display:inline-block; width:70px; height:6px; background:var(--line); border-radius:3px;
          margin-right:8px; vertical-align:middle; overflow:hidden; }}
  .bar span {{ display:block; height:100%; background:#3b6fd8; }}
  .chip {{ color:#fff; border-radius:6px; padding:2px 8px; font-weight:600; font-size:13px; }}
  details {{ margin-top:14px; font-size:13px; }}
  summary {{ cursor:pointer; color:#3b6fd8; }}
  a {{ color:#3b6fd8; }}
  .cite {{ text-decoration:none; font-size:12px; }}
  .notes {{ font-size:13px; color:var(--muted); }}
  footer {{ margin-top:28px; font-size:12px; color:var(--muted); }}
</style></head>
<body><main>
  <h1>CreditLens</h1>
  <div class="muted">Explainable credit scorecards from public SEC filings · generated {date.today().isoformat()}</div>
  {summary}
  {cards}
  <footer>Illustrative scorecard built from XBRL data in SEC 10-K filings. Not an official
  credit rating or investment advice. XBRL tagging varies by company, so check the linked
  filings before relying on any number.</footer>
</main></body></html>
"""


def write(results: list[dict], out_dir) -> tuple[str, str]:
    from pathlib import Path
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(results, indent=2))
    (out / "report.html").write_text(to_html(results))
    return str(out / "report.html"), str(out / "report.json")
