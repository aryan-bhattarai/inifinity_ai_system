"""Finds Nepali (BS) dates in a question so the executor converts them before fetching data.

Agent policy layer, pure text functions (no I/O). The model was seen treating "2082 Ashadh 31"
as a date with no data instead of converting it. ``find_bs_dates`` recognises a BS date written
with a month name in any order ("2082 Ashadh 31", "Ashadh 31, 2082", "31 Asar 2082") or as
numbers ("2082-03-31", "2082/3/31"), and returns it as ``YYYY-MM-DD`` (the ``date_bs`` format of
``get_date_info``). ``format_date_hint`` turns the dates found into a system-prompt line that
names them and tells the model to convert them with ``get_date_info`` first.

Numeric dates are read as BS only from year ``BS_NUMERIC_MIN_YEAR`` on, so an AD date such as
2025-07-15 is never mistaken for one.

Used by:
    - ``app.agent.executor_call``: appended to every executor's system prompt.
    - ``tests/test_date_hint.py``.
"""

import re

BS_MONTHS = {
    1: ("baisakh", "baishakh", "vaisakh", "vaishakh", "besakh"),
    2: ("jestha", "jeth", "jyeshtha"),
    3: ("ashadh", "asadh", "ashar", "asar", "ashad"),
    4: ("shrawan", "shravan", "srawan", "sawan", "saun"),
    5: ("bhadra", "bhadau"),
    6: ("ashwin", "asoj", "aswin", "ashoj"),
    7: ("kartik", "kartika"),
    8: ("mangsir", "mansir", "marga", "margashirsha"),
    9: ("poush", "paush", "push", "pus"),
    10: ("magh",),
    11: ("falgun", "phalgun", "fagun"),
    12: ("chaitra", "chait", "chaite"),
}
BS_NUMERIC_MIN_YEAR = 2070  # BS 2070 = AD 2013; AD years this high are far in the future
BS_MAX_DAY = 32  # BS months have up to 32 days

_MONTH_NUMBER = {name: number for number, names in BS_MONTHS.items() for name in names}
_MONTH = "|".join(sorted(_MONTH_NUMBER, key=len, reverse=True))
_YEAR = r"(?P<year>20\d{2})"
_DAY = r"(?P<day>\d{1,2})(?:st|nd|rd|th)?"
_MONTH_NAME = rf"(?P<month>{_MONTH})"
_NAMED_DATES = tuple(
    re.compile(rf"\b{pattern}\b", re.IGNORECASE)
    for pattern in (
        rf"{_YEAR}[\s,]+{_MONTH_NAME}[\s,]+{_DAY}",  # 2082 Ashadh 31
        rf"{_MONTH_NAME}\s+{_DAY}[\s,]+{_YEAR}",  # Ashadh 31, 2082
        rf"{_DAY}\s+{_MONTH_NAME}[\s,]+{_YEAR}",  # 31 Ashadh 2082
    )
)
_NUMERIC_DATE = re.compile(r"\b(?P<year>20\d{2})[-/.](?P<month>\d{1,2})[-/.](?P<day>\d{1,2})\b")


def _bs_date(year: int, month: int, day: int) -> str | None:
    """``YYYY-MM-DD`` when the parts can form a BS date, else None."""
    if 1 <= month <= len(BS_MONTHS) and 1 <= day <= BS_MAX_DAY:
        return f"{year:04d}-{month:02d}-{day:02d}"
    return None


def find_bs_dates(text: str) -> tuple[str, ...]:
    """The BS dates in ``text`` as ``YYYY-MM-DD``, in order of appearance, without repeats."""
    found: list[tuple[int, str]] = []
    for pattern in _NAMED_DATES:
        for match in pattern.finditer(text):
            month = _MONTH_NUMBER[match["month"].lower()]
            date = _bs_date(int(match["year"]), month, int(match["day"]))
            if date:
                found.append((match.start(), date))
    for match in _NUMERIC_DATE.finditer(text):
        year = int(match["year"])
        if year >= BS_NUMERIC_MIN_YEAR:
            date = _bs_date(year, int(match["month"]), int(match["day"]))
            if date:
                found.append((match.start(), date))
    return tuple(dict.fromkeys(date for _, date in sorted(found)))


def format_date_hint(question: str) -> str:
    """A system-prompt line naming the question's BS dates, or "" when it has none."""
    dates = find_bs_dates(question)
    if not dates:
        return ""
    listed = ", ".join(dates)
    return (
        f"\n\nNEPALI DATES IN THIS QUESTION: {listed} (BS, YYYY-MM-DD). Before fetching any "
        "figure, call get_date_info with date_bs set to each of them to get the AD date, then "
        "use that AD date. Never treat a BS date as an AD date, and never say a BS date has no "
        "data before converting it."
    )
