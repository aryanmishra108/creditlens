"""Build small fake EDGAR companyfacts payloads shaped like the real API."""

import pytest


def _dur(val, start, end, accn, filed, form="10-K", fp="FY"):
    return {"start": start, "end": end, "val": val, "accn": accn,
            "fy": int(end[:4]), "fp": fp, "form": form, "filed": filed}


def _inst(val, end, accn, filed, form="10-K"):
    return {"end": end, "val": val, "accn": accn, "fy": int(end[:4]),
            "fp": "FY", "form": form, "filed": filed}


def make_facts(**overrides):
    a24, a25 = "0000000001-25-000010", "0000000001-26-000010"
    f24, f25 = "2025-02-20", "2026-02-19"
    y24 = ("2024-01-01", "2024-12-31")
    y25 = ("2025-01-01", "2025-12-31")

    gaap = {
        "Revenues": [
            _dur(900e6, *y24, a24, f24),
            _dur(1_000e6, *y25, a25, f25),
            # A quarterly figure that must be ignored.
            _dur(260e6, "2025-07-01", "2025-09-30", "0000000001-25-000050",
                 "2025-11-01", form="10-Q", fp="Q3"),
        ],
        "OperatingIncomeLoss": [
            _dur(140e6, *y24, a24, f24),
            _dur(150e6, *y25, a25, f25),
            # Restated in a later 10-K/A: this one should win.
            _dur(160e6, *y25, "0000000001-26-000020", "2026-04-01", form="10-K/A"),
        ],
        "NetIncomeLoss": [_dur(80e6, *y24, a24, f24), _dur(90e6, *y25, a25, f25)],
        "InterestExpense": [_dur(20e6, *y25, a25, f25)],
        "DepreciationDepletionAndAmortization": [_dur(40e6, *y25, a25, f25)],
        "NetCashProvidedByUsedInOperatingActivities": [_dur(180e6, *y25, a25, f25)],
        "PaymentsToAcquirePropertyPlantAndEquipment": [_dur(60e6, *y25, a25, f25)],
        "Assets": [_inst(1_500e6, "2025-12-31", a25, f25)],
        "Liabilities": [_inst(900e6, "2025-12-31", a25, f25)],
        "AssetsCurrent": [_inst(400e6, "2025-12-31", a25, f25)],
        "LiabilitiesCurrent": [_inst(250e6, "2025-12-31", a25, f25)],
        "CashAndCashEquivalentsAtCarryingValue": [_inst(120e6, "2025-12-31", a25, f25)],
        "LongTermDebtNoncurrent": [_inst(350e6, "2025-12-31", a25, f25)],
        "LongTermDebtCurrent": [_inst(50e6, "2025-12-31", a25, f25)],
    }
    for concept, entries in overrides.items():
        if entries is None:
            gaap.pop(concept, None)
        else:
            gaap[concept] = entries

    return {
        "cik": 1,
        "entityName": "Example Industries Inc.",
        "facts": {"us-gaap": {c: {"units": {"USD": e}} for c, e in gaap.items()}},
    }


@pytest.fixture
def facts():
    return make_facts()
