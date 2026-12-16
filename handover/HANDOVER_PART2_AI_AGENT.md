# Handover Part 2: The AI agent (LangGraph pipeline) and prompts

> **Part 2 of the INFINITY AI handover.** Start with [HANDOVER.md](HANDOVER.md) for the overview, the feature map
> and the list of risks. Line numbers refer to git commit `9c987d9` (2026-12-08); if the code has changed since,
> search for the function or class name shown next to the line number.

Scope of this part: everything under `app/agent/` (including `app/agent/nodes/`) and `app/prompts/`.
Other layers (tools, data service, LLM service, security pipeline, memory, usage/cost, API) are
covered by other parts; they are only mentioned here where the agent layer uses them.

All line numbers were taken from the files as they are on branch `main` at commit `9c987d9`.

---

## 1. Plain-language overview

### What this layer does

A bank manager types a question such as "What were our total deposits at the end of Jestha 2082?".
The API (`app/api/main.py`) hands that text to a **LangGraph graph**: a fixed flow chart of small
steps called **nodes**. Each node reads a shared dictionary called the **state** (`AgentState`,
`app/agent/state.py:36-61`), does one job, and returns the keys it wants to change.

In plain words, one question goes through these stages:

1. **Load memory**: the last few questions and answers of this conversation are loaded from Redis
   and the new question is appended.
2. **Input security**: the question is scanned (LLM Guard). A bad question is refused with a fixed
   text.
3. **Intent classification**: a small, cheap LLM decides which "specialist" should answer
   (balance, ratio, trend, comparison, anomaly, report, data validation), or whether the question
   is small talk, or out of scope.
4. **Specialist (executor)**: a bigger LLM with a specialist system prompt and a fixed set of
   **tools** (Python functions that read pre-computed figures from the database). The LLM does not
   write SQL; it can only ask for tools. It is *forced* to call a data tool before it may answer.
5. **Tool execution + validation loop**: the requested tools run (with the user's branch
   permissions), results are size-limited, checked, counted, and fed back to the specialist. This
   repeats until the specialist writes a text answer or a budget is used up.
6. **Grounding check**: the answer is only released if a data tool actually ran for this question.
   Otherwise the user gets a fixed "no data found" reply.
7. **Tagging, output security**: the answer is tagged (category/response type) and scanned again
   (LLM Guard on the output).
8. **Persistence**: one audit row (user, question, answer, route, status, latency, tokens, cost) is
   written, then the conversation memory is saved back to Redis.

Two important design ideas run through the whole layer:

- **The LLM is never trusted.** Its route choice is mapped to known nodes, its tool calls run only
  against registered tools with branch checks inside each tool, its answer must be backed by tool
  data, and the text passes an output guard. Fallback texts are hard-coded constants.
- **The database computes; the LLM explains.** Prompts repeatedly tell the model to copy numbers
  exactly and not to compute growth, YoY etc. itself.

### Graph diagram (accurate to `app/agent/graph.py:224-334`)

```
                         START
                           |
                   load_memory_node                  (graph.py:296-297)
                           |
                     security_node
                           | check_security (graph.py:112-114)
            +--------------+-------------------------------+
            | violation                                    | ok
            v                                              v
   security_fallback_node <---------+           intent_classifier_node
            |                       |                      | route_query (graph.py:117-139)
            |                       |   +------------+-----+------+------------------------------+
            |                       |   |            |            |                              |
            |                       |   v            v            v                              v
            |                       | conversational scope_guard  7 data executors:        date_resolver_node
            |                       |  _node         _node        balance / ratio / trend /       |
            |                       |   |            |            anomaly / comparison /          | route_from_date_resolver
            |                       |   |            |            report_orchestrator /           | (graph.py:192-211)
            |                       |   |            |            validation  (*_node)            |
            |                       |   |            |                 |                          |
            |                       |   |            |  check_executor_tools (graph.py:142-154)   |
            |                       |   |            |   +-------------+-------------+            |
            |                       |   |            |   | tool calls  | tool calls  | no tool    |
            |                       |   |            |   | & budget ok | & budget    | calls      |
            |                       |   |            |   v             | used up     v            |
            |                       |   |            | tool_execution_node <---------|------------+ (tool calls)
            |                       |   |            |   |             |      grounding_check_node|
            |                       |   |            |   v             |             |            |
            |                       |   |            | result_validator_node         | route_from_grounding
            |                       |   |            |   | route_from_validator      | (grounding_check_node.py:59-61)
            |                       |   |            |   | (graph.py:157-189)        |            |
            |                       |   |            |   +-- back to executor of     |            |
            |                       |   |            |   |   `route` (or date_resolver)           |
            |                       |   |            |   +-- retries >= MAX --+      |            |
            |                       |   |            |                        v      v            |
            |                       |   |            |              graceful_fallback_node <------+-- ungrounded
            |                       |   v            v                        |      | grounded       (date_resolver with
            |                       | response_tagger_node <------------------|------+                no tool calls goes
            |                       |   |                                     |                       to an executor,
            |                       |   v                                     |                       normally balance)
            |                       | output_sanitization_node                |
            |                       |   | check_output_security (graph.py:214-218)
            |                       +---+ violation                           |
            |                           | ok                                  |
            v                           v                                     v
                      persist_conversation_node  <----------------------------+
                                 |
                          save_memory_node
                                 |
                                END
```

Edge list exactly as wired in `build_graph`:

| Line(s) | From | To |
|---|---|---|
| graph.py:296 | entry point | `load_memory_node` |
| graph.py:297 | `load_memory_node` | `security_node` |
| graph.py:298 | `security_node` | `check_security` -> `security_fallback_node` or `intent_classifier_node` |
| graph.py:299 | `intent_classifier_node` | `route_query` -> one of 10 nodes |
| graph.py:301-311 | each of the 7 data executors | `check_executor_tools` -> `tool_execution_node`, `graceful_fallback_node` or `grounding_check_node` |
| graph.py:312 | `grounding_check_node` | `route_from_grounding` -> `response_tagger_node` or `graceful_fallback_node` |
| graph.py:314 | `date_resolver_node` | `route_from_date_resolver` -> `tool_execution_node` or an executor |
| graph.py:316 | `tool_execution_node` | `result_validator_node` |
| graph.py:317 | `result_validator_node` | `route_from_validator` -> executor of `route`, `graceful_fallback_node`, or `response_tagger_node` |
| graph.py:319 | `scope_guard_node` | `response_tagger_node` |
| graph.py:320 | `conversational_node` | `response_tagger_node` |
| graph.py:321 | `response_tagger_node` | `output_sanitization_node` |
| graph.py:322 | `output_sanitization_node` | `check_output_security` -> `security_fallback_node` or `persist_conversation_node` |
| graph.py:324 | `graceful_fallback_node` | `persist_conversation_node` |
| graph.py:325 | `security_fallback_node` | `persist_conversation_node` |
| graph.py:326 | `persist_conversation_node` | `save_memory_node` |
| graph.py:327 | `save_memory_node` | `END` |

Note: `graceful_fallback_node` and `security_fallback_node` do **not** pass through
`output_sanitization_node`; their texts are constants.

---

## 2. File-by-file reference

### `app/agent/__init__.py` (27 lines)

**Purpose:** Package marker that re-exports `build_graph` and `AgentState`. Importing the package
imports `graph.py`, which reads settings at import time.

| Lines | Name | What it does |
|---|---|---|
| 1-19 | module docstring | Describes the package layout. |
| 21-22 | imports | `build_graph`, `AgentState`. |
| 24-27 | `__all__` | Public names. |

**Used by:** nobody imports the package-level names (callers import `app.agent.graph` / `app.agent.state` directly).
**Depends on:** `app/agent/graph.py`, `app/agent/state.py`.

### `app/agent/config_keys.py` (19 lines)

**Purpose:** Single source of truth for the string keys inside `config["configurable"]`, so the
config builder and the nodes that read it cannot drift apart.

| Lines | Name | What it does |
|---|---|---|
| 15 | `THREAD_ID_KEY = "thread_id"` | Redis memory thread id. |
| 16 | `USER_CONTEXT_KEY = "user_context"` | User id, name, branches, client id. |
| 17 | `CONVERSATION_ID_KEY = "conversation_id"` | Conversation id for the audit log. |
| 18 | `TURN_STARTED_AT_KEY = "turn_started_at"` | UTC start time, for latency. |
| 19 | `USAGE_COLLECTOR_KEY = "usage_collector"` | Token/cost callback handler. |

**Used by:** `app/agent/turn_config.py`, `app/agent/nodes/persist_conversation_node.py`, `app/api/main.py`, `tests/test_conversation_log.py`.
**Depends on:** nothing.
Note: `load_memory_node.py:45,49` and `save_memory_node.py:39` use the literal strings `"thread_id"` / `"user_context"` instead of these constants (same values).

### `app/agent/state.py` (61 lines)

**Purpose:** Defines `AgentState`, the `TypedDict` passed to every node. `messages` uses the
`operator.add` reducer (nodes *append* messages); every other key is overwritten by the last writer.

| Lines | Name | What it does |
|---|---|---|
| 36-61 | `AgentState` | The state schema. |
| 39 | `messages` | Conversation + tool messages; appended via `operator.add`. |
| 40 | `user_input` | Raw question as sent by the caller (the only input key; see `app/api/main.py:343-344`). |
| 42 | `intent` | **Unused** (never written). |
| 43 | `category` | Written by `response_tagger_node`. |
| 44 | `subcategory` | **Unused**. |
| 45 | `route` | Classifier's route; drives routing. |
| 46 | `required_metrics` | **Unused**. |
| 47 | `time_dimension` | **Unused**. |
| 48 | `is_answerable` | Written by classifier, never read for routing. |
| 49 | `suggested_chart` | Classifier's chart hint; copied into `query_tag`. |
| 50 | `chart_base64` | **Unused** in the agent. |
| 52 | `tool_retries` | Count of failed/empty tool rounds. |
| 53 | `total_tool_calls` | Count of tool rounds (validator passes). |
| 54 | `answer_grounded` | Set by `grounding_check_node`. |
| 55 | `unverified_figures` | Answer figures not found in tool data (review only). |
| 56 | `query_tag` | `{category, response_type, suggested_chart}`. |
| 57 | `final_output` | The text the user sees. |
| 58 | `security_violation` | `ViolationType` on input/output violation. |
| 61 | `user_context` | `{user_id, full_name, allowed_branches, client_id, all_branches}`. |

**Used by:** `graph.py` and every node; `scripts/test_sec.py`.
**Depends on:** `langchain_core.messages.BaseMessage`.

### `app/agent/graph.py` (334 lines)

**Purpose:** Wires all nodes into a compiled LangGraph and holds the routing (edge) functions.

