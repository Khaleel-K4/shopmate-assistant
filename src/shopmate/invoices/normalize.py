"""Turn text copied from an invoice into exact values: amounts and currency.

The LLM copies numbers exactly as printed ("1,065.750", "JOD 2,851.094",
"6078.420 JD") and this code converts them. Models are good at copying text and bad
at arithmetic and number formats; plain code does the conversion the same way every
time, and it is unit tested.

Rule: a value that is *missing* becomes None (the review step flags it), but a value
that is *there and unreadable* raises ValueError. Silently turning "12,5O0" into None
would hide a misread.
"""

import re
from decimal import Decimal
from typing import Literal

# Ways an invoice can write the Jordanian dinar. Compared in upper case.
JOD_SPELLINGS = {"JOD", "JD", "JORDANIAN DINAR", "JORDANIAN DINARS", "د.أ", "دينار"}

# Currency markers that may appear next to an amount; removed before parsing.
CURRENCY_IN_AMOUNT = re.compile(r"JOD|JD|د\.أ", flags=re.IGNORECASE)

# What's left must be plain digits with an optional decimal part: "1065.750".
PLAIN_NUMBER = re.compile(r"\d+(\.\d+)?")


def is_blank(text: str | None) -> bool:
    return text is None or not text.strip()


def parse_amount(text: str | None) -> Decimal | None:
    """ "JOD 1,065.750" -> Decimal("1065.750"). Missing -> None. Unreadable -> ValueError.

    Not rounded: the Invoice model rejects more than 3 decimals, so a misread like
    "1065.7501" is caught instead of hidden.
    """
    if text is None or is_blank(text):
        return None
    cleaned = CURRENCY_IN_AMOUNT.sub("", text)
    cleaned = cleaned.replace(",", "").replace(" ", "").strip()
    if not PLAIN_NUMBER.fullmatch(cleaned):
        raise ValueError(f"Can't read the amount {text!r}")
    return Decimal(cleaned)


def normalize_currency(text: str | None) -> Literal["JOD"]:
    """Map any spelling of the Jordanian dinar to "JOD"; reject other currencies.

    No currency printed -> "JOD": our suppliers are Jordanian, and an invoice without a
    currency is in local money. A foreign currency raises ValueError, because we can't
    book it (and it might be a misread).
    """
    if text is None or is_blank(text):
        return "JOD"
    if text.strip().upper() in JOD_SPELLINGS:
        return "JOD"
    raise ValueError(f"Unsupported currency {text!r}: only Jordanian dinars (JOD) are accepted")
