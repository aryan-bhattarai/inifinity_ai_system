"""Run every question of the CBS query catalogue (Excel) through the agent, traced in LangSmith.

For each row of the sheet ``Query Catalogue`` (columns ``Query ID`` and ``Sample User Question``)
the script runs the same LangGraph agent the API uses, as a real user of the control database (so
client, branch scope and memory isolation are exactly those of a chat), one question at a time,
with a pause between questions so the LLM provider does not rate-limit the run. Each question is
a new conversation. Every run is sent to LangSmith with the query id as run name, the category as
tag and the catalogue columns (plus the expected answer, when an answer file is given) as
metadata. A JSON Lines result file records route, tool calls, tokens, cost, time and the answer;
``--resume`` skips questions already in it, so a stopped run can be continued.

Run, from the project root, with the LLM Guard reachable (``connect_guard_only.bat`` when working
on a laptop) and LANGCHAIN_API_KEY set in ``.env``::

    python -m scripts.run_query_catalogue                       # all questions, 15 s apart
    python -m scripts.run_query_catalogue --limit 5             # try the first five
    python -m scripts.run_query_catalogue --ids Q0001 Q0042     # chosen questions
    python -m scripts.run_query_catalogue --resume --out data/eval_runs/run1.jsonl
    python -m scripts.run_query_catalogue --project copomis-catalogue --delay 20

This uses the LIVE system: SQL Server, Redis, the LLM provider(s), the LLM Guard and LangSmith
(question and answer text leave the network). It costs money. The turns are also written to the
conversation log of the chosen user, like any chat.

Depends on:
    - ``app.agent.graph``: ``build_graph`` (the agent), ``app.agent.turn_config``: run config.
    - ``app.auth``: the control-database user directory and branch-scope rules.
    - ``app.usage``: usage collector and cost calculator.
    - ``app.security.guard_client``: pre-flight check that the Guard is reachable.
    - ``openpyxl``: reads the catalogue.

Used by:
    - Run manually. Not imported by other modules and not part of the test suite.

Notes:
    - Rate limits: a question whose error mentions 429 / rate limit is retried after a longer
      wait (``--rate-limit-wait``), up to ``--retries`` times.
    - Ctrl+C stops after the current question; the result file keeps what was done.
"""

import argparse
import asyncio
import json
import os
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import grpc
import openpyxl
from langchain_core.messages import ToolMessage

from app.agent.graph import build_graph
from app.agent.turn_config import build_turn_config
from app.auth.factory import get_branch_catalog, get_user_directory
from app.auth.scope import build_principal
from app.config import get_settings
from app.security.guard_client import AnalyticsGuardClient
from app.usage.callback import UsageCallbackHandler
from app.usage.factory import create_cost_calculator

DEFAULT_CATALOGUE = r"C:\Users\aryan\OneDrive\Documents\infodev docs\CBS_LLM_Query_Catalogue.xlsx"
DEFAULT_ANSWERS = (
    r"C:\Users\aryan\OneDrive\Documents\infodev docs\artifacts\query_results_cleaned.json"
)
SHEET = "Query Catalogue"
ID_COLUMN = "Query ID"
QUESTION_COLUMN = "Sample User Question"
DEFAULT_CLIENT = "demo"
DEFAULT_USERNAME = "0001"
DEFAULT_DELAY_SECONDS = 15.0
DEFAULT_RATE_LIMIT_WAIT_SECONDS = 60.0
DEFAULT_RETRIES = 2
GUARD_TIMEOUT_SECONDS = 5.0
ANSWER_PREVIEW_CHARS = 300
# The script builds a user context directly (no token is issued), so it names its own session.
CATALOGUE_SESSION_ID = "query-catalogue"
RATE_LIMIT_MARKERS = ("429", "rate limit", "rate_limit", "too many requests")


@dataclass(frozen=True)
class CatalogueQuestion:
    """One row of the catalogue."""

    query_id: str
    question: str
    columns: dict[str, str]


def read_catalogue(path: Path) -> list[CatalogueQuestion]:
    """Reads the question rows of the catalogue sheet; rows without an id or question are skipped."""
    sheet = openpyxl.load_workbook(path, read_only=True, data_only=True)[SHEET]
    rows = sheet.iter_rows(values_only=True)
    header = [str(cell or "").strip() for cell in next(rows)]
    if ID_COLUMN not in header or QUESTION_COLUMN not in header:
        raise SystemExit(
            f"Sheet '{SHEET}' needs the columns '{ID_COLUMN}' and '{QUESTION_COLUMN}'."
        )
    questions = []
    for row in rows:
        values = {name: str(cell).strip() for name, cell in zip(header, row) if name and cell}
        query_id, question = values.get(ID_COLUMN), values.get(QUESTION_COLUMN)
        if query_id and question:
            questions.append(CatalogueQuestion(query_id, question, values))
    return questions


def read_expected_answers(path: Path | None) -> dict[str, str]:
    """Expected answers by query id from a JSON list of {id, answer}; empty if there is no file."""
    if not path or not path.exists():
        return {}
    items = json.loads(path.read_text(encoding="utf-8"))
    return {item["id"]: item.get("answer", "") for item in items if "id" in item}