| Lines | Name | What it does |
|---|---|---|
| 1-41 | module docstring | Summary of the flow. |
| 43-103 | imports | All node functions, `AgentState`, settings, repository/cost factories. |
| 105 | `MAX_RETRIES` | `settings.MAX_TOOL_RETRIES` (default 3, `app/config.py:185`), read **at import**. |
| 106 | `MAX_TOTAL_TOOL_CALLS` | `settings.MAX_TOTAL_TOOL_CALLS` (default 6, `app/config.py:186`), read at import. |
| 112-114 | `check_security` | `security_violation` set -> `security_fallback_node`, else `intent_classifier_node`. |
| 117-139 | `route_query` | Maps `route` string to node name; anything unknown -> `balance_executor_node` (line 139). |
| 142-154 | `check_executor_tools` | Last message has tool calls: if `total_tool_calls >= MAX_TOTAL_TOOL_CALLS` -> `graceful_fallback_node`, else `tool_execution_node`. No tool calls -> `grounding_check_node`. |
| 157-189 | `route_from_validator` | `tool_retries >= MAX_RETRIES` -> `graceful_fallback_node`; last message is a `ToolMessage` -> executor matching `route` (default balance); otherwise `response_tagger_node` (line 189, effectively unreachable, see section 5). |
| 192-211 | `route_from_date_resolver` | Tool calls -> `tool_execution_node`; otherwise substring match on `route` to pick an executor, default `balance_executor_node`. |
| 214-218 | `check_output_security` | Violation -> `security_fallback_node`, else `persist_conversation_node`. |
| 224-334 | `build_graph(conversation_repository=None, cost_calculator=None)` | Builds and compiles the graph. |
| 233-236 | (inside) | Default repository/cost calculator from factories (injectable for tests). |
| 240-294 | (inside) | `add_node` for all 22 nodes. Classifier and executors are `RunnableLambda(sync, afunc=async)` (lines 242-245, 250-281) so both `invoke` and `ainvoke/astream` work. |
| 290-293 | (inside) | Persist node created by `create_persist_conversation_node(repo, cost)`. |
| 296-327 | (inside) | Edges (see table in section 1). |
| 301-309 | `executors` list | The 7 data executors that use `check_executor_tools` (date resolver is NOT in it). |
| 329 | `workflow.compile()` | Returns the compiled graph (return type is annotated `StateGraph` but it is actually a compiled graph). |
| 331-332 | commented code | Mermaid PNG drawing disabled (network timeouts). |

**Used by:** `app/api/main.py:160` (`graph = build_graph(conversation_repository=...)`), `streamlit_app.py`, `scripts/run_50_questions_trace.py`, `tests/test_graph_async_sync.py`.
**Depends on:** every node module, `app.config`, `app.repositories.factory`, `app.repositories.conversation_repository`, `app.usage.factory`, `app.usage.pricing`, `langgraph`, `langchain_core`.

### `app/agent/utils.py` (82 lines)

**Purpose:** History pruning (to bound prompt size) and the branch-context prompt suffix.

| Lines | Name | What it does |
|---|---|---|
| 26 | `OMITTED_TOOL_RESULT` | Placeholder text that replaces a shortened tool result. |
| 29-31 | `_text_size` | Characters of a message (content + tool-call args). |
| 34-52 | `fit_to_budget(messages, max_chars)` | Walks oldest-first and replaces `ToolMessage` contents with the placeholder until total size <= `max_chars`. Never deletes messages (every tool call keeps an answer). |
| 55-67 | `prune_messages(messages, num_turns=2, max_chars=None)` | Keeps messages from the `num_turns`-th last `HumanMessage` on, then calls `fit_to_budget` with `MAX_PROMPT_CHARS` (default 200000, `app/config.py:194`). |
| 70-82 | `format_branch_context(user_context)` | Returns a "USER CONTEXT" block: user's name, authorised branches ("ALL branches of your organization" if `all_branches`), "leave branch_code NULL" rule, "NEVER query unauthorised branches". With no context: "Do not assume any specific branch access" (line 73). Advisory only; tools enforce access. |

**Used by:** `app/agent/executor_call.py`, `app/agent/nodes/date_resolver_node.py`, `tests/test_tenancy.py`.
**Depends on:** `app.config.get_settings`, `langchain_core.messages`.

### `app/agent/executor_call.py` (83 lines)

**Purpose:** The one shared way the 7 data executors call their LLM: builds system prompt (own
prompt + branch context + Nepali date hint), prunes history, binds tools, and forces a tool call
until data evidence exists.

| Lines | Name | What it does |
|---|---|---|
| 40 | `HISTORY_TURNS = 2` | User questions (with tool results) kept in an executor prompt. |
| 43-49 | `ExecutorCall` (frozen dataclass) | `llm_service`, `messages`, `options`. |
| 52-71 | `prepare_executor_call(state, system_prompt, tools, primary_timeout=None)` | Builds `SystemMessage` = `system_prompt + format_branch_context(user_context) + format_date_hint(user_input)` (lines 60-64); new `LLMService(primary_timeout)` (65); `bind_tools(tools)` (66); messages = `[system, *prune_messages(history, 2)]` (69); `options = tool_call_options(history)` (70). |
| 74-77 | `run_executor(call, config)` | Sync `llm_service.invoke(messages, config, **options)`; returns `{"messages": [response]}`. |
| 80-83 | `arun_executor(call, config)` | Async version with `ainvoke`. |

**Used by:** balance, ratio, trend, anomaly, comparison, report orchestrator and validation executor nodes; `tests/test_summary_tools.py`, `tests/test_grounding.py`.
**Depends on:** `app/agent/date_hint.py`, `app/agent/grounding.py`, `app/agent/utils.py`, `app/agent/state.py`, `app.llm.service.LLMService`.

### `app/agent/grounding.py` (130 lines)

**Purpose:** Pure functions deciding whether an answer is backed by data fetched for the *current*
question, and which figures in an answer cannot be found in that data.

| Lines | Name | What it does |
|---|---|---|
| 39 | `REQUIRED_TOOL_CHOICE = "required"` | Value for `tool_choice`. |
| 41 | `NON_EVIDENCE_TOOLS` | `get_date_info`, `generate_analytical_chart` (never return figures). |
| 42 | `EVIDENCE_TOOLS` | All registered tool names (`app.tools.all_tools`) minus the above. |
| 43 | `PERCENT_SCALE = Decimal(100)` | For matching fractions shown as %. |
| 45 | `MISSING_DATA_MARKERS` | `ERROR_NO_DATA_FOUND`, `UNKNOWN_MONTH`, `NO_MATCH`, `NOT_APPLICABLE` (tool says "nothing found"). |
| 47 | `FAILURE_MARKERS` | `Failed to fetch`, `Query failed`, `Execution Error` (system fault). |
| 51 | `_ANSWER_FIGURE` regex | Figures in an answer: grouped digits (Western or Indian grouping), decimals, or 5+ digit integers. Years/days/branch codes (<=4 digits) are skipped. |
| 52 | `_TOOL_NUMBER` regex | Any number in a tool result. |
| 55-60 | `current_turn(messages)` | Messages after the latest `HumanMessage`. |
| 63-71 | `_evidence(messages)` | This turn's `ToolMessage`s from evidence tools, excluding ones starting with `NOT RUN:`. |
| 74-76 | `has_data_evidence` | True if `_evidence` non-empty. |
| 79-90 | `found_no_data` | False if any tool result contains a failure marker; otherwise True when every evidence result starts with a missing-data marker (also True when there is no evidence at all). |
| 93-95 | `tool_call_options` | `{}` once evidence exists, else `{"tool_choice": "required"}`. |
| 98-103 | `_decimal` | Parse number, stripping commas. |
| 106-113 | `_matches` | A known number (or number x 100) rounded to the figure's decimals equals the figure (absolute value). |
| 116-130 | `unverified_figures(answer, messages)` | Tuple of answer figures that no tool number matches. |

**Used by:** `app/agent/executor_call.py`, `app/agent/nodes/grounding_check_node.py`, `app/agent/nodes/graceful_fallback_node.py` (`found_no_data`), `tests/test_grounding.py`.
**Depends on:** `app/agent/nodes/tool_execution_node.py` (`NOT_RUN_PREFIX`), `app.tools.all_tools`.

### `app/agent/date_hint.py` (112 lines)

**Purpose:** Finds Nepali (Bikram Sambat, BS) dates and months in the question and produces an
extra system-prompt paragraph telling the executor to convert them with `get_date_info` first.

| Lines | Name | What it does |
|---|---|---|
| 22 | `BS_NUMERIC_MIN_YEAR = 2070` | Numeric dates (2082-03-31) are read as BS only from this year (so AD 2025-07-15 is not mistaken). |
| 23 | `BS_MAX_DAY = 32` | BS months have up to 32 days. |
| 25 | `_MONTH` | Alternation of all month spellings from `app.models.nepali_calendar.month_spellings()` (longest first). |
| 26-28 | `_YEAR`, `_DAY`, `_MONTH_NAME` | Regex parts (year `20xx`, day with optional st/nd/rd/th). |
| 29-36 | `_NAMED_DATES` | Three patterns: `2082 Ashadh 31`, `Ashadh 31, 2082`, `31 Ashadh 2082` (case-insensitive). |
| 37 | `_NUMERIC_DATE` | `YYYY[-/.]M[-/.]D`. |
| 39-42 | `_MONTHS_OF_YEAR` | Month + year without day: `Jestha 2082`, `2081 Poush`. |
| 45-49 | `_bs_date` | Format `YYYY-MM-DD` if month 1-12 and day 1-32. |
| 52-67 | `find_bs_dates(text)` | All BS dates, ordered by position, de-duplicated. |
| 70-72 | `_full_date_spans` | Spans of full named dates (so month+year inside them are not counted again). |
| 75-87 | `find_bs_months(text)` | `(year, CanonicalMonthName)` pairs for months named with a year but no day. |
| 90-112 | `format_date_hint(question)` | Builds "NEPALI DATES IN THIS QUESTION: ..." (lines 95-100) and/or "NEPALI MONTHS IN THIS QUESTION: ... Call get_date_info(year_bs=..., month_name_bs='...') ... is_month_end_bs ... bs_month_to_date" (lines 101-111); empty string if none. |

**Used by:** `app/agent/executor_call.py:63`, `tests/test_date_hint.py`.
**Depends on:** `app.models.nepali_calendar` (`BS_MONTHS`, `month_number`, `month_spellings`).

### `app/agent/scope_policy.py` (80 lines)

**Purpose:** Deterministic correction on top of the classifier: a question about the institution's
own figures ("what is my equity") must not be refused as out of scope.

| Lines | Name | What it does |
|---|---|---|
| 34 | `logger` | Console logger. |
| 36 | `SCOPE_GUARD_ROUTE = "scope_guard"` | |
| 37 | `ANSWER_ROUTE = "balance_executor"` | Route used when overriding. |
| 38-39 | `ACCOUNT_NUMBER_MIN_DIGITS = 6`, `_ACCOUNT_NUMBER` | A 6+ digit number means "one account" -> individual-level. |
| 41-60 | `INSTITUTION_METRIC_TERMS` | equity, net worth, capital, reserve, fund, deposit, saving, loan, balance, asset, liabilit, income, expense, profit, borrowing, investment, cash, liquid. |
| 63-70 | `is_institution_metric_question(question)` | False if account number present, or if `guess_scope_context` matched any out-of-scope keyword; True if any institution term appears. |
| 73-80 | `apply_scope_policy(classification, question)` | Only acts when route is `scope_guard`; if the question is institution-level, returns a copy with `route="balance_executor"`, `is_answerable=True`, and logs it. |

**Used by:** `app/agent/nodes/intent_classifier_node.py:76`, `tests/test_scope_policy.py`.
**Depends on:** `app/agent/nodes/scope_guard_node.py` (`guess_scope_context`), `app/prompts/scope_guard_response.py` (`UNMATCHED_CATEGORY`), `app.logger.console`.

### `app/agent/tool_output.py` (96 lines)

