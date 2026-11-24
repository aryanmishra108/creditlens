"""Pull the numbers a credit analyst cares about out of EDGAR company facts.

Companies tag the same idea with different XBRL concepts, so each metric
has a list of fallbacks. Every value we keep remembers exactly which
filing it came from, which is what makes the final score explainable.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

# Flow items (measured over a fiscal year), with fallbacks in priority order.
DURATION_CONCEPTS: dict[str, list[str]] = {
    "revenue": [
        "Revenues",
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "SalesRevenueNet",
    ],
    "operating_income": ["OperatingIncomeLoss"],
    "net_income": ["NetIncomeLoss", "ProfitLoss"],
    "interest_expense": [
        "InterestExpense",
        "InterestExpenseNonoperating",
        "InterestExpenseDebt",
        "InterestPaidNet",
    ],
    "d_and_a": [
        "DepreciationDepletionAndAmortization",
        "DepreciationAndAmortization",
        "DepreciationAmortizationAndAccretionNet",
        "Depreciation",
    ],
    "operating_cash_flow": ["NetCashProvidedByUsedInOperatingActivities"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment"],
}

# Balance-sheet items (a value on a single date).
INSTANT_CONCEPTS: dict[str, list[str]] = {
    "total_assets": ["Assets"],
    "total_liabilities": ["Liabilities"],
    "equity": [
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    ],
    "cash": [
        "CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
    ],
    "current_assets": ["AssetsCurrent"],
    "current_liabilities": ["LiabilitiesCurrent"],
    # Debt is assembled from parts below.
    "long_term_debt_total": ["LongTermDebt"],
    "long_term_debt_noncurrent": ["LongTermDebtNoncurrent"],
    "long_term_debt_current": ["LongTermDebtCurrent", "DebtCurrent"],
    "short_term_borrowings": ["ShortTermBorrowings"],
    "commercial_paper": ["CommercialPaper"],
}

ANNUAL_FORMS = {"10-K", "10-K/A", "10-KT"}


@dataclass
class Fact:
    """One number from one filing."""
    metric: str
    concept: str
    value: float
    period_end: str
    period_start: str | None
    accession: str
    form: str
    filed: str

    def filing_url(self, cik: int) -> str:
        acc = self.accession.replace("-", "")
        return (f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/"
                f"{self.accession}-index.htm")


@dataclass
class Financials:
    cik: int
    name: str
    ticker: str
    fiscal_year_end: str
    current: dict[str, Fact] = field(default_factory=dict)
    prior: dict[str, Fact] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def val(self, metric: str, prior: bool = False) -> float | None:
        src = self.prior if prior else self.current
        f = src.get(metric)
        return None if f is None else f.value


def _days(start: str, end: str) -> int:
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


def _is_annual(entry: dict) -> bool:
    return entry.get("form") in ANNUAL_FORMS


def _is_full_year(entry: dict) -> bool:
    start = entry.get("start")
    return bool(start) and 340 <= _days(start, entry["end"]) <= 390


def _usd_entries(facts: dict, concept: str) -> list[dict]:
    node = facts.get("facts", {}).get("us-gaap", {}).get(concept)
    if not node:
        return []
    return node.get("units", {}).get("USD", [])


def _pick(facts: dict, metric: str, concepts: list[str], period_end: str,
          duration: bool) -> Fact | None:
    """Value for the period ending on period_end, preferring the latest filing
    (so restated numbers win over originals)."""
    for concept in concepts:
        matches = [
            e for e in _usd_entries(facts, concept)
            if _is_annual(e) and e["end"] == period_end
            and (_is_full_year(e) if duration else "start" not in e)
        ]
        if matches:
            best = max(matches, key=lambda e: e.get("filed", ""))
            return Fact(
                metric=metric, concept=concept, value=float(best["val"]),
                period_end=best["end"], period_start=best.get("start"),
                accession=best["accn"], form=best["form"], filed=best["filed"],
            )
    return None


def _annual_period_ends(facts: dict) -> list[str]:
    """Fiscal-year end dates that annual filings report full-year results for,
    newest first."""
    ends: set[str] = set()
    for concepts in (DURATION_CONCEPTS["revenue"], DURATION_CONCEPTS["net_income"]):
        for concept in concepts:
            for e in _usd_entries(facts, concept):
                if _is_annual(e) and _is_full_year(e):
                    ends.add(e["end"])
    return sorted(ends, reverse=True)


def _collect(facts: dict, period_end: str) -> dict[str, Fact]:
    out: dict[str, Fact] = {}
    for metric, concepts in DURATION_CONCEPTS.items():
        f = _pick(facts, metric, concepts, period_end, duration=True)
        if f:
            out[metric] = f
    for metric, concepts in INSTANT_CONCEPTS.items():
        f = _pick(facts, metric, concepts, period_end, duration=False)
        if f:
            out[metric] = f
    return out


def total_debt(parts: dict[str, Fact]) -> tuple[float | None, list[Fact]]:
    """Assemble total debt from whichever pieces the company tags.

    LongTermDebt usually already includes the current portion; if it's
    missing we add the noncurrent and current pieces ourselves. Short-term
    borrowings and commercial paper are added on top.
    """
    used: list[Fact] = []
    if "long_term_debt_total" in parts:
        used.append(parts["long_term_debt_total"])
    else:
        for key in ("long_term_debt_noncurrent", "long_term_debt_current"):
            if key in parts:
                used.append(parts[key])
    for key in ("short_term_borrowings", "commercial_paper"):
        if key in parts:
            used.append(parts[key])
    if not used:
        return None, []
    return sum(f.value for f in used), used


def extract(facts: dict, ticker: str = "") -> Financials:
    ends = _annual_period_ends(facts)
    if not ends:
        raise ValueError("No annual (10-K) results found. The company may file "
                         "20-F/40-F or use IFRS, which this tool doesn't cover yet.")
    latest = ends[0]
    fin = Financials(
        cik=int(facts.get("cik", 0)),
        name=facts.get("entityName", ticker),
        ticker=ticker.upper(),
        fiscal_year_end=latest,
        current=_collect(facts, latest),
    )
    # The prior fiscal year ends roughly a year earlier.
    for end in ends[1:]:
        if 340 <= _days(end, latest) <= 390:
            fin.prior = _collect(facts, end)
            break

    for key in ("revenue", "operating_income"):
        if key not in fin.current:
            fin.notes.append(f"No {key.replace('_', ' ')} tagged for FY ending {latest}.")
    return fin
