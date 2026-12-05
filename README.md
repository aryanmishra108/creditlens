# CreditLens

Explainable credit scorecards built only from public SEC filings.

Give it a few US tickers. It pulls each company's 10-K data from SEC EDGAR, computes the ratios a credit analyst looks at, scores them on a transparent scorecard, and writes a short rationale. Every number in the report links back to the exact filing it came from.

```
$ python -m creditlens --facts-file examples/example_facts.json
Example Industries Inc. A     79.5/100  Example Industries Inc.

Wrote reports/report.html and reports/report.json
```

*(That's the bundled synthetic company. Run it on real tickers like `AAPL F DAL` for real numbers.)*

## Why

Traditional credit ratings are periodic and hard to audit. This project asks how far you can get with free, public data and a scorecard where every step is visible: which filing, which XBRL tag, which ratio, how many points.

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# The SEC requires a User-Agent with your name and email.
export SEC_USER_AGENT="Your Name you@example.com"

python -m creditlens AAPL MSFT F
open reports/report.html        # macOS; on Windows use: start reports\report.html
```

Try it offline with the bundled synthetic company:

```bash
python -m creditlens --facts-file examples/example_facts.json
```

Let Claude write the rationale (optional). It must cite a fact id like `[F3]` after every number, and the tool rejects any answer that cites a fact that doesn't exist:

```bash
export ANTHROPIC_API_KEY=...
python -m creditlens AAPL --llm
```

Run the web app locally (opens in your browser):

```bash
streamlit run app.py
```

Anyone can use the live version without installing anything. Type a ticker, or share a link like `?ticker=F` that opens straight to a company's scorecard. The public site uses the template rationale only, so it never needs an API key.

Run the tests:

```bash
pytest
```

## How it works

1. **Fetch** (`edgar.py`): looks up the ticker's CIK, then downloads the [companyfacts](https://www.sec.gov/edgar/sec-api-documentation) JSON. Responses are cached for 24 hours, and requests stay under the SEC's 10-per-second limit.
2. **Extract** (`metrics.py`): finds the latest fiscal year reported in a 10-K and pulls each metric. Companies tag the same idea differently, so each metric has fallback concepts (for example `Revenues`, then `RevenueFromContractWithCustomerExcludingAssessedTax`). Quarterly numbers are ignored, and restated values from a later 10-K/A win over originals. Total debt is assembled from whichever debt pieces the company tags, without double counting.
3. **Score** (`scoring.py`): six factors, each turned into 0 to 100 points by interpolating between thresholds:

   | Factor | Ratio | Weight |
   | --- | --- | --- |
   | Leverage | Total debt / EBITDA | 30% |
   | Interest coverage | Operating income / interest expense | 25% |
   | Profitability | Operating margin | 15% |
   | Cash generation | (Operating cash flow − capex) / revenue | 15% |
   | Liquidity | Current assets / current liabilities | 10% |
   | Growth | Revenue, year over year | 5% |

   If a factor can't be computed (say, a company reports no interest expense), it's skipped and the other weights are rescaled. The report says so.
4. **Explain** (`explain.py`): a template rationale by default, or Claude with `--llm`.
5. **Report** (`report.py`): a self-contained HTML page plus the same data as JSON.

## Limitations

- **Not a credit rating.** The thresholds are loosely inspired by how agencies discuss leverage and coverage. They aren't calibrated against real ratings yet.
- **XBRL is messy.** Some companies use custom tags, so a metric can be missing or slightly off. Check the linked filing.
- **Banks and insurers don't fit.** Their balance sheets work differently, so leverage and liquidity ratios mean something else.
- **US filers only.** Foreign companies filing 20-F with IFRS aren't covered.
- **One year of data.** It doesn't look at quarterly trends, market data like bond spreads, or anything outside the filings.

## Ideas for what's next

- Calibrate the thresholds against real agency ratings for 50 to 100 companies and measure how often the grades agree.
- Add trends: score the last three years and flag deteriorating companies.
- Use quarterly 10-Q data for a trailing-twelve-month view.
- Industry-specific scorecards (utilities and airlines carry very different "normal" leverage).
- A small web front end.