**Purpose:** Caps the size of every tool result before it goes to the LLM, always keeping valid JSON
and telling the model how many rows were left out.

| Lines | Name | What it does |
|---|---|---|
| 26 | `TEXT_TRUNCATED_MARKER` | Appended to cut plain text. |
| 27-30 | `OMITTED_NOTE` | "Some rows were left out ... Ask for fewer rows ...". |
| 31 | `RESULT_TOO_LARGE` | Error text when an object cannot be shrunk. |
| 34-36 | `_compact` | Compact JSON (`default=str`). |
| 39-43 | `_wrap` | `{"rows_shown","rows_omitted","note","rows"}`. |
| 46-55 | `_fit_rows(rows, max_rows, max_chars)` | Unchanged if it fits; else keep leading rows within both limits and wrap. |
| 58-81 | `_fit_object(payload, max_chars)` | Repeatedly shortens the largest list field, adding `<field>_omitted` and `size_note`; if no list left, returns `{"error": RESULT_TOO_LARGE}`. |
| 84-96 | `limit_tool_output(content, max_rows, max_chars)` | JSON list -> `_fit_rows`; large JSON object -> `_fit_object`; other long text -> truncate + marker; else unchanged. |

**Used by:** `app/agent/nodes/tool_execution_node.py:125-127`, `tests/test_tool_output.py`.
**Depends on:** standard library only. Limits come from `MAX_TOOL_RESULT_ROWS` (30) and `MAX_TOOL_RESULT_CHARS` (12000), `app/config.py:191-192`.

### `app/agent/turn_config.py` (75 lines)

**Purpose:** Builds the LangGraph run `config` for one turn, shared by all frontends.

| Lines | Name | What it does |
|---|---|---|
| 39-75 | `build_turn_config(user_id, full_name, allowed_branches, conversation_id, usage_collector, extra_configurable=None, *, client_id="", all_branches=False)` | Returns `{"callbacks": [usage_collector], "configurable": {...}}`. |
| 55-58 | (inside) | `thread_id = build_thread_id(client_id, user_id, scope_fingerprint(all_branches, branches), conversation_id)`: memory is isolated per client, user and branch scope even if a conversation id is guessed/reused. |
| 61-74 | (inside) | `configurable` keys: thread id, conversation id, `turn_started_at` (UTC now), usage collector, `user_context` dict; `extra_configurable` merged last (can override anything; never pass untrusted data). |

**Used by:** `app/api/main.py:330-338`, `streamlit_app.py`, `tests/test_memory_isolation.py`, `tests/test_tenancy.py`.
**Depends on:** `app/agent/config_keys.py`, `app.memory.thread_key`, `app.usage.callback.UsageCallbackHandler`.

### `app/agent/nodes/__init__.py` (15 lines)

**Purpose:** Docstring only; lists the node modules. No code.
**Used by:** nothing imports names from it (graph imports node modules directly).

### `app/agent/nodes/load_memory_node.py` (80 lines)

**Purpose:** First node. Loads short-term history from Redis for the thread and appends the new
`HumanMessage`; copies `user_context` from config into state.

| Lines | Name | What it does |
|---|---|---|
| 38 | `logger` | |
| 41-80 | `load_memory_node(state, config)` | Reads `thread_id` (45) and `user_context` (49) from `config["configurable"]`. With a thread id: `RedisShortTermMemory().load(thread_id)` (54); without: warning, empty history (55-57). Returns `messages = history + [HumanMessage(user_input)]` (62-66) and `user_context` (69-77). |

**State:** reads `user_input`; writes `messages`, `user_context`.
**Used by:** graph entry point. **Depends on:** `app.memory.redis_memory.RedisShortTermMemory`, `ConsoleLogger`.

### `app/agent/nodes/security_node.py` (63 lines)

**Purpose:** Input guard. Runs the latest human message through `SecurityPipeline` (LLM Guard).

| Lines | Name | What it does |
|---|---|---|
| 42-63 | `security_node(state)` | If last message is a string `HumanMessage` (50-54): `SecurityPipeline().process(text)` (55-57), replaces the message content in place with `sanitized_input` (58). On `SecurityViolationException` returns `{"security_violation": ViolationType.INPUT_VIOLATION}` (59-61). Otherwise `{}`. |

**Used by:** graph; `check_security`. **Depends on:** `app.security.pipeline.SecurityPipeline`, `app.security.models`.

### `app/agent/nodes/security_fallback_node.py` (47 lines)

**Purpose:** Fixed refusal text for input or output violations.

| Lines | Name | What it does |
|---|---|---|
| 34-47 | `security_fallback_node(state)` | `INPUT_VIOLATION` -> "cannot process this request due to enterprise security guidelines..." (41); `OUTPUT_VIOLATION` -> "unable to display the results ... data safety" (43); other -> "I cannot fulfill this request." (45). Writes `final_output` and appends an `AIMessage`. |

**Used by:** graph (from `security_node` and `output_sanitization_node`). **Depends on:** `ViolationType`.

### `app/agent/nodes/intent_classifier_node.py` (172 lines)

**Purpose:** Picks the route with a small LLM (JSON output), then applies the scope policy.

