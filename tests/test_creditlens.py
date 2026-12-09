import json

import pytest

from creditlens.cli import main
from creditlens.explain import fact_table, rationale
from creditlens.metrics import extract, total_debt
from creditlens.report import to_dict, to_html
from creditlens.scoring import assess, grade_for, interpolate

from conftest import _dur, _inst, make_facts


def test_picks_latest_fiscal_year_and_ignores_quarters(facts):
    fin = extract(facts, "exm")
    assert fin.fiscal_year_end == "2025-12-31"
    assert fin.val("revenue") == 1_000e6
    assert fin.val("revenue", prior=True) == 900e6
    assert fin.ticker == "EXM"


def test_restated_value_wins(facts):
    fin = extract(facts)
    assert fin.val("operating_income") == 160e6
    assert fin.current["operating_income"].form == "10-K/A"


def test_debt_is_assembled_from_parts(facts):
    debt, used = total_debt(extract(facts).current)
    assert debt == 400e6
    assert {f.concept for f in used} == {"LongTermDebtNoncurrent", "LongTermDebtCurrent"}


def test_total_long_term_debt_is_not_double_counted():
    f = make_facts(LongTermDebt=[_inst(400e6, "2025-12-31", "0000000001-26-000010",
                                       "2026-02-19")])
    debt, used = total_debt(extract(f).current)
    assert debt == 400e6
    assert [u.concept for u in used] == ["LongTermDebt"]


def test_fallback_revenue_concept():
    rev = [_dur(500e6, "2025-01-01", "2025-12-31", "0000000001-26-000010", "2026-02-19")]
    f = make_facts(Revenues=None,
                   RevenueFromContractWithCustomerExcludingAssessedTax=rev)
    fin = extract(f)
    assert fin.current["revenue"].concept == \
        "RevenueFromContractWithCustomerExcludingAssessedTax"


def test_scores_and_explanations(facts):
    a = assess(extract(facts))
    by_key = {f.key: f for f in a.factors}
    # Debt 400M / EBITDA (160M + 40M) = 2.0x
    assert by_key["leverage"].value == pytest.approx(2.0)
    assert by_key["leverage"].score == pytest.approx(80)
    # 160M / 20M = 8x coverage
    assert by_key["coverage"].value == pytest.approx(8.0)
    assert by_key["fcf"].value == pytest.approx(0.12)
    assert 0 <= a.score <= 100
    assert a.grade == grade_for(a.score)
    assert all(f.explanation for f in a.factors)


def test_missing_interest_is_skipped_and_weights_rescale():
    a = assess(extract(make_facts(InterestExpense=None)))
    cov = next(f for f in a.factors if f.key == "coverage")
    assert cov.score is None
    assert any("rescaled" in n for n in a.notes)


def test_negative_ebitda_with_debt_scores_zero():
    neg = [_dur(-300e6, "2025-01-01", "2025-12-31", "0000000001-26-000010", "2026-02-19")]
    a = assess(extract(make_facts(OperatingIncomeLoss=neg)))
    lev = next(f for f in a.factors if f.key == "leverage")
    assert lev.score == 0
    assert a.grade in {"B", "CCC", "CC"}


def test_no_annual_data_raises():
    with pytest.raises(ValueError):
        extract({"cik": 1, "entityName": "X", "facts": {"us-gaap": {}}})


def test_interpolate_edges():
    curve = [(0, 0), (10, 100)]
    assert interpolate(-5, curve) == 0
    assert interpolate(5, curve) == 50
    assert interpolate(50, curve) == 100


def test_every_cited_fact_links_to_a_filing(facts):
    a = assess(extract(facts))
    table = fact_table(a)
    assert table and all(t["url"].startswith("https://www.sec.gov/Archives/") for t in table)
    assert len({t["id"] for t in table}) == len(table)


def test_html_report_renders_and_escapes(facts):
    a = assess(extract(facts))
    a.financials.name = "<script>x</script> Corp"
    text, src = rationale(a)
    html = to_html([to_dict(a, text + " [F1]", src)])
    assert "<script>x</script>" not in html
    assert 'class="cite"' in html


def test_llm_falls_back_without_key(facts, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    a = assess(extract(facts))
    text, src = rationale(a, use_llm=True)
    assert src == "template" and text
    assert any("LLM rationale unavailable" in n for n in a.notes)


def test_cli_with_facts_file(tmp_path, facts):
    path = tmp_path / "facts.json"
    path.write_text(json.dumps(facts))
    out = tmp_path / "out"
    assert main(["--facts-file", str(path), "--out", str(out)]) == 0
    data = json.loads((out / "report.json").read_text())
    assert data[0]["company"] == "Example Industries Inc."
    assert (out / "report.html").exists()


class _Resp:
    def __init__(self, data, status=200):
        self._data, self.status_code = data, status

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


def test_edgar_client_looks_up_and_caches(tmp_path, facts, monkeypatch):
    from creditlens.edgar import EdgarClient
    calls = []
    tickers = {"0": {"cik_str": 1, "ticker": "EXM", "title": "Example Industries Inc."}}

    def fake_get(url, timeout):
        calls.append(url)
        return _Resp(tickers if url.endswith("company_tickers.json") else facts)

    c = EdgarClient("Test User test@example.com", cache_dir=tmp_path)
    monkeypatch.setattr(c.session, "get", fake_get)
    assert c.company_facts("exm")["entityName"] == "Example Industries Inc."
    assert calls[-1].endswith("CIK0000000001.json")
    c2 = EdgarClient("Test User test@example.com", cache_dir=tmp_path)
    monkeypatch.setattr(c2.session, "get", fake_get)
    c2.company_facts("EXM")
    assert len(calls) == 2  # second client read from the cache


def test_user_agent_required():
    from creditlens.edgar import EdgarClient
    with pytest.raises(ValueError):
        EdgarClient("")

def test_leverage_mentions_net_debt(facts):
    a = assess(extract(facts))
    lev = next(f for f in a.factors if f.key == "leverage")
    # Debt 400M minus cash 120M = 280M net, over EBITDA 200M = 1.4x
    assert "net leverage is 1.4x" in lev.explanation
    assert any(f.metric == "cash" for f in lev.facts)


def test_cash_above_debt_means_zero_net_debt():
    big_cash = [_inst(900e6, "2025-12-31", "0000000001-26-000010", "2026-02-19")]
    a = assess(extract(make_facts(CashAndCashEquivalentsAtCarryingValue=big_cash)))
    lev = next(f for f in a.factors if f.key == "leverage")
    assert "net debt is zero" in lev.explanation

def test_missing_debt_is_skipped_not_perfect():
    f = make_facts(LongTermDebtNoncurrent=None, LongTermDebtCurrent=None)
    a = assess(extract(f))
    lev = next(x for x in a.factors if x.key == "leverage")
    assert lev.score is None
    assert lev.display == "not found"
    assert any("rescaled" in n for n in a.notes)
