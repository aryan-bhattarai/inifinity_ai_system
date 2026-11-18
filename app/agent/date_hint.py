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

from app.models.nepali_calendar import BS_MONTHS, month_number, month_spellings

BS_NUMERIC_MIN_YEAR = 2070  # BS 2070 = AD 2013; AD years this high are far in the future
BS_MAX_DAY = 32  # BS months have up to 32 days

_MONTH = "|".join(month_spellings())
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
# A month named with a year and no day: "Jestha 2082", "end of Asar 2082", "2081 Poush".
_MONTHS_OF_YEAR = tuple(
    re.compile(rf"\b{pattern}\b", re.IGNORECASE)
    for pattern in (rf"{_MONTH_NAME}[\s,]+{_YEAR}", rf"{_YEAR}[\s,]+{_MONTH_NAME}")
)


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
            month = month_number(match["month"])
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


def _full_date_spans(text: str) -> list[tuple[int, int]]:
    """Where the full named dates (with a day) are, so their month and year are not re-read."""
    return [match.span() for pattern in _NAMED_DATES for match in pattern.finditer(text)]


def find_bs_months(text: str) -> tuple[tuple[int, str], ...]:
    """The BS months named with a year but no day, as ``(year, Month)``, without repeats."""
    taken = _full_date_spans(text)
    found: list[tuple[int, tuple[int, str]]] = []
    for pattern in _MONTHS_OF_YEAR:
        for match in pattern.finditer(text):
            start, end = match.span()
            if any(start < t_end and t_start < end for t_start, t_end in taken):
                continue
            number = month_number(match["month"])
            if number is not None:
                found.append((start, (int(match["year"]), BS_MONTHS[number][0].capitalize())))
    return tuple(dict.fromkeys(month for _, month in sorted(found)))


def format_date_hint(question: str) -> str:
    """System-prompt lines naming the question's BS dates and months, or "" when it has none."""
    hint = ""
    dates = find_bs_dates(question)
    if dates:
        hint += (
            f"\n\nNEPALI DATES IN THIS QUESTION: {', '.join(dates)} (BS, YYYY-MM-DD). Before "
            "fetching any figure, call get_date_info with date_bs set to each of them to get the "
            "AD date, then use that AD date. Never treat a BS date as an AD date, and never say "
            "a BS date has no data before converting it."
        )
    months = find_bs_months(question)
    if months:
        listed = ", ".join(f"{name} {year}" for year, name in months)
        calls = "; ".join(
            f"get_date_info(year_bs={year}, month_name_bs='{name}')" for year, name in months
        )
        hint += (
            f"\n\nNEPALI MONTHS IN THIS QUESTION: {listed}. Call {calls}. The row with "
            "is_month_end_bs true is the month's last day: fetch the figures on that AD date "
            "(for what came in during the month, read bs_month_to_date there)."
        )
    return hint
