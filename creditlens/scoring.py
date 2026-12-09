"""A transparent credit scorecard.

Each factor turns one ratio into 0-100 points by interpolating between
fixed thresholds, then factors are combined by weight. The thresholds are
loosely modeled on how rating agencies talk about leverage and coverage,
but they are illustrative: this is a learning project, not a rating.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .metrics import Fact, Financials, total_debt


@dataclass
class Factor:
    key: str
    name: str
    weight: float
    value: float | None
    display: str
    score: float | None
    explanation: str
    facts: list[Fact] = field(default_factory=list)


@dataclass
class Assessment:
    financials: Financials
    factors: list[Factor]
    score: float
    grade: str
    notes: list[str]


# (ratio value, points) pairs; points are interpolated in between.
CURVES: dict[str, list[tuple[float, float]]] = {
    "leverage": [(0, 100), (1, 95), (2, 80), (3, 60), (4, 40), (5, 25), (6, 10), (8, 0)],
    "coverage": [(0, 0), (1, 10), (2, 30), (4, 55), (8, 80), (15, 95), (25, 100)],
    "margin": [(-0.2, 0), (0, 20), (0.05, 40), (0.1, 60), (0.2, 85), (0.3, 100)],
    "fcf": [(-0.2, 0), (0, 30), (0.05, 55), (0.1, 75), (0.2, 100)],
    "liquidity": [(0.5, 0), (0.8, 30), (1.0, 50), (1.5, 75), (2.0, 90), (3.0, 100)],
    "growth": [(-0.2, 0), (-0.05, 35), (0, 50), (0.05, 70), (0.15, 100)],
}

WEIGHTS = {
    "leverage": 0.30,
    "coverage": 0.25,
    "margin": 0.15,
    "fcf": 0.15,
    "liquidity": 0.10,
    "growth": 0.05,
}

# Minimum score for each grade, best first.
GRADES = [(90, "AAA"), (82, "AA"), (72, "A"), (60, "BBB"),
          (48, "BB"), (34, "B"), (20, "CCC"), (0, "CC")]


def interpolate(x: float, curve: list[tuple[float, float]]) -> float:
    if x <= curve[0][0]:
        return curve[0][1]
    if x >= curve[-1][0]:
        return curve[-1][1]
    for (x0, y0), (x1, y1) in zip(curve, curve[1:]):
        if x0 <= x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    raise AssertionError("unreachable")


def grade_for(score: float) -> str:
    for cutoff, grade in GRADES:
        if score >= cutoff:
            return grade
    return GRADES[-1][1]


def _money(v: float) -> str:
    sign = "-" if v < 0 else ""
    v = abs(v)
    for unit, div in (("T", 1e12), ("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if v >= div:
            return f"{sign}${v / div:.1f}{unit}"
    return f"{sign}${v:,.0f}"


def _pct(v: float) -> str:
    return f"{v * 100:.1f}%"


def _missing(key: str, name: str, what: str) -> Factor:
    return Factor(key, name, WEIGHTS[key], None, "n/a", None,
                  f"Skipped: {what} isn't tagged in the filing.")


def _leverage(fin: Financials) -> Factor:
    c = fin.current
    debt, debt_facts = total_debt(c)
    op = c.get("operating_income")
    da = c.get("d_and_a")
    if op is None:
        return _missing("leverage", "Leverage (debt / EBITDA)", "operating income")
    if debt is None:
        # No debt label found. That usually means the data is missing (for
        # example, debt reported only by segment), not that the company owes
        # nothing, so skip this factor instead of scoring it as perfect.
        return Factor("leverage", "Leverage (debt / EBITDA)", WEIGHTS["leverage"],
                      None, "not found", None,
                      "Debt isn't in the SEC's summary data for this company, so "
                      "leverage is left out of the score. Some companies, like Ford, "
                      "only report debt split by business segment. Check the 10-K.",
                      [op])
    ebitda = op.value + (da.value if da else 0.0)
    facts = debt_facts + [op] + ([da] if da else [])
    note = "" if da else " D&A wasn't tagged, so EBITDA is just operating income (a conservative proxy)."
    if debt == 0:
        return Factor("leverage", "Leverage (debt / EBITDA)", WEIGHTS["leverage"], 0.0,
                      "no debt", 100.0,
                      "No debt is tagged on the balance sheet, so leverage is no constraint." + note,
                      facts)
    if ebitda <= 0:
        return Factor("leverage", "Leverage (debt / EBITDA)", WEIGHTS["leverage"], None,
                      "EBITDA ≤ 0", 0.0,
                      f"The company carries {_money(debt)} of debt but EBITDA was "
                      f"{_money(ebitda)}, so earnings can't service it." + note, facts)
    ratio = debt / ebitda

    # Net debt: cash on hand could repay part of the debt today.
    net_note = ""
    cash = c.get("cash")
    if cash is not None:
        facts.append(cash)
        net_debt = debt - cash.value
        if net_debt <= 0:
            net_note = (f" Cash of {_money(cash.value)} covers all of the debt, "
                        f"so net debt is zero.")
        else:
            net_ratio = net_debt / ebitda
            net_note = (f" After subtracting {_money(cash.value)} of cash, "
                        f"net leverage is {net_ratio:.1f}x.")

    return Factor("leverage", "Leverage (debt / EBITDA)", WEIGHTS["leverage"], ratio,
                  f"{ratio:.1f}x", interpolate(ratio, CURVES["leverage"]),
                  f"Debt of {_money(debt)} is {ratio:.1f}x EBITDA of {_money(ebitda)}. "
                  f"Under 2x is typically investment-grade territory; above 5x is highly levered."
                  + net_note + note, facts)


def _coverage(fin: Financials) -> Factor:
    op = fin.current.get("operating_income")
    ie = fin.current.get("interest_expense")
    name = "Interest coverage (EBIT / interest)"
    if op is None:
        return _missing("coverage", name, "operating income")
    if ie is None or ie.value <= 0:
        return Factor("coverage", name, WEIGHTS["coverage"], None, "no interest", None,
                      "No interest expense is tagged, so this factor is left out of the score.",
                      [op])
    ratio = op.value / ie.value
    return Factor("coverage", name, WEIGHTS["coverage"], ratio, f"{ratio:.1f}x",
                  interpolate(ratio, CURVES["coverage"]),
                  f"Operating income of {_money(op.value)} covers interest of "
                  f"{_money(ie.value)} {ratio:.1f} times. Below 2x leaves little room "
                  f"if earnings dip.", [op, ie])


def _margin(fin: Financials) -> Factor:
    op = fin.current.get("operating_income")
    rev = fin.current.get("revenue")
    name = "Operating margin"
    if op is None or rev is None or rev.value <= 0:
        return _missing("margin", name, "operating income or revenue")
    m = op.value / rev.value
    return Factor("margin", name, WEIGHTS["margin"], m, _pct(m),
                  interpolate(m, CURVES["margin"]),
                  f"The company kept {_pct(m)} of {_money(rev.value)} revenue as "
                  f"operating profit. Thicker margins absorb shocks.", [op, rev])


def _fcf(fin: Financials) -> Factor:
    cfo = fin.current.get("operating_cash_flow")
    capex = fin.current.get("capex")
    rev = fin.current.get("revenue")
    name = "Free cash flow margin"
    if cfo is None or rev is None or rev.value <= 0:
        return _missing("fcf", name, "operating cash flow or revenue")
    fcf = cfo.value - (capex.value if capex else 0.0)
    m = fcf / rev.value
    facts = [cfo, rev] + ([capex] if capex else [])
    note = "" if capex else " Capex wasn't tagged, so FCF may be overstated."
    return Factor("fcf", name, WEIGHTS["fcf"], m, _pct(m),
                  interpolate(m, CURVES["fcf"]),
                  f"Operating cash flow minus capex left {_money(fcf)} of free cash flow, "
                  f"{_pct(m)} of revenue. That's the cash available to pay down debt." + note,
                  facts)


def _liquidity(fin: Financials) -> Factor:
    ca = fin.current.get("current_assets")
    cl = fin.current.get("current_liabilities")
    name = "Liquidity (current ratio)"
    if ca is None or cl is None or cl.value <= 0:
        return _missing("liquidity", name, "current assets or current liabilities")
    r = ca.value / cl.value
    return Factor("liquidity", name, WEIGHTS["liquidity"], r, f"{r:.2f}x",
                  interpolate(r, CURVES["liquidity"]),
                  f"Current assets of {_money(ca.value)} vs. current liabilities of "
                  f"{_money(cl.value)}. Below 1x means bills due within a year exceed "
                  f"short-term assets.", [ca, cl])


def _growth(fin: Financials) -> Factor:
    now = fin.current.get("revenue")
    before = fin.prior.get("revenue")
    name = "Revenue growth (YoY)"
    if now is None or before is None or before.value <= 0:
        return _missing("growth", name, "two consecutive years of revenue")
    g = now.value / before.value - 1
    return Factor("growth", name, WEIGHTS["growth"], g, _pct(g),
                  interpolate(g, CURVES["growth"]),
                  f"Revenue moved from {_money(before.value)} to {_money(now.value)}.",
                  [now, before])


def assess(fin: Financials) -> Assessment:
    factors = [_leverage(fin), _coverage(fin), _margin(fin),
               _fcf(fin), _liquidity(fin), _growth(fin)]
    scored = [f for f in factors if f.score is not None]
    notes = list(fin.notes)
    if not scored:
        raise ValueError(f"Not enough tagged data to score {fin.name}.")
    total_w = sum(f.weight for f in scored)
    if total_w < 0.999:
        skipped = [f.name for f in factors if f.score is None]
        notes.append("Weights were rescaled because these factors were skipped: "
                     + ", ".join(skipped) + ".")
    score = sum(f.score * f.weight for f in scored) / total_w
    return Assessment(fin, factors, round(score, 1), grade_for(score), notes)