| Lines | Name | What it does |
|---|---|---|
| 52-53 | `logger`, `settings` | Settings read at import. |
| 56-63 | `_parse_classifier_response(raw)` | Strips a Markdown ``` fence (and leading `json`), then `json.loads`. |
| 66-71 | `_guarded_question(state)` | Text of the last `HumanMessage` (the guard-sanitised version, never raw `user_input`). |
| 74-81 | `_classification_update(parsed, question)` | `apply_scope_policy`, then returns `route` (default `balance_executor`), `is_answerable` (default True), `suggested_chart` (default `none`). |
| 84-93 | `_get_classifier_client()` | `LLMFactory.create_client(CLASSIFIER_LLM_PROVIDER, CLASSIFIER_LLM_MODEL, CLASSIFIER_LLM_API_KEY, temperature=0.0, timeout=PRIMARY_LLM_TIMEOUT, max_retries=LLM_MAX_RETRIES)`. Defaults: provider `openrouter`, model `gpt-4o-mini` (`app/config.py:103-105`). |
| 96-133 | `intent_classifier_node(state, config)` | Sync. Empty question -> `{}`. Messages = `[SystemMessage(get_classifier_prompt()), {"role":"user","content": question}]`; invoke; parse; log route; return update. Any exception -> `balance_executor`, answerable, chart none (127-133). |
| 136-172 | `async_intent_classifier_node` | Same, with `asyncio.wait_for(..., PRIMARY_LLM_TIMEOUT)` (150-153). |

**Used by:** graph (`RunnableLambda`), `tests/test_graph_async_sync.py`.
**Depends on:** `app/agent/scope_policy.py`, `app/prompts/agent_prompts.py` (`get_classifier_prompt`), `app.llm.factory.LLMFactory`, `app.config`.
Note: the classifier does **not** use `LLMService`, so it has no secondary-provider failover or circuit breaker; its failure mode is the balance-executor fallback.

### `app/agent/nodes/scope_guard_node.py` (185 lines)

**Purpose:** Canned, zero-cost explanation for questions needing data the system does not hold.

| Lines | Name | What it does |
|---|---|---|
| 39-162 | `guess_scope_context(user_input)` | Lower-case substring keyword checks in priority order, returns `(category, additional_data)`. |
| 43-62 | | Credit Risk (risk, delinquency, schedule, repayment, npl, overdue, default, missed, payment, arrears, past due, non-performing, installment, emi). |
| 64-80 | | Transactions (transaction, withdrawal, transfer, statement, ledger, mini-statement, rtgs, ips, cheque, clearance, remittance). |
| 82-96 | | Pricing (rate, interest rate, pricing, slab, premium, penalty, fee, charge, yield). |
| 98-113 | | Collateral (collateral, valuation, pledge, auction, security, mortgage, guarantor, land, property, vehicle). |
| 115-119 | | KYC (kyc, document, identity, citizenship, passport, pan, verification). |
| 121-135 | | AML (aml, laundering, suspicious, str, ctr, pep, watchlist, sanction, structuring). |
| 137-157 | | Customer Analytics (customer, member, depositor, borrower, client, holder, who, person, individual, name, profile, address, phone, contact, demographics). |
| 159-160 | | Branch Operations (service center, manager, teller). |
| 162 | | `UNMATCHED_CATEGORY` ("Unmatched"). |
| 165-185 | `scope_guard_node(state)` | Uses raw `user_input` (170), renders `get_scope_guard_response`, appends `AIMessage`, sets `final_output`. |

**Used by:** graph; `app/agent/scope_policy.py` uses `guess_scope_context`.
**Depends on:** `app/prompts/scope_guard_response.py`.

### `app/agent/nodes/conversational_node.py` (79 lines)

**Purpose:** Small-talk fast path. No LLM, no tools.

| Lines | Name | What it does |
|---|---|---|
| 43 | `THANKS_WORDS` | thank, thx, appreciate. |
| 44-52 | `CAPABILITY_PHRASES` | "what can you", "help me with", "how can you help", ... "capabilit". |
| 53 | `IDENTITY_PHRASES` | "who are you", "what are you", "your name". |
| 56-79 | `conversational_node(state)` | Checks in order: thanks -> `CONVERSATIONAL_THANK_YOU`; capability -> `build_capabilities_reply(get_metric_catalog().names)`; identity -> `CONVERSATIONAL_IDENTITY`; greeting regex `^(hi|hello|hey|greetings|good morning|good afternoon|good evening)\b` (66-69) -> `CONVERSATIONAL_GREETING`; else `CONVERSATION_DENIAL`. Appends `AIMessage`, sets `final_output`. |

**Used by:** graph. **Depends on:** `app/prompts/conversational_prompts.py`, `app.metric_definitions.get_metric_catalog`.

### Data executor nodes (7 files, same shape)

Each file defines a tuple of tools, a `_prepare_*_call(state)` that calls
`prepare_executor_call(state, <prompt>(), <TOOLS>)`, and sync + async entry points that call
`run_executor` / `arun_executor`. The node only returns the LLM reply (possibly with tool calls);
it never runs tools.

#### `app/agent/nodes/balance_executor_node.py` (88 lines)

| Lines | Name | What it does |
|---|---|---|
| 60-69 | `BALANCE_TOOLS` | `get_account_balance`, `get_head_breakdown`, `get_metric_totals` (summary_tools); `get_account_info`, `get_balance_trend`, `get_date_info`, `get_total_balance` (copomis_tools); `generate_analytical_chart` (analytics_tools). |
| 72-74 | `_prepare_balance_call` | `get_balance_prompt()` + `BALANCE_TOOLS`. |
| 77-81 | `balance_executor_node` | Sync. |
| 84-88 | `async_balance_executor_node` | Async. |

#### `app/agent/nodes/ratio_executor_node.py` (78 lines)

| Lines | Name | What it does |
|---|---|---|
| 55-61 | `RATIO_TOOLS` | `get_ratio_series`, `get_ratios`, `get_date_info`, `get_ratio_snapshot`, `generate_analytical_chart`. |
| 64-66 | `_prepare_ratio_call` | `get_ratio_prompt()`. |
| 69-71 | `ratio_executor_node` | Sync. |
| 74-78 | `async_ratio_executor_node` | Async. |

#### `app/agent/nodes/trend_executor_node.py` (85 lines)

| Lines | Name | What it does |
|---|---|---|
| 59-68 | `TREND_TOOLS` | `get_largest_changes`, `get_metric_series`, `get_metric_totals`, `get_ratio_series`, `get_account_info`, `get_balance_trend`, `get_date_info`, `generate_analytical_chart`. |
| 71-73 | `_prepare_trend_call` | `get_trend_prompt()`. |
| 76-78 | `trend_executor_node` | Sync. |
| 81-85 | `async_trend_executor_node` | Async. |

#### `app/agent/nodes/anomaly_executor_node.py` (87 lines)

| Lines | Name | What it does |
|---|---|---|
| 59-68 | `ANOMALY_TOOLS` | `get_anomaly_summary`, `get_largest_changes`, `get_metric_series`, `get_account_info`, `get_anomalies`, `get_balance_trend`, `get_date_info`, `generate_analytical_chart`. |
| 71-73 | `_prepare_anomaly_call` | `get_anomaly_prompt()`. |
| 76-80 | `anomaly_executor_node` | Sync. |
| 83-87 | `async_anomaly_executor_node` | Async. |

#### `app/agent/nodes/comparison_executor_node.py` (89 lines)

| Lines | Name | What it does |
|---|---|---|
| 60-70 | `COMPARISON_TOOLS` | `get_account_balance`, `get_head_breakdown`, `get_metric_series`, `get_metric_totals`, `get_ratios`, `get_account_info`, `get_cagr`, `get_date_info`, `generate_analytical_chart`. |
| 73-75 | `_prepare_comparison_call` | `get_comparison_prompt()`. |
| 78-82 | `comparison_executor_node` | Sync. |
| 85-89 | `async_comparison_executor_node` | Async. |

#### `app/agent/nodes/report_orchestrator_node.py` (95 lines)

| Lines | Name | What it does |
|---|---|---|
| 63-71 | `REPORT_TOOLS` | `get_head_breakdown`, `get_metric_series`, `get_metric_totals`, `get_ratios`, `get_date_info`, `get_total_balance`, `generate_analytical_chart`. |
| 74-81 | `_prepare_report_call` | `get_report_orchestrator_prompt()`, and `primary_timeout=REPORT_LLM_TIMEOUT` (45 s, `app/config.py:199`) instead of `PRIMARY_LLM_TIMEOUT` (15 s). |
| 84-88 | `report_orchestrator_node` | Sync. |
| 91-95 | `async_report_orchestrator_node` | Async. |

#### `app/agent/nodes/validation_executor_node.py` (83 lines)

| Lines | Name | What it does |
|---|---|---|
| 57-64 | `VALIDATION_TOOLS` | `check_data_coverage`, `check_reconciliation`, `get_head_breakdown`, `get_metric_totals`, `get_account_info`, `get_date_info` (no chart tool). |
| 67-69 | `_prepare_validation_call` | `get_validation_prompt()`. |
| 72-76 | `validation_executor_node` | Sync. |
| 79-83 | `async_validation_executor_node` | Async. |

**Used by (all 7):** `app/agent/graph.py` (registered as `RunnableLambda`).
**Depend on:** `app/agent/executor_call.py`, the matching prompt module, `app.tools.summary_tools`, `app.tools.copomis_tools`, `app.tools.analytics_tools`.

### `app/agent/nodes/date_resolver_node.py` (74 lines)

**Purpose:** BS/AD date conversion specialist. Unlike the other executors it does **not** use
`executor_call.py`: no date hint, no forced tool call.

| Lines | Name | What it does |
|---|---|---|
| 47 | `logger` | Defined but never used. |
| 50-58 | `_prepare_date_resolver_call(state)` | `prune_messages(..., 2)`; system prompt = `get_date_resolver_prompt() + format_branch_context(...)`; `LLMService()`; binds only `get_date_info`. |
| 61-65 | `date_resolver_node` | Sync invoke; returns `{"messages": [response]}`. |
| 68-74 | `async_date_resolver_node` | Async. |

**Used by:** graph. **Depends on:** `app/agent/utils.py`, `app.llm.service.LLMService`, `app/prompts/date_resolver_prompt.py`, `app.tools.copomis_tools.get_date_info`.
Note: its docstring (lines 16-17) says a reply without tool calls goes to `response_tagger_node`; the actual edge (`graph.py:192-211`) sends it to an executor (in practice always balance). See section 5.

### `app/agent/nodes/tool_execution_node.py` (145 lines)

**Purpose:** Runs the tool calls of the last AI message, with branch context, per-question call cap
and result size limits.

| Lines | Name | What it does |
|---|---|---|
| 45 | `logger` | |
| 47 | `NOT_RUN_PREFIX = "NOT RUN:"` | Marks calls refused by the per-question cap (also used by `grounding.py`). |
| 48-51 | `NOT_RUN_MESSAGE` | "the limit of {limit} tool calls for this question was reached. Answer with the data already retrieved ...". |
| 52-54 | `UNKNOWN_TOOL_MESSAGE` | "Execution Error: there is no tool named '{name}'...". |
| 57-65 | `calls_run_this_turn(messages)` | Counts `ToolMessage`s since the latest `HumanMessage` that do not start with `NOT RUN:`. |
| 68-145 | `tool_execution_node(state)` | Main loop. |
| 82 | | `tool_map = {t.name: t for t in all_tools}` (ALL registered tools, not just the executor's bound ones). |
| 84 | | `calls_left = MAX_TOOL_CALLS_PER_TURN (5) - calls_run_this_turn`. |
| 87-88 | | `tool_config = {"configurable": {"user_context": user_context}}` - branch enforcement happens inside each tool. |
| 95-105 | | Unknown tool -> `Execution Error` `ToolMessage` (every call must get an answer or the provider rejects the next request). |
| 106-117 | | Cap reached -> `NOT RUN` `ToolMessage`. |
| 118-131 | | `tool.invoke(args, config=tool_config)`; result `str()`-ed and passed through `limit_tool_output`. |
| 132-143 | | Exception -> logged; `ToolMessage("Execution Error: <exception text>")` goes to the LLM (not the user). |

**Used by:** graph; `app/agent/grounding.py` (`NOT_RUN_PREFIX`); `app/api/main.py:112,351` streams a `tool_start` event for its messages.
**Depends on:** `app.tools.all_tools`, `app/agent/tool_output.py`, `app.config`.

### `app/agent/nodes/result_validator_node.py` (131 lines)

**Purpose:** Checks the latest batch of tool results, updates the retry and round counters.

| Lines | Name | What it does |
|---|---|---|
| 38 | `MAX_RETRIES` | `MAX_TOOL_RETRIES`, read at import. |
| 41-131 | `result_validator_node(state)` | |
| 50-51 | | No messages -> returns current `tool_retries`. |
| 56-64 | | Collects the trailing run of `ToolMessage`s; none -> `{}`. |
| 69-108 | | For each: JSON dict with `"error"` -> error (75-78); non-empty list -> not empty, and any `*pct*` field with abs value > 500 logs a warning (81-96); non-empty dict -> not empty (98-99); non-JSON text containing `Error`/`ERROR` -> error, else not empty (101-108). |
| 110-118 | | Notes (empty result, errors, warnings) are only **logged**. |
| 122 | | `total_tool_calls + 1` always (one per *round*, not per call). |
| 125-129 | | Error or all-empty, and `tool_retries < MAX_RETRIES` -> also `tool_retries + 1`. |

**Used by:** graph (followed by `route_from_validator`). **Depends on:** `app.config`, `ConsoleLogger`.

### `app/agent/nodes/grounding_check_node.py` (61 lines)

**Purpose:** Last independent check that an executor's text answer is backed by data fetched for
this question.

| Lines | Name | What it does |
|---|---|---|
| 35-36 | `GROUNDED_NEXT`, `UNGROUNDED_NEXT` | `response_tagger_node` / `graceful_fallback_node`. |
| 39-56 | `grounding_check_node(state)` | No evidence -> warning, `answer_grounded=False`, `unverified_figures=[]`. Else compute `unverified_figures(answer, messages)`; log the count (never the answer); `answer_grounded=True`. |
| 59-61 | `route_from_grounding(state)` | Edge function used at `graph.py:312`. |

**Used by:** graph; `tests/test_grounding.py`. **Depends on:** `app/agent/grounding.py`.

### `app/agent/nodes/graceful_fallback_node.py` (55 lines)

**Purpose:** Fixed apology when the turn ends without a usable answer.

| Lines | Name | What it does |
|---|---|---|
| 35 | `logger` | Defined, unused. |
| 38-40 | `TECHNICAL_ISSUE_REPLY` | "I'm sorry, I encountered a technical issue while fetching that data. Please try again." |
| 41-44 | `NO_DATA_REPLY` | "I could not find data in the database for that question, so I will not guess an answer...". |
| 47-55 | `graceful_fallback_node(state)` | `answer_grounded is False` or `found_no_data(messages)` -> `NO_DATA_REPLY`; else `TECHNICAL_ISSUE_REPLY`. Writes `final_output` only (no `AIMessage`). |

**Reached from:** `route_from_validator` (retry budget), `check_executor_tools` (total budget), `route_from_grounding` (ungrounded).
**Depends on:** `app/agent/grounding.py` (`found_no_data`).

### `app/agent/nodes/response_tagger_node.py` (73 lines)

**Purpose:** Derives `query_tag` (category, response type, chart hint) from `route`.

| Lines | Name | What it does |
|---|---|---|
| 28-47 | `ROUTE_TO_TAG` | balance -> "Balance & Position"/"KPI"; trend -> "Trend Analysis"/"Time series + narrative"; comparison -> "Comparison"/"KPI + variance"; ratio -> "Ratio Analytics"/"KPI + trend"; anomaly -> "Anomaly & Exception"/"Exception table + narrative"; validation -> "Data Quality"/"Exception table + narrative"; report -> "Management & Reporting"/"Narrative + KPI table"; conversational -> "General"/"Narrative"; scope_guard -> "Out of Scope"/"Explanation". No entry for `date_resolver` (gets "Unknown"). |
| 50-73 | `response_tagger_node(state)` | Writes `query_tag`, `category`, `suggested_chart`; logs the tag. |

**Used by:** graph. Nothing outside the agent reads `query_tag` today (the API streams only `final_output`).

### `app/agent/nodes/output_sanitization_node.py` (79 lines)

**Purpose:** Output guard on the final text.

| Lines | Name | What it does |
|---|---|---|
| 43-79 | `output_sanitization_node(state)` | Finds last `AIMessage` (54-58) and last human prompt (64-68). For non-empty string content: `OutputValidator().sanitizeOutput(text, prompt=...)` (71-73), replaces content in place, `final_output = clean_text`. `ValueError` -> `security_violation = OUTPUT_VIOLATION` (76-77). No messages/AI message -> `final_output = ""`. |

**Used by:** graph; `scripts/test_sec.py`. **Depends on:** `app.validator.llm_output_validator.OutputValidator`, `ViolationType`.
`app/api/main.py:114-116`: only `output_sanitization_node`, `graceful_fallback_node` and `security_fallback_node` outputs are streamed to the user.

### `app/agent/nodes/persist_conversation_node.py` (152 lines)

**Purpose:** Writes one audit/usage record per turn. Failures never reach the user.

| Lines | Name | What it does |
|---|---|---|
| 62 | `BLOCKED_MESSAGE_PLACEHOLDER` | "[withheld: blocked by input security policy]". |
| 63 | `MILLISECONDS_PER_SECOND` | 1000. |
| 65 | `PersistNode` | Type alias of the node callable. |
| 68-72 | `_last_human_text` | Last human message text. |
| 75-81 | `_resolve_status` | `SECURITY_BLOCKED` if violation; `ERROR` if `tool_retries >= MAX_TOOL_RETRIES`; else `OK`. |
| 84-88 | `_resolve_user_message` | Input-blocked turn -> placeholder (raw text never stored); else last human text (the guard-sanitised one). |
| 91-93 | `_is_input_violation` | Inferred from empty `route` (classifier never ran). |
| 96-119 | `create_persist_conversation_node(repository, cost_calculator, logger=None)` | Factory returning the closure (107-117). `repository is None` -> no logging. Catches `ConversationLogWriteError` and any `Exception`. |
| 122-152 | `_build_record(state, config, cost_calculator)` | `user_context` from state or config; `cost_calculator.calculate(collector.calls)`; latency from `turn_started_at`; returns `ConversationTurnRecord` (conversation id, client id, user id, name, message, response=`final_output`, route, status, created_at, latency_ms, input/output tokens, cost_usd, models_used, llm_calls, pricing_version). |

**Used by:** graph; `tests/test_conversation_log.py`.
**Depends on:** `app/agent/config_keys.py`, `app.models.conversation_turn`, `app.repositories.conversation_repository`, `app.usage.pricing.CostCalculator`, `app.logger`.

### `app/agent/nodes/save_memory_node.py` (57 lines)

**Purpose:** Last node; saves history back to Redis.

| Lines | Name | What it does |
|---|---|---|
| 37-49 | `save_memory_node(state, config)` | No `thread_id` -> warning, nothing saved. If `security_violation` or `answer_grounded is False`, drops the current turn (45-46). `RedisShortTermMemory().save(thread_id, messages)`. |
| 52-57 | `messages_before_current_turn(messages)` | Everything before the latest `HumanMessage`. |

**Used by:** graph; `tests/test_memory_isolation.py`. **Depends on:** `RedisShortTermMemory`.
(Outside this layer: `RedisShortTermMemory.save` in `app/memory/redis_memory.py` keeps only human messages and AI messages *without* tool calls, i.e. tool payloads are never stored.)

### `app/prompts/agent_prompts.py` (67 lines)

**Purpose:** Compatibility re-exports (classifier prompt, conversational texts, schema blocks) plus an unused `MAIN_AGENT_PROMPT`.

| Lines | Name | What it does |
|---|---|---|
| 24-36 | imports | Re-exported names. |
| 38-49 | `__all__` | Keeps linters from deleting re-exports. |
| 51-67 | `MAIN_AGENT_PROMPT` | Generic analyst prompt. **Not used anywhere** (dead code). Mentions tool names `get_metric_snapshot` and `generate_analytics_chart` (the real chart tool is `generate_analytical_chart`). |

**Used by:** `intent_classifier_node.py:50` (imports `get_classifier_prompt`).

### `app/prompts/classifier_prompt.py` (83 lines)

**Purpose:** Classifier system prompt. See section 4.

| Lines | Name | What it does |
|---|---|---|
| 24-78 | `_CLASSIFIER_TEMPLATE` | Template (braces doubled for `str.format`). |
| 81-83 | `get_classifier_prompt()` | Formats with `current_date = get_dynamic_anchor_date()` (latest date in the DB, or today). |

**Depends on:** `app.services.copomis_data_service.get_dynamic_anchor_date`.

### `app/prompts/schema_context.py` (96 lines)

**Purpose:** Shared prompt blocks embedded in executor prompts.

| Lines | Name | What it does |
|---|---|---|
| 28 | `ACCOUNT_GROUPS` | Group codes 10-160 for `get_head_breakdown`. |
| 29 | `FETCHING_RULE` | Fetch only named metrics; never rebuild totals. |
| 32-34 | `_metric_lines` | One line per metric of a kind. |
| 37-47 | `build_supported_metrics(catalog)` | Builds the SUPPORTED METRICS block from `config/metrics.yaml` (stock/flow lists, groups, meaning of "balance", fetching rule). |
| 50 | `SUPPORTED_METRICS` | Built **once at import**; a broken metrics file stops the service. |
| 52-58 | `STOCK_VS_FLOW_RULES` | Stock vs flow; FYTD/month-to-date/YoY meanings; "never do math yourself". |
| 60-67 | `NEPAL_CALENDAR_RULES` | BS month numbers, fiscal year Shrawan-Ashadh, always use `get_date_info`, month-end via `is_month_end_bs`, fiscal year end via `is_fiscal_year_end`. |
| 70-73 | `CONTEXT_HANDLING_RULES` | Latest message is primary; only used in unused `MAIN_AGENT_PROMPT`. |
| 75-79 | `BRANCH_CONTEXT_RULES` | Branch access rules. |
| 82-96 | `EXECUTOR_BASE_RULES` | f-string; formatting rules, "every date and figure must appear in tool results", anti-corruption number copying, embeds `BRANCH_CONTEXT_RULES`. |

**Depends on:** `app.metric_definitions`.

### Executor prompt files

| File (lines) | Function (lines) | Blocks embedded |
|---|---|---|
| `app/prompts/balance_prompt.py` (55) | `get_balance_prompt` 31-55 | SUPPORTED_METRICS, STOCK_VS_FLOW_RULES, NEPAL_CALENDAR_RULES, EXECUTOR_BASE_RULES |
| `app/prompts/ratio_prompt.py` (47) | `get_ratio_prompt` 26-47 | NEPAL_CALENDAR_RULES, EXECUTOR_BASE_RULES |
| `app/prompts/trend_prompt.py` (58) | `get_trend_prompt` 32-58 | SUPPORTED_METRICS, STOCK_VS_FLOW_RULES, NEPAL_CALENDAR_RULES, EXECUTOR_BASE_RULES |
| `app/prompts/anomaly_prompt.py` (50) | `get_anomaly_prompt` 26-50 | SUPPORTED_METRICS, NEPAL_CALENDAR_RULES, EXECUTOR_BASE_RULES |
| `app/prompts/comparison_prompt.py` (58) | `get_comparison_prompt` 31-58 | SUPPORTED_METRICS, STOCK_VS_FLOW_RULES, NEPAL_CALENDAR_RULES, EXECUTOR_BASE_RULES |
| `app/prompts/report_orchestrator_prompt.py` (47) | `get_report_orchestrator_prompt` 26-47 | SUPPORTED_METRICS, NEPAL_CALENDAR_RULES, EXECUTOR_BASE_RULES |
| `app/prompts/validation_prompt.py` (47) | `get_validation_prompt` 26-47 | NEPAL_CALENDAR_RULES, EXECUTOR_BASE_RULES |
| `app/prompts/date_resolver_prompt.py` (34) | `get_date_resolver_prompt` 22-34 | NEPAL_CALENDAR_RULES only |

Each function is called on every executor step and injects `get_dynamic_anchor_date()` ("Today is ...") and `get_data_range_note()` ("Data exists only from X to Y (AD). Never query dates outside this range...") from `app/services/copomis_data_service.py:825-843`.

### `app/prompts/conversational_prompts.py` (37 lines)

| Lines | Name | What it does |
|---|---|---|
| 15 | `CONVERSATIONAL_THANK_YOU` | |
| 16 | `CONVERSATIONAL_IDENTITY` | "I am the COPOMIS Analytical Agent ...". |
| 17-19 | `CONVERSATIONAL_GREETING` | |
| 20-29 | `CAPABILITIES_TEMPLATE` | Capability list with `{metrics}` placeholder. |
| 32-34 | `build_capabilities_reply(metric_names)` | Formats the template with the metric names. |
| 37 | `CONVERSATION_DENIAL` | Refuses general chat. |

**Used by:** `conversational_node.py`, re-exported by `agent_prompts.py`.

### `app/prompts/scope_guard_response.py` (70 lines)

| Lines | Name | What it does |
|---|---|---|
| 21 | `UNMATCHED_CATEGORY = "Unmatched"` | |
| 23-29 | `SUGGESTED_QUESTIONS` | Five example answerable questions. |
| 31-41 | `OUT_OF_SCOPE_RESPONSE` | "This question appears to involve **{category}** ... ({additional_data}) ... contact your IT department". |
| 43-53 | `UNMATCHED_RESPONSE` | "I could not match that question ... try naming the figure". |
| 56-58 | `_suggestion_lines` | Markdown bullet list. |
| 62-70 | `get_scope_guard_response(category, additional_data)` | Picks template; `str.format` (inputs are constants from `guess_scope_context`, never LLM text). |

**Used by:** `scope_guard_node.py`, `scope_policy.py`.

---

## 3. How each feature is implemented

### 3.1 Full lifecycle of one chat turn

1. **API builds the config.** `app/api/main.py:330-338` calls `build_turn_config(...)`
   (`app/agent/turn_config.py:39-75`) with the authenticated user's id, name, allowed branches,
   client id, `all_branches`, the conversation id and a fresh `UsageCallbackHandler`. Then
   `graph.astream({"user_input": req.message}, config=config, stream_mode="updates")`
   (`app/api/main.py:343-345`). The initial state only has `user_input`; all counters start at 0
   for each turn (state is not checkpointed between turns; memory is Redis).
2. **`load_memory_node`** (`app/agent/nodes/load_memory_node.py:41-80`): loads Redis history for
   `thread_id`, appends `HumanMessage(user_input)`, copies `user_context` into the state.
3. **`security_node`** (`app/agent/nodes/security_node.py:42-63`): LLM Guard scans the last human
   message and replaces it with the sanitised text. Violation -> `check_security`
   (`graph.py:112-114`) -> `security_fallback_node`.
4. **`intent_classifier_node`** (`intent_classifier_node.py:96-172`): small LLM returns JSON
   `{route, is_answerable, suggested_chart}`; scope policy may correct `scope_guard`.
5. **`route_query`** (`graph.py:117-139`) picks the next node.
6. **Executor step** (e.g. `balance_executor_node.py:77-88` -> `executor_call.py:52-83`): system
   prompt + branch context + date hint + last 2 turns; tools bound; `tool_choice="required"` until
   data evidence exists. Returns an `AIMessage` (text and/or tool calls).
7. **`check_executor_tools`** (`graph.py:142-154`): tool calls -> `tool_execution_node` (or the
   fallback if the round budget is used up); text -> `grounding_check_node`.
8. **`tool_execution_node`** (`tool_execution_node.py:68-145`) runs the calls with `user_context`;
   **`result_validator_node`** (`result_validator_node.py:41-131`) updates counters;
   **`route_from_validator`** (`graph.py:157-189`) loops back to the same executor (step 6).
9. **`grounding_check_node`** (`grounding_check_node.py:39-56`) -> `route_from_grounding`
   (`:59-61`): grounded -> `response_tagger_node`; else `graceful_fallback_node`.
10. **`response_tagger_node`** (`response_tagger_node.py:50-73`) sets `query_tag`.
11. **`output_sanitization_node`** (`output_sanitization_node.py:43-79`) -> `check_output_security`
    (`graph.py:214-218`).
12. **`persist_conversation_node`** (`persist_conversation_node.py:107-117`) writes the audit row.
13. **`save_memory_node`** (`save_memory_node.py:37-49`) saves to Redis; `END`.
14. The API streams `final_output` only from `output_sanitization_node`, `graceful_fallback_node`
    or `security_fallback_node` (`app/api/main.py:114-116, 360-373`), and a `tool_start` event for
    each `ToolMessage` produced by `tool_execution_node` (`app/api/main.py:351-358`).

If an executor's LLM call fails on both primary and secondary provider, `LLMService` raises; the
graph does not catch it, so the exception reaches `app/api/main.py:375-388`, which logs a failed
turn and streams a generic error. In that case `persist_conversation_node` does not run (the API's
`direct_turn_log.log_failed_turn` writes the record instead).

### 3.2 Intent classification and routing

- **Which LLM:** a separate client from `LLMFactory.create_client` with
  `CLASSIFIER_LLM_PROVIDER` / `CLASSIFIER_LLM_MODEL` / `CLASSIFIER_LLM_API_KEY`
  (`intent_classifier_node.py:84-93`; defaults `openrouter` / `gpt-4o-mini`, `app/config.py:103-105`),
  temperature 0, timeout `PRIMARY_LLM_TIMEOUT` (15 s), retries `LLM_MAX_RETRIES` (2).
- **Input:** the sanitised question (`_guarded_question`, `:66-71`), never raw `user_input`, plus
  `get_classifier_prompt()` (`app/prompts/classifier_prompt.py:81-83`). No conversation history is
  sent, so follow-ups like "and last month?" are classified on their own words.
- **Parsing:** `_parse_classifier_response` (`:56-63`) strips a Markdown fence and parses JSON.
- **Scope policy:** `_classification_update` (`:74-81`) calls `apply_scope_policy`
  (`app/agent/scope_policy.py:73-80`), see 3.10.
- **Fallback:** any exception (timeout, bad JSON, provider error) -> route `balance_executor`,
  `is_answerable=True`, `suggested_chart="none"` (`:127-133`, `:166-172`). Async also wraps in
  `asyncio.wait_for` (`:150-153`).
- **Routes understood by `route_query`** (`graph.py:117-139`):

| `route` value | Node |
|---|---|
| `conversational_node` | `conversational_node` |
| `scope_guard` | `scope_guard_node` |
| `ratio_executor` | `ratio_executor_node` |
| `trend_executor` | `trend_executor_node` |
| `anomaly_executor` | `anomaly_executor_node` |
| `comparison_executor` | `comparison_executor_node` |
| `report_orchestrator` | `report_orchestrator_node` |
| `validation_executor` | `validation_executor_node` |
| `date_resolver` | `date_resolver_node` (not offered by the classifier prompt) |
| `balance_executor` or anything else | `balance_executor_node` |

  `is_answerable` is stored but no node reads it.

### 3.3 Executors: prompt, tools and LLM

All 7 data executors go through `prepare_executor_call` (`app/agent/executor_call.py:52-71`) and use
`LLMService` (primary provider from `PRIMARY_LLM_*`, failover to `SECONDARY_LLM_*`, circuit
breaker; see the LLM part). Timeout: `PRIMARY_LLM_TIMEOUT` 15 s, except report (45 s).

| Executor | Node file:lines | Prompt | Tools bound (lines) |
|---|---|---|---|
| Balance & Position | `balance_executor_node.py:72-88` | `get_balance_prompt` (`balance_prompt.py:31-55`) | `BALANCE_TOOLS` (60-69): get_account_balance, get_head_breakdown, get_metric_totals, get_account_info, get_balance_trend, get_date_info, get_total_balance, generate_analytical_chart |
| Ratio & Health | `ratio_executor_node.py:64-78` | `get_ratio_prompt` (`ratio_prompt.py:26-47`) | `RATIO_TOOLS` (55-61): get_ratio_series, get_ratios, get_date_info, get_ratio_snapshot, generate_analytical_chart |
| Trend & Time-Series | `trend_executor_node.py:71-85` | `get_trend_prompt` (`trend_prompt.py:32-58`) | `TREND_TOOLS` (59-68): get_largest_changes, get_metric_series, get_metric_totals, get_ratio_series, get_account_info, get_balance_trend, get_date_info, generate_analytical_chart |
| Risk & Anomaly | `anomaly_executor_node.py:71-87` | `get_anomaly_prompt` (`anomaly_prompt.py:26-50`) | `ANOMALY_TOOLS` (59-68): get_anomaly_summary, get_largest_changes, get_metric_series, get_account_info, get_anomalies, get_balance_trend, get_date_info, generate_analytical_chart |
| Comparison & Benchmarking | `comparison_executor_node.py:73-89` | `get_comparison_prompt` (`comparison_prompt.py:31-58`) | `COMPARISON_TOOLS` (60-70): get_account_balance, get_head_breakdown, get_metric_series, get_metric_totals, get_ratios, get_account_info, get_cagr, get_date_info, generate_analytical_chart |
| Report orchestrator | `report_orchestrator_node.py:74-95` | `get_report_orchestrator_prompt` (`report_orchestrator_prompt.py:26-47`) | `REPORT_TOOLS` (63-71): get_head_breakdown, get_metric_series, get_metric_totals, get_ratios, get_date_info, get_total_balance, generate_analytical_chart; `REPORT_LLM_TIMEOUT` |
| Data validation | `validation_executor_node.py:67-83` | `get_validation_prompt` (`validation_prompt.py:26-47`) | `VALIDATION_TOOLS` (57-64): check_data_coverage, check_reconciliation, get_head_breakdown, get_metric_totals, get_account_info, get_date_info |
| Date resolver | `date_resolver_node.py:50-74` | `get_date_resolver_prompt` (`date_resolver_prompt.py:22-34`) | only `get_date_info` (57); built directly, not via `executor_call` |

How one executor step is built (`executor_call.py:58-71`):

1. System message = executor prompt + `format_branch_context(user_context)` (`utils.py:70-82`) +
   `format_date_hint(user_input)` (`date_hint.py:90-112`).
2. History = `prune_messages(messages, num_turns=2)` (`utils.py:55-67`): last 2 human turns, then
   older tool results shortened until total <= `MAX_PROMPT_CHARS`.
3. `LLMService.bind_tools(tools)` binds to both primary and secondary clients.
4. Options = `tool_call_options(history)` (`grounding.py:93-95`): `tool_choice="required"` until a
   data tool has run for this question.
5. `run_executor` / `arun_executor` (`:74-83`) invoke and return `{"messages": [reply]}`.

### 3.4 Tool execution, result validation, retries and budgets

There are **three independent limits** (defaults in `app/config.py:185-192`):

| Setting | Default | Where enforced | What it counts | What happens |
|---|---|---|---|---|
| `MAX_TOOL_CALLS_PER_TURN` | 5 | `tool_execution_node.py:84, 106-117` | Individual tool calls that actually ran since the latest question | Extra calls get a `NOT RUN:` `ToolMessage` telling the model to answer with what it has. |
| `MAX_TOTAL_TOOL_CALLS` | 6 | `graph.py:106, 150-152` | `total_tool_calls`, +1 per validator pass = per **round** (`result_validator_node.py:122`) | Executor still gets one more turn after the last round; if that reply again asks for tools -> `graceful_fallback_node`. |
| `MAX_TOOL_RETRIES` | 3 | `graph.py:105, 168-169`; `result_validator_node.py:38, 125-129` | `tool_retries`, +1 per round whose results were errors or all empty | `route_from_validator` sends to `graceful_fallback_node`; audit status `ERROR` (`persist_conversation_node.py:79-80`). |

Tool execution step by step (`tool_execution_node.py:68-145`): build `tool_map` from **all**
registered tools (82); compute `calls_left` (84); create a `RunnableConfig` carrying
`user_context` (87-88) so every tool can check branch access; for each call: unknown name ->
`Execution Error` message; cap reached -> `NOT RUN` message; otherwise invoke, `str()` the result,
pass through `limit_tool_output` (`app/agent/tool_output.py:84-96`, caps 30 rows / 12000 chars,
keeps valid JSON and reports omitted rows); exceptions -> `Execution Error: <text>` to the LLM.

Result validation (`result_validator_node.py:56-131`): see table in section 2. Important: the
notes are only logged; the LLM sees the raw tool messages. Plain-text results containing "Error" or
"ERROR" (this includes tool markers such as `ERROR_NO_DATA_FOUND`) count as failures and consume a
retry.

Size of the prompt over the loop: each new executor step re-prunes the history (`utils.py:34-52`),
replacing oldest tool results with `[An earlier tool result was removed to fit the size limit.]`.

### 3.5 Grounding check (is the answer backed by data?)

Two layers:

1. **Before answering** (`grounding.py:93-95`, used at `executor_call.py:70`): until a data tool
   ran this turn, the executor is called with `tool_choice="required"`, so a compliant model cannot
   answer from memory.
2. **After answering** (`grounding_check_node.py:39-61`): `has_data_evidence` (`grounding.py:74-76`)
   must be true. Evidence = a `ToolMessage` after the latest `HumanMessage`
   (`current_turn`, `:55-60`), whose tool name is a registered data tool (not `get_date_info` or
   `generate_analytical_chart`, `:41-42`), and that was not refused with `NOT RUN:` (`:63-71`). A
   tool reply such as `ERROR_NO_DATA_FOUND` still counts as evidence, so an honest "no data" answer
   is released.
   - No evidence -> `answer_grounded=False` -> `graceful_fallback_node` -> `NO_DATA_REPLY`
     (`graceful_fallback_node.py:53-54`), and `save_memory_node` drops the turn
     (`save_memory_node.py:45-46`).

**Unverified figures** (`grounding.py:116-130`): every figure-like token in the answer
(`_ANSWER_FIGURE`, `:51`: comma-grouped numbers incl. Indian grouping, decimals, or 5+ digits) is
compared with every number in this turn's evidence, rounded to the same number of decimals, also
multiplied by 100 (fraction shown as %) (`_matches`, `:106-113`). Non-matching figures are stored
in `unverified_figures` and only their **count** is logged (`grounding_check_node.py:50-55`). They do
not block the answer (sums/differences computed by the model also show up here). Nothing outside
the agent reads this key today; it is visible in LangSmith traces/state.

`found_no_data` (`grounding.py:79-90`) decides which apology `graceful_fallback_node` uses:
failure markers anywhere -> technical-issue text; otherwise, if every data result was a
"missing data" marker (or there were none) -> no-data text.

### 3.6 Scope guard / out-of-scope handling

- Classifier prompt rule (`classifier_prompt.py:46`): `scope_guard` only for a named person or
  account, lists of individuals, transactions, loan schedules, overdue lists, KYC/AML, rate cards;
  never for institution totals even with "my"/"I" (also line 35 and few-shots 66-73).
- Deterministic correction (`scope_policy.py:63-80`): if the classifier still chose
  `scope_guard` but the question has an institution metric word (41-60), no 6+ digit number
  (38-39, 66-67) and no out-of-scope keyword (`guess_scope_context(...)[0] == "Unmatched"`, 68-69),
  the route becomes `balance_executor`. It only widens what is answered; data reachable is still
  limited by branch-scoped tools.
- `scope_guard_node` (`scope_guard_node.py:165-185`) guesses the category with keywords
  (`:39-162`) and renders `get_scope_guard_response` (`scope_guard_response.py:62-70`): either the
  category-specific text (31-41) or the "could not match" text (43-53), both with 5 suggested
  questions (23-29). No LLM call. Then `response_tagger_node` -> `output_sanitization_node`.

### 3.7 Conversational (small talk) node

`conversational_node.py:56-79`: lower-case raw `user_input`, checks thanks (43), capability phrases
(44-52; reply lists every metric name from `config/metrics.yaml` via
`build_capabilities_reply`, `conversational_prompts.py:32-34`), identity phrases (53), greeting
regex (66-69); anything else routed here gets `CONVERSATION_DENIAL`
(`conversational_prompts.py:37`). No LLM. Output goes through tagging and the output guard.

### 3.8 Security input/output nodes and fallbacks (graph usage)

- Input: `security_node` (`security_node.py:42-63`) -> `check_security` (`graph.py:112-114`).
  Blocked text is never sent to any LLM; it is also not stored in the audit log
  (`persist_conversation_node.py:84-93`) or in memory (`save_memory_node.py:45-46`).
- Output: `output_sanitization_node` (`output_sanitization_node.py:43-79`) -> `check_output_security`
  (`graph.py:214-218`). Only a `ValueError` from `OutputValidator` is treated as a violation; any
  other exception propagates and fails the turn.
- `security_fallback_node` (`security_fallback_node.py:34-47`) returns fixed text per violation
  type and appends an `AIMessage`; then persistence and memory save (memory drops the turn).
- Fail-open/fail-closed behaviour of LLM Guard itself is decided in `app/security/` (other part).

### 3.9 Memory load/save

- Thread id: built in `turn_config.py:56-58` from client id, user id, branch-scope fingerprint and
  conversation id.
- Load: `load_memory_node.py:53-57` (`RedisShortTermMemory().load`); no thread id -> stateless turn.
- Save: `save_memory_node.py:37-49`; skipped without thread id; blocked or ungrounded turns are
  removed (`messages_before_current_turn`, `:52-57`). Redis keeps only human messages and AI
  messages without tool calls, pruned to a window (see `app/memory/redis_memory.py`, other part).
- Executors additionally keep only the last 2 human turns in their prompt (`executor_call.py:40, 69`).
- Long-term memory is not used anywhere in the agent layer.

### 3.10 Conversation persistence, cost and usage

- `build_turn_config` registers the `UsageCallbackHandler` as a LangChain callback
  (`turn_config.py:60`) and also puts it in `configurable` (`:65`). Every LLM call in the run
  (classifier and executors) is recorded by it.
- `persist_conversation_node` (`persist_conversation_node.py:122-152`) asks the `CostCalculator`
  for tokens/cost/models (`:128-129`), computes latency from `turn_started_at` (`:131-145`), resolves
  status (`:75-81`) and writes a `ConversationTurnRecord` through the repository
  (`ConversationLogRepository.add`). The repository and calculator are injected in
  `build_graph` (`graph.py:233-236, 290-293`); a `None` repository disables logging.
- `assistant_response` is `final_output`, i.e. the sanitised answer or the fixed fallback text.

### 3.11 Response tagging

`response_tagger_node.py:50-73` maps `route` via `ROUTE_TO_TAG` (`:28-47`) to category/response
type and adds `suggested_chart`. Runs for executor answers that passed grounding, for scope guard and
for conversational replies; not for fallbacks.

### 3.12 Date hints and Nepali (BS) months in the agent layer

- **Detection** (`date_hint.py:52-87`): BS dates with month names in three word orders, numeric
  dates with year >= 2070, and month+year without day. Month spellings come from
  `app/models/nepali_calendar.py` (e.g. Ashadh/Asar/Ashar all map to month 3).
- **Hint text** (`date_hint.py:90-112`): appended to every data executor's system prompt
  (`executor_call.py:63`). For dates it says: call `get_date_info(date_bs=YYYY-MM-DD)` first, use
  the AD date, never treat a BS date as AD, never say "no data" before converting. For months it
  spells out the exact calls, e.g. `get_date_info(year_bs=2082, month_name_bs='Jestha')`, and says
  the row with `is_month_end_bs` true is the month's last day and `bs_month_to_date` holds what
  came in during the month.
- **Prompt rules** (`schema_context.py:60-67`): BS month numbers, fiscal year Shrawan(4) to
  Ashadh(3), "a month means a BS month unless an English one is named", "compared to last month ->
  change_month", month-by-month -> `granularity 'bs_month'`, never guess month length (29-32 days),
  fiscal year end via `fiscal_year_bs` and `is_fiscal_year_end`.
- `get_date_info` itself is a tool (other part). It never counts as data evidence
  (`grounding.py:41`).
- Note: the hint is built from raw `state["user_input"]`, but only normalised dates and canonical
  month names are emitted, so no raw user text is copied into the system prompt.

### 3.13 Turn config (what goes into the LangGraph config)

`build_turn_config` (`turn_config.py:39-75`) returns:

```
{
  "callbacks": [usage_collector],
  "configurable": {
    "thread_id":       build_thread_id(client_id, user_id, scope_fingerprint(all_branches, branches), conversation_id),
    "conversation_id": conversation_id,
    "turn_started_at": datetime.now(timezone.utc),
    "usage_collector": usage_collector,
    "user_context": {"user_id", "full_name", "allowed_branches", "client_id", "all_branches"},
    **extra_configurable
  }
}
```

`user_context` flows: config -> `load_memory_node` copies it into state (`load_memory_node.py:69-70`)
-> `tool_execution_node` passes it to each tool (`tool_execution_node.py:87-88`) and executors put a
text version in the prompt (`utils.py:70-82`) -> `persist_conversation_node` logs client/user
(`persist_conversation_node.py:127, 137-139`). `LLMService._normalize_config` also looks for an
optional `presenter_callback` in `configurable` (Streamlit token streaming), passed via
`extra_configurable`.

---

## 4. Prompts catalogue

### `app/prompts/classifier_prompt.py` - intent classifier (used by `intent_classifier_node`)

- Output contract: ONLY a JSON object with `route` (one of 9 values), `is_answerable`,
  `suggested_chart` (line, bar, pie, scatter, none) (lines 28-33, 78).
- Today's date injected (line 26) from `get_dynamic_anchor_date()`.
- "WHO IS ASKING": my/our/we/us = the institution (line 35).
- Routing rules per route (lines 37-46). `date_resolver` is not listed.
- Chart rules: none for single KPIs; line for time series; bar for ranking; pie for mix; scatter
  only for anomalies; only when asked or inherently needed (lines 48-54).
- Seven few-shot examples (lines 56-76), including "What is my equity?" -> balance and
  "Who is our highest value depositor" -> scope_guard.

### `app/prompts/schema_context.py` - shared blocks (embedded in executor prompts)

- `SUPPORTED_METRICS` (37-50): exact metric names (from `config/metrics.yaml`) split into STOCK
  (point-in-time, never summed across dates) and FLOW (cumulative since fiscal year start); account
  group codes (28); meaning of plain "balance" (46); fetch only what was asked, never rebuild totals
  (29).
- `STOCK_VS_FLOW_RULES` (52-58): FYTD semantics, `fiscal_year_to_date` / `bs_month_to_date` /
  `this_day`, `change_yoy` vs `change_fytd` must not be confused, never compute YoY/MoM/DoD yourself.
- `NEPAL_CALENDAR_RULES` (60-67): see 3.12.
- `BRANCH_CONTEXT_RULES` (75-79): only authorised branches; branch_code NULL = total of
  authorised branches; `by_branch=true` only for per-branch.
- `EXECUTOR_BASE_RULES` (82-96): YYYY-MM-DD; no SQL/code/tool names/JSON in the answer; say BS or AD;
  no-data -> say so, retry only if input was wrong; every date/figure must appear in tool results;
  CEO-level presentation with bold, ### headers, bullets; **copy numbers exactly, do not add commas**
  (line 93).

### `app/prompts/balance_prompt.py` - balance executor

Job: point-in-time closing balances (line 39). Tool strategy (41-46): plain "balance" -> one
`get_total_balance`; any metric -> one `get_metric_totals` listing every metric; breakdown/mix/top
heads -> `get_head_breakdown`; a non-metric product ("child saving") -> one `get_account_balance`
with `name_contains`, report `total`, never add `part_of` heads; no date -> latest.

### `app/prompts/ratio_prompt.py` - ratio executor

Available ratios and definitions (line 36; `loan_to_deposit` is the CD ratio); NPL,
staff_expense_ratio, interest_income_ratio are not available. Tools (38-41): `get_ratios`,
`get_ratio_series`, `get_ratio_snapshot` (stored 30-day change). Line 42 (numbered "2." by mistake):
add brief context on what the ratio implies for bank health.

### `app/prompts/trend_prompt.py` - trend executor

Tools (42-48): series -> one `get_metric_series` (granularity `bs_month` default, `month` only for
English months, `week` up to 6 months, `day` up to 30 days; summary included); "since/compared to"
-> `get_metric_totals` change fields; biggest jumps -> `get_largest_changes`; ratios over time ->
`get_ratio_series`; one head over time -> `get_account_info` then `get_balance_trend`; never
recompute summaries.

### `app/prompts/anomaly_prompt.py` - anomaly executor

Tools (36-39): general anomalies -> one `get_anomaly_summary` (default STATISTICAL_OUTLIER; use
12M_HIGH/LOW only when asked, because with one year of history most heads show as 12M_HIGH);
specific head -> `get_anomalies`; spikes of a metric -> `get_largest_changes` / `get_metric_series`.
Presentation (41-43): explain meaning, show 30-day average beside current balance.

### `app/prompts/comparison_prompt.py` - comparison executor

Tools/rules (41-49): branches -> one `get_metric_totals` with `by_branch=true`; vs yesterday /
last month / last year / FY start -> one `get_metric_totals` without date, read change fields; two
dates -> one call per date; month-by-month -> `get_metric_series`; branch ratios -> `get_ratios`;
CAGR only for STOCK metrics via `get_cagr` (1-year only), FLOW metrics use `change_yoy` and the
answer must state why there is no CAGR; fiscal-year-vs-previous via the FY-end date from
`get_date_info`; always name the compared dates exactly as given; show deltas in a table/bullets.

### `app/prompts/report_orchestrator_prompt.py` - report executor

Tools (36-40): one `get_metric_totals` with all KPIs; one `get_ratios`; optional
`get_total_balance`, `get_head_breakdown`, `get_metric_series`; synthesise an executive summary with
strengths and concerns. NPL not available.

### `app/prompts/validation_prompt.py` - validation executor

Tools (36-41): `check_reconciliation`, `check_data_coverage`, `get_head_breakdown` for negative
balances, `get_metric_totals` to cross-check; label findings "potential data discrepancies
requiring IT review".

### `app/prompts/date_resolver_prompt.py` - date resolver

Lines 27-33: convert BS<->AD with `get_date_info`, output YYYY-MM-DD, politely refuse financial
questions, plus `NEPAL_CALENDAR_RULES`.

### `app/prompts/conversational_prompts.py` and `app/prompts/scope_guard_response.py`

Not LLM prompts; fixed reply texts (see section 2 tables and 3.6-3.7).

### `app/prompts/agent_prompts.py`

Re-exports plus `MAIN_AGENT_PROMPT` (51-67), which is unused (see section 5).

---

## 5. Gotchas, known limitations, TODOs, dead code

`grep TODO|FIXME|XXX|HACK` over `app/agent` and `app/prompts` finds **nothing**. The items below come from reading the code.

**Routing / graph**

1. **`date_resolver` route is practically unreachable.** The classifier prompt does not list it
   (`classifier_prompt.py:30, 37-46`), so it is reached only if the model invents that route name.
2. **Date resolver's text answer never reaches the user.** When `date_resolver_node` answers
   without tool calls, `route_from_date_resolver` (`graph.py:192-211`) checks substrings of
   `route`; since `route` is `"date_resolver"`, none match and it always goes to
   `balance_executor_node` (lines 199-210 are effectively dead). The balance executor then must call
   a data tool (date tools are not evidence). The node's docstring (`date_resolver_node.py:16-17`)
   wrongly says it goes to `response_tagger_node`.
3. **Date resolver loop has no round budget.** `date_resolver_node` is not in the `executors` list
   (`graph.py:301-309`), so `MAX_TOTAL_TOOL_CALLS` is not checked for it; `NOT RUN` messages do not
   contain "Error" so they do not consume retries. A model that keeps asking for `get_date_info`
   would loop until LangGraph's recursion limit (installed `langgraph` default is 10007, env
   `LANGGRAPH_DEFAULT_RECURSION_LIMIT`; no `recursion_limit` is set in the project).
4. `route_from_validator` line 189 (`response_tagger_node`) is reached only if the last message
   after tool execution is not a `ToolMessage`, which does not happen in the current wiring. If it
   ever did, it would bypass the grounding check.
5. `ROUTE_TO_TAG` has no `date_resolver` entry -> category "Unknown" (`response_tagger_node.py:59`).
6. `MAX_RETRIES` and `MAX_TOTAL_TOOL_CALLS` are read **at import time** (`graph.py:105-106`,
   `result_validator_node.py:38`): changing the settings needs a process restart; tests that patch
   settings must patch these module constants.
7. `build_graph` is annotated `-> StateGraph` but returns a compiled graph (`graph.py:227, 329`).

**Budgets and validation**

8. `total_tool_calls` counts *rounds* (validator passes), not individual calls; the per-call cap is
   `MAX_TOOL_CALLS_PER_TURN`. The names are easy to confuse.
9. `result_validator_node` treats any non-JSON text containing "Error"/"ERROR" as a failure
   (`:101-108`). Tool markers such as `ERROR_NO_DATA_FOUND` therefore consume a retry even though the
   grounding layer treats them as legitimate "no data" answers. Its notes (>500 % changes, empty
   results) are only logged, never shown to the model.
10. Audit status `ERROR` is set only for exhausted retries (`persist_conversation_node.py:79-80`).
    Turns ending in the fallback because of the round budget or the grounding check are logged as
    `OK` with the apology as response.
11. `tool_execution_node` resolves names against **all** registered tools (`:82`), not just the
    ones bound to the current executor. A model can call a real tool that was not offered to it
    (e.g. `get_metric_snapshot`, which `STOCK_VS_FLOW_RULES` mentions) and it will run. Branch access
    is still enforced in the tool.

**Grounding**

12. `unverified_figures` is computed and stored but nothing outside the agent reads it; only the
    count is logged. Figures with 4 or fewer digits and no decimals are never checked
    (`grounding.py:51`).
13. `found_no_data` returns True when there is no evidence at all (empty `any`), so a
    budget/retry fallback with no data tool run says "could not find data" rather than "technical
    issue" unless a failure marker is present.
14. The grounding check applies only to the 7 data executors; scope guard and conversational
    replies are fixed texts and skip it by design.

**Classifier / scope**

15. The classifier gets no conversation history, so follow-up questions are routed on their own
    words.
16. The classifier uses `LLMFactory` directly, not `LLMService`: no secondary-provider failover or
    circuit breaker for classification; it fails soft to the balance executor. The sync path relies
    only on the client timeout.
17. `guess_scope_context` uses plain substring matching (`scope_guard_node.py:39-162`): short
    keywords match inside other words (e.g. "rate" in "generate"/"accurate", "who" in "whole", "pan"
    in "company", "str" in "strong", "name"). This only affects wording of the refusal and, via
    `scope_policy`, can keep a wrongly chosen `scope_guard` (the safe direction): e.g. "deposit
    growth rate" contains "rate" -> Pricing -> no override.
18. `is_answerable` is written but never read (`state.py:48`).

**Prompts**

19. `MAIN_AGENT_PROMPT` (`agent_prompts.py:51-67`) is dead code and names a non-existent tool
    `generate_analytics_chart`. `CONTEXT_HANDLING_RULES` (`schema_context.py:70-73`) is used only
    there, so no live executor prompt contains the "latest message is primary" rule.
20. `STOCK_VS_FLOW_RULES` line 58 tells the model to use `get_metric_snapshot` and fields
    `chg_yoy_abs`/`chg_month_abs`/`chg_day_abs`, while the bullets above it (55-57) and the executor
    prompts use `get_metric_totals` with `change_*` fields, and no executor binds
    `get_metric_snapshot`. This is contradictory guidance; consider aligning it.
21. `ratio_prompt.py:42` is numbered "2." after "3." (cosmetic).
22. Every executor step calls `get_dynamic_anchor_date()` and `get_data_range_note()`
    (database-backed; caching lives in `copomis_data_service`). `SUPPORTED_METRICS` is built once at
    import from `config/metrics.yaml`; metric file changes need a restart.
23. `EXECUTOR_BASE_RULES` is an f-string: any literal `{`/`}` added to it must be doubled
    (`schema_context.py:17-21`). The classifier template is used with `str.format`, same rule.

**Dead / unused items**

24. Unused state keys: `intent`, `subcategory`, `required_metrics`, `time_dimension`, `chart_base64`
    (`state.py:42-50`); `is_answerable`, `query_tag`, `unverified_figures` are written but not
    consumed outside the agent.
25. Unused loggers: `date_resolver_node.py:47`, `graceful_fallback_node.py:35`.
26. `load_memory_node.py:45,49` and `save_memory_node.py:39` use string literals instead of
    `config_keys` constants.
27. Layering: `app/agent/grounding.py:36` imports from a node module (`NOT_RUN_PREFIX`) and
    `app/agent/scope_policy.py:30` imports `guess_scope_context` from `scope_guard_node`; policy
    modules depending on node modules is a mild layering smell (no cycle today).

**Behaviour to be careful about**

28. `security_node` and `output_sanitization_node` **mutate** message objects in place
    (`security_node.py:58`, `output_sanitization_node.py:74`) instead of returning new messages.
29. `graceful_fallback_node` does not append an `AIMessage`, so the stored memory for a
    retry-exhausted turn contains the question without an answer.
30. LLM provider exceptions in executors are not caught inside the graph; the API handles them
    (`app/api/main.py:375-388`) and the in-graph persist node does not run for that turn.
31. `extra_configurable` in `build_turn_config` can override `user_context`/`thread_id`; never feed
    it user-controlled data.

---

## 6. "How do I..." recipes

### Add a new data executor / route

1. Write the prompt: `app/prompts/<name>_prompt.py` with `get_<name>_prompt()` following
   `balance_prompt.py:31-55` (anchor date, range note, job, numbered tool strategy, shared blocks
   from `schema_context.py`, always end with `EXECUTOR_BASE_RULES` so branch and number rules are
   included).
2. Write the node: copy `app/agent/nodes/ratio_executor_node.py` (smallest), define a
   `<NAME>_TOOLS` tuple from `app.tools.*`, `_prepare_<name>_call` calling `prepare_executor_call`,
   sync and async entry points.
3. Register in `app/agent/graph.py`: import (43-97 region), `add_node` with
   `RunnableLambda(sync, afunc=async)` (like 250-281), add the node name to the `executors` list
   (301-309) so it gets `check_executor_tools` and grounding, add a branch in `route_query`
   (117-139) and in `route_from_validator` (173-188) (and optionally `route_from_date_resolver`).
4. Classifier: add the route name to the list and a routing rule (and a few-shot example) in
   `app/prompts/classifier_prompt.py:30, 37-46, 56-76`.
5. Tagging: add an entry to `ROUTE_TO_TAG` (`response_tagger_node.py:28-47`).
6. Grounding: if a new tool returns no figures, add it to `NON_EVIDENCE_TOOLS` (`grounding.py:41`);
   if it returns a new "nothing found" marker, add it to `MISSING_DATA_MARKERS` (`:45`).
7. Tests: extend `tests/test_graph_async_sync.py` and `tests/test_grounding.py`.

### Give an executor an extra tool

Add the tool to its tuple (e.g. `BALANCE_TOOLS`, `balance_executor_node.py:60-69`), make sure it is
in `app.tools.all_tools` (otherwise `tool_execution_node` answers "no tool named ..."), it reads
`user_context` from its `config` for branch checks, and describe when to use it in the executor
prompt.

### Change a prompt

Edit the matching `app/prompts/*_prompt.py`. Shared rules go in `app/prompts/schema_context.py`
(they affect several executors; see the table in section 2). Remember the f-string brace rule.
Prompt text is behaviour: re-run the evaluation scripts (e.g. `scripts/run_50_questions_trace.py`)
after changes. Metric names/descriptions in prompts come from `config/metrics.yaml`, not from the
prompt files.

### Change tool-call budgets and size limits

Set environment variables / `.env` (read by `app/config.py:185-201`): `MAX_TOOL_CALLS_PER_TURN`
(per-question executed calls), `MAX_TOTAL_TOOL_CALLS` (rounds), `MAX_TOOL_RETRIES` (failed
rounds), `MAX_TOOL_RESULT_ROWS`, `MAX_TOOL_RESULT_CHARS`, `MAX_PROMPT_CHARS`, `PRIMARY_LLM_TIMEOUT`,
`REPORT_LLM_TIMEOUT`. Restart the process (several are read at import). The number of history turns
an executor sees is the code constant `HISTORY_TURNS` (`executor_call.py:40`).

### Change which model classifies / answers

Classifier: `CLASSIFIER_LLM_PROVIDER`, `CLASSIFIER_LLM_MODEL`, `CLASSIFIER_LLM_API_KEY`
(`app/config.py:103-105`). Executors: `PRIMARY_LLM_*` and `SECONDARY_LLM_*` (`app/config.py:85-95`),
used by `LLMService`. No code change is needed in the agent layer.

### Change the fallback / refusal texts

`graceful_fallback_node.py:38-44`, `security_fallback_node.py:40-45`,
`conversational_prompts.py:15-37`, `scope_guard_response.py:23-53`.

### Add an out-of-scope category or an institution metric word

Keywords: `guess_scope_context` (`scope_guard_node.py:39-162`). Institution words that override a
wrong `scope_guard`: `INSTITUTION_METRIC_TERMS` (`scope_policy.py:41-60`). Add a test in
`tests/test_scope_policy.py`.

### Support a new Nepali month spelling or date format

Month spellings live in `app/models/nepali_calendar.py` (`BS_MONTHS`); `date_hint.py` picks them up
automatically. New date word orders: add a pattern to `_NAMED_DATES` (`date_hint.py:29-36`) and a
case to `tests/test_date_hint.py`.

### Inspect what happened in a turn

The state after the run contains `route`, `tool_retries`, `total_tool_calls`, `answer_grounded`,
`unverified_figures`, `query_tag`; with LangSmith tracing (`LANGCHAIN_TRACING_V2`) every node and
LLM call is visible. The audit table row (written by `persist_conversation_node`) has route, status,
latency, tokens and cost.
