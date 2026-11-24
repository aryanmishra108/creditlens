"""Command line entry point: python -m creditlens AAPL F DAL"""

from __future__ import annotations

import argparse
import json
import os
import sys

from .edgar import EdgarClient, EdgarError
from .explain import rationale
from .metrics import extract
from .report import to_dict, write
from .scoring import assess


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="creditlens",
        description="Explainable credit scorecards from SEC EDGAR filings.")
    p.add_argument("tickers", nargs="*", help="US tickers, e.g. AAPL F DAL")
    p.add_argument("--user-agent", default=os.environ.get("SEC_USER_AGENT"),
                   help="Your name and email, required by the SEC "
                        "(or set SEC_USER_AGENT)")
    p.add_argument("--facts-file", action="append", default=[],
                   help="Score a saved companyfacts JSON instead of downloading "
                        "(can repeat)")
    p.add_argument("--llm", action="store_true",
                   help="Have Claude write the rationale (needs ANTHROPIC_API_KEY)")
    p.add_argument("--out", default="reports", help="Output folder")
    args = p.parse_args(argv)

    if not args.tickers and not args.facts_file:
        p.error("give at least one ticker or --facts-file")

    sources: list[tuple[str, dict]] = []
    for path in args.facts_file:
        with open(path) as fh:
            sources.append(("", json.load(fh)))
    if args.tickers:
        try:
            client = EdgarClient(args.user_agent or "")
        except ValueError as exc:
            p.error(str(exc))
        for t in args.tickers:
            try:
                sources.append((t, client.company_facts(t)))
            except EdgarError as exc:
                print(f"! {t}: {exc}", file=sys.stderr)

    results = []
    for ticker, facts in sources:
        label = ticker or facts.get("entityName", "?")
        try:
            a = assess(extract(facts, ticker))
        except ValueError as exc:
            print(f"! {label}: {exc}", file=sys.stderr)
            continue
        text, src = rationale(a, use_llm=args.llm)
        results.append(to_dict(a, text, src))
        print(f"{label:<8} {a.grade:<4} {a.score:5.1f}/100  {a.financials.name}")

    if not results:
        print("Nothing to report.", file=sys.stderr)
        return 1
    html_path, json_path = write(results, args.out)
    print(f"\nWrote {html_path} and {json_path}")
    return 0
