"""Turn a scorecard into a short written rationale.

By default the rationale is built from a template, so it works offline
and never says anything the numbers don't. With --llm and an
ANTHROPIC_API_KEY set, Claude writes it instead, from the same facts,
citing each number by its fact id.
"""

from __future__ import annotations

import json
import os
import re

import requests

from .scoring import Assessment

API_URL = "https://api.anthropic.com/v1/messages"
DEFAULT_MODEL = "claude-sonnet-5-5"


def fact_table(a: Assessment) -> list[dict]:
    """Every fact the score used, numbered F1, F2, ... for citation."""
    seen: dict[tuple, dict] = {}
    for factor in a.factors:
        for f in factor.facts:
            key = (f.concept, f.period_end, f.accession)
            if key not in seen:
                seen[key] = {
                    "id": f"F{len(seen) + 1}",
                    "metric": f.metric,
                    "concept": f.concept,
                    "value": f.value,
                    "period_end": f.period_end,
                    "form": f.form,
                    "filed": f.filed,
                    "accession": f.accession,
                    "url": f.filing_url(a.financials.cik),
                }
    return list(seen.values())


def template_rationale(a: Assessment) -> str:
    scored = [f for f in a.factors if f.score is not None]
    # Talk about the factors that actually move the grade, not the 5% ones.
    major = [f for f in scored if f.weight >= 0.10] or scored
    best = max(major, key=lambda f: f.score)
    worst = min(major, key=lambda f: f.score)
    fin = a.financials
    lines = [
        f"{fin.name} scores {a.score:.0f}/100, which maps to an illustrative "
        f"{a.grade} on this scorecard, based on the 10-K for the fiscal year "
        f"ending {fin.fiscal_year_end}.",
        f"Strongest major factor: {best.name} at {best.display}. {best.explanation}",
    ]
    if worst is not best:
        lines.append(f"Weakest major factor: {worst.name} at {worst.display}. "
                     f"{worst.explanation}")
    return " ".join(lines)


def llm_rationale(a: Assessment, model: str | None = None) -> str:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise RuntimeError("Set ANTHROPIC_API_KEY to use --llm.")
    facts = fact_table(a)
    payload = {
        "company": a.financials.name,
        "fiscal_year_end": a.financials.fiscal_year_end,
        "score": a.score,
        "grade": a.grade,
        "factors": [
            {"name": f.name, "value": f.display, "points": f.score,
             "weight": f.weight, "explanation": f.explanation}
            for f in a.factors
        ],
        "facts": facts,
    }
    prompt = (
        "You are a credit analyst writing a 120-180 word rationale for an "
        "illustrative scorecard grade. Use ONLY the data below. After every "
        "number you mention, cite the fact id in brackets, like [F2]. Explain "
        "what drives the grade, the main risk, and what would change it. Do not "
        "call it an official credit rating.\n\n" + json.dumps(payload, indent=2)
    )
    resp = requests.post(
        API_URL,
        headers={"x-api-key": key, "anthropic-version": "2023-06-01",
                 "content-type": "application/json"},
        json={"model": model or os.environ.get("CREDITLENS_MODEL", DEFAULT_MODEL),
              "max_tokens": 600,
              "messages": [{"role": "user", "content": prompt}]},
        timeout=60,
    )
    resp.raise_for_status()
    text = "".join(b.get("text", "") for b in resp.json()["content"])

    # Guard against made-up citations.
    valid = {f["id"] for f in facts}
    cited = set(re.findall(r"\[(F\d+)\]", text))
    if not cited or not cited <= valid:
        raise RuntimeError("Model output cited facts that don't exist.")
    return text.strip()


def rationale(a: Assessment, use_llm: bool = False) -> tuple[str, str]:
    """Return (text, source) where source is 'llm' or 'template'."""
    if use_llm:
        try:
            return llm_rationale(a), "llm"
        except Exception as exc:  # fall back rather than fail the whole report
            a.notes.append(f"LLM rationale unavailable ({exc}); used the template.")
    return template_rationale(a), "template"
