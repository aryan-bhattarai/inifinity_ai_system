"""The Nepali (Bikram Sambat) months: their numbers, names and common spellings.

Domain model with no infrastructure code. ``BS_MONTHS`` maps each month number (1 = Baisakh ...
12 = Chaitra) to its spellings, the first being the name stored in ``DIM_DATE.month_name_bs``
(upper-cased). ``month_number`` resolves any of the spellings, ignoring case and spaces.

Used by:
    - ``app.agent.date_hint``: finds BS dates written with month names in a question.
    - ``app.tools.copomis_tools``: ``get_date_info`` looks a month up by its number, so any
      spelling the user or the model writes finds it.
    - ``database/migration/6_dim_date_month_names.sql`` stores the same names (keep in step).
"""

BS_MONTHS: dict[int, tuple[str, ...]] = {
    1: ("baisakh", "baishakh", "vaisakh", "vaishakh", "besakh"),
    2: ("jestha", "jeth", "jyeshtha", "jesth"),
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

_MONTH_NUMBER = {name: number for number, names in BS_MONTHS.items() for name in names}


def month_number(name: str) -> int | None:
    """The month number (1-12) of any known spelling, or None."""
    return _MONTH_NUMBER.get(name.strip().casefold())


def month_spellings() -> tuple[str, ...]:
    """Every known spelling, longest first (for building a regular expression)."""
    return tuple(sorted(_MONTH_NUMBER, key=len, reverse=True))
