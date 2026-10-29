"""Size limits for tool results that are handed to the language model.

Layer: agent helpers. ``limit_tool_output`` takes the text a tool returned and makes sure it stays
small: a JSON list of rows is cut to ``max_rows`` rows and then to ``max_chars`` characters, and the
result says how many rows were left out so the model can narrow its next query. A JSON object
that is too large keeps its scalar fields and has its longest list fields shortened, with an
``<field>_omitted`` count each. Other text is cut to ``max_chars`` with a visible marker. JSON is
always cut on whole rows, so it stays valid JSON. Nothing here knows about branches or access: scoping is done by the
tools before this runs.

Depends on:
    - Python standard library only.

Used by:
    - ``app.agent.nodes.tool_execution_node``: applies it to every tool result.
    - ``tests.test_tool_output``.

Notes:
    - A list is returned as ``{"rows_shown", "rows_omitted", "note", "rows"}`` only when rows were
      removed; a list that fits is returned unchanged (compact JSON).
"""

import json
from typing import Any

TEXT_TRUNCATED_MARKER = "\n...[output truncated to fit the size limit]"
OMITTED_NOTE = (
    "Some rows were left out to keep the answer small. Ask for fewer rows: add a branch, a "
    "narrower date range, or a specific metric or account."
)
RESULT_TOO_LARGE = "RESULT_TOO_LARGE: the result does not fit the size limit. Narrow the query."


def _compact(value: Any) -> str:
    """JSON without extra whitespace (fewer tokens than indented JSON)."""
    return json.dumps(value, default=str, separators=(",", ":"))


def _wrap(rows: list[Any], omitted: int) -> str:
    """The shortened list together with how many rows were dropped."""
    return _compact(
        {"rows_shown": len(rows), "rows_omitted": omitted, "note": OMITTED_NOTE, "rows": rows}
    )


def _fit_rows(rows: list[Any], max_rows: int, max_chars: int) -> str:
    """Keeps as many leading rows as the row and character limits allow."""
    kept = rows[:max_rows]
    if len(kept) == len(rows):
        compact = _compact(kept)
        if len(compact) <= max_chars:
            return compact
    while kept and len(_wrap(kept, len(rows) - len(kept))) > max_chars:
        kept = kept[:-1]
    return _wrap(kept, len(rows) - len(kept))


def _fit_object(payload: dict[str, Any], max_chars: int) -> str:
    """Shortens the longest list fields of an object (keeping leading rows) until it fits.

    Each shortened field ``x`` gets ``x_omitted`` with the number of rows left out, so the result
    stays valid JSON and the scalar fields (totals, summaries) are kept whole.
    """
    result = dict(payload)
    omitted: dict[str, int] = {}
    text = _compact(result)
    while len(text) > max_chars:
        lists = [k for k, v in result.items() if isinstance(v, list) and v and k not in omitted]
        lists += [k for k in omitted if result[k]]
        if not lists:
            return _compact({"error": RESULT_TOO_LARGE})
        key = max(lists, key=lambda k: len(_compact(result[k])))
        rows = result[key]
        row_size = max(1, len(_compact(rows)) // len(rows))
        drop = min(len(rows), max(1, (len(text) - max_chars) // row_size + 1))
        result[key] = rows[: len(rows) - drop]
        omitted[key] = omitted.get(key, 0) + drop
        result[f"{key}_omitted"] = omitted[key]
        result["size_note"] = OMITTED_NOTE
        text = _compact(result)
    return text


def limit_tool_output(content: str, max_rows: int, max_chars: int) -> str:
    """Returns the tool output unchanged when it is small, or a shortened version of it."""
    try:
        parsed = json.loads(content)
    except (json.JSONDecodeError, TypeError):
        parsed = None
    if isinstance(parsed, list):
        return _fit_rows(parsed, max_rows, max_chars)
    if isinstance(parsed, dict) and len(content) > max_chars:
        return _fit_object(parsed, max_chars)
    if len(content) > max_chars:
        return content[:max_chars] + TEXT_TRUNCATED_MARKER
    return content
