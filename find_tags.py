"""Show which XBRL labels a company uses for a topic, with their latest 10-K value.

Usage: python find_tags.py .cache\\facts_0000037996.json debt
"""
import json
import sys

path, word = sys.argv[1], sys.argv[2].lower()
data = json.load(open(path))
rows = []
for concept, node in data["facts"].get("us-gaap", {}).items():
    if word not in concept.lower():
        continue
    entries = [e for e in node.get("units", {}).get("USD", [])
               if e.get("form") in ("10-K", "10-K/A")]
    if not entries:
        continue
    latest = max(entries, key=lambda e: (e["end"], e["filed"]))
    kind = "balance sheet" if "start" not in latest else "full year"
    rows.append((concept, latest["end"], latest["val"] / 1e9, kind))

for concept, end, billions, kind in sorted(rows, key=lambda r: r[1], reverse=True):
    print(f"{concept:<70} {end}  ${billions:>8.2f}B  ({kind})")