def configure_tracing(project: str | None) -> str:
    """Turns LangSmith tracing on for this process; stops if there is no API key."""
    settings = get_settings()
    if not settings.LANGCHAIN_API_KEY:
        raise SystemExit("LANGCHAIN_API_KEY is empty in .env: runs could not be traced.")
    chosen = project or settings.LANGCHAIN_PROJECT
    os.environ["LANGCHAIN_TRACING_V2"] = "true"
    os.environ["LANGCHAIN_API_KEY"] = settings.LANGCHAIN_API_KEY
    os.environ["LANGCHAIN_PROJECT"] = chosen
    return chosen


def check_guard() -> None:
    """Stops early if the LLM Guard is unreachable (every question would be refused)."""
    try:
        grpc.channel_ready_future(AnalyticsGuardClient().channel).result(
            timeout=GUARD_TIMEOUT_SECONDS
        )
    except Exception:
        raise SystemExit(
            "The LLM Guard is not reachable, so every question would be refused. "
            "Start the Guard tunnel (connect_guard_only.bat) and check LLM_GUARD_TARGET."
        )


def load_user(client_id: str, username: str) -> dict[str, Any]:
    """The user context of a real control-database user, as the API builds it from a token."""
    directory = get_user_directory()
    user = directory.find_user(client_id, username)
    if user is None or not user.is_active:
        raise SystemExit(
            f"User '{username}' of client '{client_id}' does not exist or is inactive."
        )
    principal = build_principal(user, None, get_branch_catalog(), CATALOGUE_SESSION_ID)
    context = principal.to_user_context()
    return {
        "user_id": context.user_id,
        "full_name": context.full_name,
        "allowed_branches": list(context.allowed_branches),
        "client_id": context.client_id,
        "all_branches": context.all_branches,
    }


def tools_called(messages: list) -> list[str]:
    """Names of the tools that ran in this turn."""
    return [m.name for m in messages if isinstance(m, ToolMessage)]


def is_rate_limited(error: Exception) -> bool:
    """True when the provider refused because of too many requests."""
    text = str(error).lower()
    return any(marker in text for marker in RATE_LIMIT_MARKERS)


async def run_question(
    graph, item: CatalogueQuestion, user: dict[str, Any], expected: str | None
) -> dict[str, Any]:
    """Runs one question as a new conversation and returns its result record."""
    collector = UsageCallbackHandler()
    config = build_turn_config(
        user["user_id"],
        user["full_name"],
        user["allowed_branches"],
        str(uuid4()),
        collector,
        client_id=user["client_id"],
        all_branches=user["all_branches"],
    )
    category = item.columns.get("Category", "")
    config["run_name"] = f"{item.query_id} {category}".strip()
    config["tags"] = ["query_catalogue", category] if category else ["query_catalogue"]
    config["metadata"] = {"query_id": item.query_id, **item.columns}
    if expected:
        config["metadata"]["expected_answer"] = expected

    started = time.perf_counter()
    state = await graph.ainvoke({"user_input": item.question}, config=config)
    seconds = round(time.perf_counter() - started, 2)
    cost = create_cost_calculator().calculate(collector.calls)
    answer = str(state.get("final_output") or "")
    return {
        "query_id": item.query_id,
        "category": category,
        "question": item.question,
        "route": state.get("route"),
        "security_violation": str(state.get("security_violation") or "") or None,
        "tools": tools_called(state.get("messages", [])),
        "llm_calls": len(collector.calls),
        "input_tokens": cost.input_tokens,
        "output_tokens": cost.output_tokens,
        "cost_usd": str(cost.total_cost_usd),
        "seconds": seconds,
        "answer": answer,
        "expected_answer": expected,
        "error": None,
    }


async def run_with_retries(graph, item, user, expected, args) -> dict[str, Any]:
    """Runs a question, waiting and retrying when the provider rate-limits."""
    for attempt in range(args.retries + 1):
        try:
            return await run_question(graph, item, user, expected)
        except Exception as exc:
            if is_rate_limited(exc) and attempt < args.retries:
                print(f"    rate limited; waiting {args.rate_limit_wait:.0f}s and retrying")
                await asyncio.sleep(args.rate_limit_wait)
                continue
            return {
                "query_id": item.query_id,
                "category": item.columns.get("Category", ""),
                "question": item.question,
                "error": f"{type(exc).__name__}: {str(exc)[:500]}",
            }
    raise AssertionError("unreachable")


def already_done(out: Path) -> set[str]:
    """Query ids that already have a successful result; failed questions are run again."""
    return {r["query_id"] for r in read_records(out) if r.get("query_id") and not r.get("error")}


def read_records(out: Path) -> list[dict[str, Any]]:
    """The result records of the output file, skipping a half-written line (run stopped mid-write)."""
    if not out.exists():
        return []
    records = []
    for line in out.read_text(encoding="utf-8").splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return records


