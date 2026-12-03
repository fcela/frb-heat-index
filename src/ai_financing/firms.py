"""Universe definitions for the AI financing stack.

Two universes are carried through the whole section and never mixed
silently:

- ``fed7``: the seven firms in Box 2.2 of the Federal Reserve's
  November 2026 Financial Stability Report (Alphabet, Amazon, Broadcom,
  Meta, Microsoft, Nvidia, Oracle). These have long XBRL histories, so
  the time-series panel uses this universe.
- ``ecb8``: the eight firms in the ECB's November 2026 Financial
  Stability Review box on AI debt financing — the fed7 plus Anthropic,
  whose public filing history starts with its October 2026 S-1. The
  headline stack snapshot uses this universe; Anthropic enters only
  where its prospectus actually discloses a number.

CIKs are the SEC EDGAR company identifiers. ``capex_tag`` is the
us-gaap concept each firm actually tags for cash capital expenditure;
Amazon and Nvidia tag productive-asset purchases (which include
capitalised software and other productive assets) rather than the
narrower property-plant-and-equipment concept, and the site labels
that difference wherever the series is shown.
"""

FIRMS = [
    {"key": "alphabet", "name": "Alphabet", "ticker": "GOOGL",
     "cik": "0001652044", "universes": ["fed7", "ecb8"],
     "capex_tag": "PaymentsToAcquirePropertyPlantAndEquipment",
     "fiscal_year_end": "Dec 31"},
    {"key": "amazon", "name": "Amazon", "ticker": "AMZN",
     "cik": "0001018724", "universes": ["fed7", "ecb8"],
     "capex_tag": "PaymentsToAcquireProductiveAssets",
     "fiscal_year_end": "Dec 31"},
    {"key": "meta", "name": "Meta", "ticker": "META",
     "cik": "0001326801", "universes": ["fed7", "ecb8"],
     "capex_tag": "PaymentsToAcquirePropertyPlantAndEquipment",
     "fiscal_year_end": "Dec 31"},
    {"key": "microsoft", "name": "Microsoft", "ticker": "MSFT",
     "cik": "0000789019", "universes": ["fed7", "ecb8"],
     "capex_tag": "PaymentsToAcquirePropertyPlantAndEquipment",
     "fiscal_year_end": "Jun 30"},
    {"key": "nvidia", "name": "Nvidia", "ticker": "NVDA",
     "cik": "0001045810", "universes": ["fed7", "ecb8"],
     "capex_tag": "PaymentsToAcquireProductiveAssets",
     "fiscal_year_end": "late Jan"},
    {"key": "oracle", "name": "Oracle", "ticker": "ORCL",
     "cik": "0001341439", "universes": ["fed7", "ecb8"],
     "capex_tag": "PaymentsToAcquirePropertyPlantAndEquipment",
     "fiscal_year_end": "May 31"},
    {"key": "broadcom", "name": "Broadcom", "ticker": "AVGO",
     "cik": "0001730168", "universes": ["fed7", "ecb8"],
     "capex_tag": "PaymentsToAcquirePropertyPlantAndEquipment",
     "fiscal_year_end": "late Oct / early Nov"},
    {"key": "anthropic", "name": "Anthropic", "ticker": "ANT",
     "cik": "0002130357", "universes": ["ecb8"],
     "capex_tag": None,
     "fiscal_year_end": "Dec 31"},
]

FIRM_BY_KEY = {f["key"]: f for f in FIRMS}
FED7 = [f["key"] for f in FIRMS if "fed7" in f["universes"]]
ECB8 = [f["key"] for f in FIRMS if "ecb8" in f["universes"]]
