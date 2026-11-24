"""Tiny client for the SEC's free EDGAR XBRL API.

The SEC asks every client to send a User-Agent with a name and contact
email, and to stay under 10 requests per second. Responses are cached on
disk so re-running a report doesn't hit the SEC again.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import requests

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"


class EdgarError(RuntimeError):
    pass


class EdgarClient:
    def __init__(self, user_agent: str, cache_dir: str | Path = ".cache",
                 max_age_hours: float = 24.0):
        if not user_agent or "@" not in user_agent:
            raise ValueError(
                "The SEC requires a User-Agent with your name and email, "
                "e.g. --user-agent 'Jane Doe jane@example.com'"
            )
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": user_agent,
            "Accept-Encoding": "gzip, deflate",
        })
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.max_age = max_age_hours * 3600
        self._last_request = 0.0
        self._tickers: dict[str, dict] | None = None

    def _get_json(self, url: str, cache_name: str) -> dict:
        path = self.cache_dir / cache_name
        if path.exists() and time.time() - path.stat().st_mtime < self.max_age:
            return json.loads(path.read_text())

        # Stay well under the SEC's 10 requests/second limit.
        wait = 0.15 - (time.time() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        self._last_request = time.time()

        resp = self.session.get(url, timeout=30)
        if resp.status_code == 404:
            raise EdgarError(f"Not found on EDGAR: {url}")
        if resp.status_code == 403:
            raise EdgarError(
                "SEC refused the request (403). Check that your User-Agent "
                "has a real name and email."
            )
        resp.raise_for_status()
        data = resp.json()
        path.write_text(json.dumps(data))
        return data

    def lookup(self, ticker: str) -> dict:
        """Return {'cik': int, 'ticker': str, 'title': str} for a ticker."""
        if self._tickers is None:
            raw = self._get_json(TICKERS_URL, "company_tickers.json")
            self._tickers = {
                row["ticker"].upper(): {
                    "cik": int(row["cik_str"]),
                    "ticker": row["ticker"].upper(),
                    "title": row["title"],
                }
                for row in raw.values()
            }
        found = self._tickers.get(ticker.upper())
        if not found:
            raise EdgarError(f"Ticker {ticker!r} isn't in the SEC's ticker list.")
        return found

    def company_facts(self, ticker: str) -> dict:
        info = self.lookup(ticker)
        return self._get_json(FACTS_URL.format(cik=info["cik"]),
                              f"facts_{info['cik']:010d}.json")