def append_record(out: Path, record: dict[str, Any]) -> None:
    """Appends one JSON line, starting a new line if the file ends in a half-written one."""
    starts_clean = not out.exists() or out.stat().st_size == 0
    if not starts_clean:
        with out.open("rb") as handle:
            handle.seek(-1, 2)
            starts_clean = handle.read(1) == b"\n"
    with out.open("a", encoding="utf-8") as handle:
        handle.write(
            ("" if starts_clean else "\n")
            + json.dumps(record, ensure_ascii=False, default=str)
            + "\n"
        )


def select(questions: list[CatalogueQuestion], args, done: set[str]) -> list[CatalogueQuestion]:
    """Applies --ids, --start, --limit and --resume."""
    chosen = [q for q in questions if not args.ids or q.query_id in set(args.ids)]
    chosen = chosen[args.start :]
    if args.limit:
        chosen = chosen[: args.limit]
    return [q for q in chosen if q.query_id not in done]


def print_summary(out: Path) -> None:
    """Totals over the latest result of each question in the output file."""
    latest = {r["query_id"]: r for r in read_records(out) if r.get("query_id")}
    results = list(latest.values())
    ok = [r for r in results if not r.get("error")]
    cost = sum(Decimal(r["cost_usd"]) for r in ok)
    tokens = sum(r["input_tokens"] + r["output_tokens"] for r in ok)
    print("\n=== Summary")
    print(f"questions: {len(results)}  answered: {len(ok)}  errors: {len(results) - len(ok)}")
    print(f"refused by the Guard: {sum(1 for r in ok if r.get('security_violation'))}")
    if ok:
        print(f"tokens: {tokens:,}  (avg {tokens // len(ok):,} per question)")
        print(f"cost: ${cost:.4f}  (avg ${cost / len(ok):.5f} per question)")
        print(f"avg time: {sum(r['seconds'] for r in ok) / len(ok):.1f}s")
    print(f"results: {out}")


def parse_args() -> argparse.Namespace:
    """Command-line options."""
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--catalogue", default=DEFAULT_CATALOGUE, help="the Excel query catalogue")
    p.add_argument(
        "--answers", default=DEFAULT_ANSWERS, help="JSON with expected answers (optional)"
    )
    p.add_argument("--client", default=DEFAULT_CLIENT, help="client id of the user to run as")
    p.add_argument("--username", default=DEFAULT_USERNAME, help="username to run as")
    p.add_argument("--project", default=None, help="LangSmith project (default: LANGCHAIN_PROJECT)")
    p.add_argument(
        "--delay", type=float, default=DEFAULT_DELAY_SECONDS, help="seconds between questions"
    )
    p.add_argument("--rate-limit-wait", type=float, default=DEFAULT_RATE_LIMIT_WAIT_SECONDS)
    p.add_argument(
        "--retries", type=int, default=DEFAULT_RETRIES, help="retries after a rate limit"
    )
    p.add_argument("--ids", nargs="*", help="only these query ids, e.g. Q0001 Q0042")
    p.add_argument("--start", type=int, default=0, help="skip the first N questions")
    p.add_argument("--limit", type=int, default=0, help="run at most N questions")
    p.add_argument("--out", default=None, help="result file (JSON Lines)")
    p.add_argument("--resume", action="store_true", help="skip questions already in --out")
    return p.parse_args()


async def main() -> None:
    """Loads the catalogue, checks the services and runs the questions one by one."""
    args = parse_args()
    if args.resume and not args.out:
        raise SystemExit("--resume needs --out (the file of the run to continue).")
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = Path(args.out or f"data/eval_runs/catalogue_{stamp}.jsonl")
    out.parent.mkdir(parents=True, exist_ok=True)

    questions = read_catalogue(Path(args.catalogue))
    expected = read_expected_answers(Path(args.answers) if args.answers else None)
    todo = select(questions, args, already_done(out) if args.resume else set())
    project = configure_tracing(args.project)
    check_guard()
    user = load_user(args.client, args.username)
    graph = build_graph()

    print(f"{len(questions)} questions in the catalogue, running {len(todo)}")
    print(
        f"user {args.username} ({'all branches' if user['all_branches'] else user['allowed_branches']})"
        f", LangSmith project '{project}', {args.delay:.0f}s between questions"
    )
    try:
        for number, item in enumerate(todo, start=1):
            print(f"[{number}/{len(todo)}] {item.query_id}: {item.question}")
            record = await run_with_retries(graph, item, user, expected.get(item.query_id), args)
            append_record(out, record)
            if record.get("error"):
                print(f"    ERROR {record['error'][:200]}")
            else:
                print(
                    f"    {record['route']} | tools {record['tools']} | "
                    f"{record['input_tokens'] + record['output_tokens']:,} tok | "
                    f"${Decimal(record['cost_usd']):.5f} | {record['seconds']}s"
                )
                print(f"    {record['answer'][:ANSWER_PREVIEW_CHARS].replace(chr(10), ' ')}")
            if number < len(todo):
                await asyncio.sleep(args.delay)
    except (KeyboardInterrupt, asyncio.CancelledError):
        print("\nStopped. Continue later with --resume --out", out)
    if out.exists():
        print_summary(out)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(main())
