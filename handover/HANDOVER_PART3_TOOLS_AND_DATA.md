# Handover Part 3: Data tools, data services, metrics and tenancy

> **Part 3 of the INFINITY AI handover.** Start with [HANDOVER.md](HANDOVER.md) for the overview, the feature map
> and the list of risks. Line numbers refer to git commit `9c987d9` (2026-12-08); if the code has changed since,
> search for the function or class name shown next to the line number.

Scope of this part: `app/tools/**`, `app/services/**`, `app/tenancy/**`, `app/plotting/**`,
`app/metric_definitions/**`, `config/metrics.yaml`, `app/models/nepali_calendar.py`,
`app/models/tags.py`. Other files are mentioned only to show how these are used.
All line numbers were read from the files as they are in the working tree (branch `main`, after
commit `9c987d9`).

---

## 1. Plain-language overview

### 1.1 How the agent gets numbers out of the database

The LLM never writes SQL. It can only call fixed **LangChain tools**. Each tool calls one method of
one **repository class** (`CopomisDataService`). That method builds a fixed, parameterised
`SELECT` against pre-built **SQL Server views**. The views read the star-schema tables the ETL fills.

```
User question
  -> classifier / executor node (app/agent/nodes/*_executor_node.py) binds a tuple of tools
  -> LLM emits a tool call (name + JSON args)
  -> tool_execution_node (app/agent/nodes/tool_execution_node.py:68-140)
       looks the name up in app.tools.all_tools (app/tools/__init__.py:32)
       invokes it with RunnableConfig {"configurable": {"user_context": ...}}  (line 86-88, 121)
  -> tool function (app/tools/copomis_tools.py or app/tools/summary_tools.py)
       1. reads user_context from the config, refuses if absent        (copomis_tools.py:128-146)
       2. picks the client's database via the tenancy resolver          (copomis_tools.py:149-155)
       3. validates/derives the branch filter from UserContext          (copomis_tools.py:158-167)
       4. calls CopomisDataService.<method>(..., branch_code=<filter>)
  -> CopomisDataService (app/services/copomis_data_service.py)
       validates inputs with regexes, builds SELECT with :bound params, runs it read-only
  -> SQL Server views: vw_MetricSnapshot, vw_BalanceTrend, vw_RatioSnapshot, vw_Anomalies, vw_CAGR
       + dimension tables DIM_ACCOUNT_HEAD, DIM_DATE (and DIM_BRANCH in UserService)
  -> rows (list of dict) -> tool turns them into a JSON string (or an ERROR_/ACCESS_DENIED text)
  -> ToolMessage back to the LLM (output trimmed by limit_tool_output, tool_execution_node.py:125-127)
```

The views (in `database/views/`) and what they read:

| View | Reads | Used for |
|---|---|---|
| `vw_MetricSnapshot` | `AGG_DAILY_METRICS` + `DIM_DATE` + `DIM_METRIC_GROUP` + `DIM_BRANCH` | metric values and day/month/yoy/fytd changes per branch per day |
| `vw_BalanceTrend` | `FACT_DAILY_BALANCE` + `DIM_ACCOUNT_HEAD` + `DIM_BRANCH` + `DIM_DATE` + LEFT JOIN `AGG_ROLLING_STATS` | balance of every account head per branch per day, with 30/90-day stats |
| `vw_RatioSnapshot` | `AGG_RATIO_DAILY` + `DIM_DATE` + `DIM_BRANCH` | stored per-branch ratios |
| `vw_Anomalies` | same as BalanceTrend but INNER JOIN `AGG_ROLLING_STATS`, filtered `ABS(zscore_30d) > 2 OR is_12m_high = 1 OR is_12m_low = 1` (`database/views/vw_Anomalies.sql:26-28`) | anomalies with an `anomaly_type` label (`vw_Anomalies.sql:13-17`) |
| `vw_CAGR` | `AGG_CAGR` + `DIM_DATE` (end and beginning date) + `DIM_METRIC_GROUP` + `DIM_BRANCH` | compound growth for 1/3/5/10 years |

There are two families of data tools:

* **Row tools** (`app/tools/copomis_tools.py`): return raw view rows as JSON (metric snapshot,
  balance trend, ratio snapshot, anomalies, CAGR, account metadata, date conversion, total balance).
* **Summary tools** (`app/tools/summary_tools.py`): ask the database for an already summed,
  ranked or compared answer (totals over branches, time series, largest changes, breakdowns,
  ratios computed from summed metrics, anomaly summaries, reconciliation, coverage). The model only
  explains numbers and never adds rows itself. These are listed first in `all_tools` and are the
  preferred tools (`app/tools/__init__.py:31-32`).

Each executor node binds only the tools that fit its job (see Section 3, last table).

### 1.2 How branch and client filtering is enforced

* The system, not the AI, decides access. The authenticated user's context (user id, full name,
  allowed branches, client id, all-branches flag) is put into the graph's config by
  `app/agent/turn_config.py:66-72` and passed into every tool call by
  `tool_execution_node.py:86-88`.
* Every data tool first calls `_get_user_context` (`copomis_tools.py:128-146`). **No context ->
  `PermissionError` -> the tool returns `{"error": "ACCESS_DENIED: No authenticated user context"}`.**
  Tools never run unscoped.
* The **database** is chosen from the client id by the tenancy resolver
  (`app/tenancy/data_source.py:74-82`). A client not listed in `DATA_SOURCE_CLIENT_IDS` is refused
  (`UnknownDataSourceError` -> converted to `PermissionError` in `copomis_tools.py:153-154`).
* The **branch filter** is computed by `UserContext.get_branch_filter_codes`
  (`app/services/user_service.py:112-129`). The tool argument `branch_code` from the LLM is only a
  *request*; it is validated against the user's allowed branches. The result is passed to the
  repository, which turns it into `branch_code IN (:branch_code_0, ...)`
  (`copomis_data_service.py:134-152`).
* The repository itself does **not** decide access (`copomis_data_service.py:11-15`). Calling it
  with no branch returns every branch of that data source. Only the tools may call it.

### 1.3 How charts are produced

1. The LLM first fetches numbers with data tools.
2. It calls `generate_analytical_chart` (`app/tools/analytics_tools.py:50-86`) with a chart type
   (`bar`, `line`, `pie`, `scatter`), title, axis labels and a list of series (name, x, y).
3. The tool passes this to `GraphFactory.create_chart` (`app/plotting/graph_factory.py:36-93`),
   which builds a Plotly figure and exports an 800x500 SVG (`graph_factory.py:88`).
4. The tool returns the string `CHART_SVG:<svg markup>` (`analytics_tools.py:82`).
5. The streaming API emits a `chart` SSE event when a node's `final_output` starts with
   `CHART_SVG:` (`app/api/main.py:366-371`); the Streamlit demo renders it
   (`streamlit_app.py:75-76`, `179-182`).

The chart tool does not need user context: it only plots data the model already received through
scoped tools.

---

## 2. File-by-file reference

### `app/tools/__init__.py` (51 lines)

**Purpose:** Tool registry. Re-exports the tools and builds `all_tools`, the list the tool
execution node uses to resolve tool names.

| Lines | Name | What it does |
|---|---|---|
| 1-15 | module docstring | Describes the registry. Note: it says "COPOMIS tools first, then the chart tool", which is out of date (summary tools now come first). |
| 17 | import | `analytics_tools`, `generate_analytical_chart`. |
| 18-28 | import | The eight COPOMIS row tools and `copomis_tools`. |
| 29 | import | `summary_tools`. |
| 32 | `all_tools` | `summary_tools + copomis_tools + analytics_tools`. Order = preference. |
| 34-51 | `__all__` | Public names. Individual summary tools are not listed by name, only `summary_tools`. |

**Used by:** `app/agent/nodes/tool_execution_node.py:43,82` (name -> tool map),
`app/agent/grounding.py:37,42` (`EVIDENCE_TOOLS` = all tool names minus non-evidence tools).
**Depends on:** the three tool modules.

### `app/tools/analytics_tools.py` (89 lines)

**Purpose:** The one chart tool exposed to the LLM. Converts series data into an SVG string.

| Lines | Name | What it does |
|---|---|---|
| 1-20 | docstring | Warns that tool and schema docstrings are sent to the LLM. |
| 30-33 | `ChartSeries` | Pydantic model: `name: str`, `x: list[str]`, `y: list[float]`. |
| 36-47 | `ChartInput` | Args schema: `chart_type` (Literal bar/line/pie/scatter), `title`, `x_label`, `y_label`, `series`. |
| 50-86 | `generate_analytical_chart` | `@tool`. Builds a payload dict (`s.dict()` per series, line 76), calls `GraphFactory.create_chart` (79). Returns `CHART_SVG:<svg>` (82), or `"Error: Chart generation returned empty result."` (83), or `"Error generating chart: ..."` on exception (85-86). Never raises. |
| 89 | `analytics_tools` | `[generate_analytical_chart]`. |

**Used by:** all executor nodes except validation (see Section 3), `app/tools/__init__.py`.
**Depends on:** `app/plotting/graph_factory.py`, `langchain_core.tools`, `pydantic`.

### `app/tools/copomis_tools.py` (583 lines)

**Purpose:** The original row-level data tools, plus the shared security helpers
(`_get_user_context`, `_data_service`, `_scoped_service`) that **every** data tool (including the
summary tools) uses for tenant and branch scoping.

| Lines | Name | What it does |
|---|---|---|
| 1-29 | docstring | Fail-closed rules, ACCESS_DENIED behaviour, warning not to change LLM-facing docstrings. |
| 31-42 | imports | Metric catalog, `FLOW_KIND`, Nepali months, data service, `UserContext`, tenancy resolver. |
| 44 | `_METRIC_CATALOG` | `get_metric_catalog()` at import time (loads `config/metrics.yaml`; a broken file stops the import). |
| 46 | `TOTAL_BALANCE_GROUP` | Group code meaning "balance", from YAML (today `"90"`). |
| 47 | `TOTAL_BALANCE_DEFINITION` | Description text of that group, from YAML. |
| 51-58 | `METRIC_SNAPSHOT_DESCRIPTION` | LLM description of `get_metric_snapshot`; lists metric names from the YAML (line 56). |
| 59-64 | `TOTAL_BALANCE_DESCRIPTION` | LLM description of `get_total_balance`, built from the YAML balance entry. |
| 68-82 | `SNAPSHOT_COLUMNS` | Whitelisted columns sent to the model for metric snapshots (Nepali date columns left out to save tokens). |
| 83-98 | `TREND_COLUMNS` | Whitelisted columns for balance trends. |
| 102-110 | `FLOW_CAGR_REPLY` | `NOT_APPLICABLE:` text returned by `get_cagr` for flow metrics. |
| 112-117 | `UNKNOWN_MONTH_REPLY` | `UNKNOWN_MONTH:` text when a month name is not recognised; lists the 12 month names. |
| 122-125 | `_is_flow_metric` | True when the YAML says the metric's `kind` is `flow`. |
| 128-146 | `_get_user_context` | Reads `config["configurable"]["user_context"]`; raises `PermissionError("No authenticated user context")` if missing (138-139); builds a `UserContext` (140-146). |
| 149-155 | `_data_service` | Resolves the client's database (`get_data_source_resolver().for_client(ctx.client_id)`); converts `UnknownDataSourceError` into `PermissionError`; returns `CopomisDataService(db=database)`. |
| 158-167 | `_scoped_service` | Returns `(service, ctx.get_branch_filter_codes(branch_code))`. The filter is `None` only for all-branch users who named no branch. Imported by `summary_tools.py:35`. |
| 173-184 | `MetricSnapshotInput` | `metric_name`, `branch_code`, `date`, `from_date`, `to_date`. The example metric names in the field description (177) are hard-coded text. |
| 187-200 | `BalanceTrendInput` | `head_code`, `financial_category`, `branch_code`, `from_date`, `to_date`. |
| 203-209 | `TotalBalanceInput` | `branch_code`, `date`. |
| 212-218 | `RatioSnapshotInput` | `branch_code`, `date`, `from_date`, `to_date`. |
| 221-234 | `AnomalyInput` | `date`, `from_date`, `to_date`, `financial_category`, `branch_code`, `min_zscore` (default 2.0). |
| 237-244 | `CAGRInput` | `metric_name`, `branch_code`, `period_years`. |
| 247-260 | `AccountInfoInput` | `head_code`, `financial_category`, `financial_subcategory`, `name_contains`. |
| 263-291 | `DateInfoInput` | `date_ad`, `date_bs`, `year_bs`, `fiscal_year_bs` (`YYYY/YY`), `month_name_bs`. |
| 297-329 | `get_metric_snapshot` | Tool -> `service.get_metric_snapshot` with `SNAPSHOT_COLUMNS`. |
| 332-365 | `get_balance_trend` | Tool -> `service.get_balance_trend` with `TREND_COLUMNS`. |
| 368-396 | `get_total_balance` | Tool -> `service.get_group_balance(TOTAL_BALANCE_GROUP, ...)`; sums in Python (386); adds `by_branch` when more than one row (388-391). |
| 399-427 | `get_ratio_snapshot` | Tool -> `service.get_ratio_snapshot` (all columns of `vw_RatioSnapshot`). |
| 430-462 | `get_anomalies` | Tool -> `service.get_anomalies`. |
| 465-494 | `get_cagr` | Returns `FLOW_CAGR_REPLY` for flow metrics before touching the DB (478-479); else `service.get_cagr`. |
| 497-529 | `get_account_info` | Needs user context (for the client's DB) but applies no branch filter (513-515). -> `service.get_account_head_info`. |
| 532-569 | `get_date_info` | Converts `month_name_bs` to a number with `month_number` (547); unknown month -> `UNKNOWN_MONTH_REPLY` (548-549); no branch filter; `ValueError` -> `INVALID_INPUT` (566-567). |
| 574-583 | `copomis_tools` | List of the eight tools. |

Every tool follows the same pattern: empty result -> `ERROR_NO_DATA_FOUND: ...` text;
`PermissionError` -> `{"error": "ACCESS_DENIED: ..."}`; any other exception ->
`{"error": "Failed to fetch ...: <exception text>"}`.

**Used by:** `app/tools/__init__.py`, `app/tools/summary_tools.py` (helper `_scoped_service`),
executor nodes and `app/agent/nodes/date_resolver_node.py:45,57` (binds only `get_date_info`),
`tests/test_tenancy.py`.
**Depends on:** `app.metric_definitions`, `app.models.nepali_calendar`,
`app.services.copomis_data_service`, `app.services.user_service`, `app.tenancy.data_source`.

### `app/tools/summary_tools.py` (792 lines)

**Purpose:** Tools that return finished, database-computed answers (totals over branches, series,
rankings, ratios from summed metrics, data-quality checks) as small compact JSON objects.

| Lines | Name | What it does |
|---|---|---|
| 1-21 | docstring | Why these tools exist; rounding rule. |
| 23-35 | imports | Includes `CHANGE_PERIODS`, `RATIO_FORMULAS`, `get_data_range_note` from the data service and `_scoped_service` from `copomis_tools`. |
| 38 | `BS_MONTH` | `"bs_month"` granularity key. |
| 39 | `DEFAULT_GRANULARITY` | `BS_MONTH`: series default to Nepali months. |
| 40 | `_METRIC_CATALOG` | Loaded metric catalog. |
| 41-45 | `FLOW_ROW_NOTE` | Explains running-total fields for flow metrics. |
| 46-50 | `FLOW_SERIES_NOTE` | Explains that a flow series is a running total since Shrawan 1. |
| 51-52 | `AMOUNT_PLACES`, `PERCENT_PLACES` | Rounding: 2 decimals. |
| 53 | `DEFAULT_TOP_N` | 10. |
| 54 | `MAX_LISTED_ITEMS` | 30 (caps breakdown heads, reconciliation mismatches, missing days). |
| 55-58 | `NO_DATA` | `ERROR_NO_DATA_FOUND` text. |
| 59 | `UNAVAILABLE_RATIOS` | `staff_expense_ratio`, `interest_income_ratio` (no data). |
| 60-63 | `NO_ACCOUNT_MATCH` | Reply when no account head matches a name. |
| 64-67 | `ACCOUNT_TOTAL_NOTE` | Explains the no-double-count total of `get_account_balance`. |
| 70-72 | `_num` | Round to float or None. |
| 75-79 | `_pct` | `part / whole * 100`, None if whole is 0/None. |
| 82-88 | `_change_pct` | % change divided by the **absolute** previous value, so the sign is always the direction (a loss growing from -1M to -40M reads -3900%, not +3900%). |
| 91-93 | `_compact` | Drop None values. |
| 96-98 | `_reply` | Compact JSON (`separators=(",", ":")`). |
| 101-110 | `_run` | Runs a tool body; `PermissionError` -> `ACCESS_DENIED`, `ValueError` -> `INVALID_INPUT`, other -> `Query failed`. |
| 113-116 | `_is_flow` | Flow metric check (same logic as `copomis_tools._is_flow_metric`). |
| 119-140 | `_flow_row` | Output row for a flow metric: `fiscal_year_to_date` (= value), `bs_month_to_date` (= chg_month_abs), `this_day` (= chg_day_abs), `change_yoy`, `change_yoy_pct`. Month/day % changes are left out on purpose. |
| 143-156 | `_metric_row` | Output row for a stock metric: value plus `change_<period>` and `change_<period>_pct` for day, month, yoy, fytd. Previous value = value - change. Delegates to `_flow_row` for flows. |
| 159-161 | `_no_data` | `NO_DATA` + the sentence naming the first/last date with data. |
| 164-168 | `_bs_month_label` | `'2081-04'` -> `'Shrawan 2081'`. |
| 171-193 | `_with_changes` | Adds change from the previous point (and BS month name) to each series point. |
| 196-210 | `_series_summary` | first, last, total change (+%), highest, lowest. |
| 216-232 | `MetricTotalsInput` | `metric_names: list[str]`, `date`, `branch_code`, `by_branch`. |
| 235-246 | `SeriesInput` | `granularity` (`bs_month` default, `month`, `week`, `day`), `from_date`, `to_date`, `branch_code`. |
| 249-252 | `MetricSeriesInput` | + `metric_name`. |
| 255-258 | `RatioSeriesInput` | + `ratio_name`. |
| 261-269 | `LargestChangesInput` | `metric_name`, `top_n` (5), `direction` (`both`/`up`/`down`), range, branch. |
| 272-280 | `BreakdownInput` | `group_code` (examples hard-coded in description, 276), `date`, `top_n`, `branch_code`. |
| 283-293 | `AccountBalanceInput` | `name_contains`, `head_code`, `date`, `branch_code`. |
| 296-304 | `RatiosInput` | `ratio_names` (None = all), `date`, `branch_code`, `by_branch`. |
| 307-316 | `AnomalySummaryInput` | `anomaly_type` (`STATISTICAL_OUTLIER` default, `12M_HIGH`, `12M_LOW`), `top_n`, `date`, `branch_code`. |
| 319-324 | `ReconciliationInput` | `date`, `group_code`, `branch_code`. |
| 327-334 | `CoverageInput` | `from_date`, `to_date`, `branch_code`. |
| 340-371 | `get_metric_totals` | Totals of several metrics on one date; reports `not_found` metric names (366-368). |
| 374-406 | `get_metric_series` | One value per period with changes and summary; adds `FLOW_SERIES_NOTE` for flows (402-403). |
| 409-443 | `get_largest_changes` | Biggest day-over-day changes of a metric total. |
| 446-488 | `get_head_breakdown` | Leaf heads of a group with share %; lists `top_n` clamped to 1..30 (467), rest summarised as `other_heads`/`other_total`. |
| 491-539 | `get_account_balance` | Balance of heads matched by name or code; computes a `total` without double counting (512-517). |
| 542-547 | `_matched_parent` | Returns the matched group a head belongs to (prefix `group.`). |
| 550-564 | `_ratio_values` | Ratios from summed metric values for all branches or one branch. |
| 567-574 | `_check_ratio_names` | Rejects unavailable ratios and unknown ratio names (`ValueError`). |
| 577-610 | `get_ratios` | Ratios (%) from summed metrics; optional per-branch ratios (604-607). |
| 613-656 | `get_ratio_series` | Ratio per period = numerator series / denominator series. |
| 659-700 | `get_anomaly_summary` | Counts per anomaly type + strongest anomalies of one type. |
| 703-744 | `check_reconciliation` | Group balance vs sum of direct sub-heads; mismatch if difference > 0.01 (725, hard-coded). |
| 747-778 | `check_data_coverage` | Missing calendar days per branch, with weekday and public-holiday flag. |
| 781-792 | `summary_tools` | List of the ten tools. |

**Used by:** `app/tools/__init__.py`, executor nodes (Section 3), `tests/test_summary_tools.py`.
**Depends on:** `app.metric_definitions`, `app.models.nepali_calendar`,
`app.services.copomis_data_service`, `app.tools.copomis_tools._scoped_service`.

### `app/services/copomis_data_service.py` (843 lines)

**Purpose:** The read-only repository over the COPOMIS views and dimension tables. Validates every
input, builds parameterised SQL, returns rows as dicts. Also provides the "anchor date" (latest
date with data) and the data-range sentence used in prompts.

| Lines | Name | What it does |
|---|---|---|
| 1-38 | docstring | Safety rules and tenancy note (this class does not decide branches). |
| 51 | `logger` | `ConsoleLogger("COPOMIS_Data_Service")`. |
| 54 | `_BRANCH_CODE_PATTERN` | `^[A-Za-z0-9]{1,10}$`. |
| 55 | `_DATE_PATTERN` | `^\d{4}-\d{2}-\d{2}$` (format only, not a calendar check). |
| 56 | `_HEAD_CODE_PATTERN` | `^[A-Za-z0-9.%]{1,20}$` (allows `%` for LIKE in balance trend). |
| 57 | `_GROUP_CODE_PATTERN` | `^[0-9]{1,5}(\.[0-9]{1,5})?$` (e.g. `30`, `150.17`). |
| 58 | `_METRIC_NAME_PATTERN` | `^[A-Za-z &]{1,50}$` (same rule as the YAML loader). |
| 59 | `_NAME_SEARCH_PATTERN` | `^[A-Za-z0-9 &./-]{1,50}$` (no `%`, `_`, `[` so LIKE wildcards cannot be injected). |
| 62-67 | `PERIOD_EXPRESSIONS` | Fixed SQL expressions that label a period: `day`, `week`, `month`, `bs_month`. Chosen by key, never built from input. SQL Server specific (`CONVERT(..., 23)`, `DATEADD/DATEDIFF`). |
| 72-81 | `RATIO_FORMULAS` | Ratio name -> (numerator metric, denominator metric). Copy of the formulas in the stored procedure `sp_RefreshDailyRatios`. 8 ratios (CD ratio = `loan_to_deposit`). |
| 82 | `CHANGE_PERIODS` | `("day", "month", "yoy", "fytd")`. |
| 83 | `BS_MONTH_COUNT` | 12. |
| 84 | `FISCAL_YEAR_PATTERN` | `\d{4}/\d{2}` (used with `fullmatch`). |
| 85 | `MAX_TOP_N` | 50. |
| 86 | `RECONCILIATION_TOLERANCE` | 0.01. **Not used anywhere** (the tool hard-codes `Decimal("0.01")`). |
| 89-791 | `CopomisDataService` | Repository class. |
| 95-96 | `DEFAULT_LIMIT`, `MAX_LIMIT` | 50 and 200 rows. |
| 98-99 | `__init__` | Takes an injected `DatabaseService` (engine provider); defaults to the shared one. |
| 103-111 | `_validate_branch_code` | Checks one code or each code in a list. |
| 113-116 | `_validate_date` | Checks `YYYY-MM-DD`. |
| 118-121 | `_validate_head_code` | Checks head code pattern. |
| 123-125 | `_clamp_limit` | Limit into 1..200. |
| 127-132 | `_build_select_clause` | Column whitelist by regex `^[A-Za-z0-9_]+$`; invalid dropped; none valid -> `*`. |
| 134-152 | `_apply_branch_filter` | Adds `branch_code = :branch_code` or `IN (:branch_code_0, ...)`. Does nothing when the filter is None/empty. |
| 156-171 | `_execute` | Opens a connection from `self.db.engine`, runs `text(query)` with params, returns `list[dict]`; logs the query text (not params) and re-raises on error. |
| 175-220 | `get_metric_snapshot` | `SELECT TOP n <cols> FROM vw_MetricSnapshot WHERE ... ORDER BY date_ad DESC, branch_code`. Note: its docstring (185-190) says it SUMs across branches when no branch is given; **the code does not aggregate**, it returns per-branch rows. |
| 224-255 | `get_group_balance` | `SUM(bal_current)` of `vw_BalanceTrend` where `head_code LIKE '<group>.%'`, per date and branch. Without a date uses `MAX(date_ad)` of the view (247). |
| 259-301 | `get_balance_trend` | Rows of `vw_BalanceTrend`; `head_code` with `%` uses LIKE (280-283). |
| 305-338 | `get_ratio_snapshot` | `SELECT TOP n * FROM vw_RatioSnapshot ... ORDER BY date_ad DESC`. |
| 342-381 | `get_anomalies` | `vw_Anomalies` with `zscore_30d >= :min OR zscore_30d <= :neg_min` (sargable, 359-361), ordered by `ABS(zscore_30d) DESC`. |
| 385-411 | `get_cagr` | `vw_CAGR` with `cagr_pct IS NOT NULL` (396). |
| 415-453 | `get_account_head_info` | `DIM_ACCOUNT_HEAD` filtered by code, category, subcategory, leaf flag, or `head_name_clean LIKE %name%`; ordered by `cs_sort_key`. |
| 457-463 | `_date_condition` | `col = :date_ad`, or `col = (SELECT MAX(date_ad) FROM <view>)` when no date. The view name is always a constant from code. |
| 465-478 | `_range_conditions` | `>= :from_date` / `<= :to_date`. |
| 480-484 | `_validate_metric_names` | Non-empty list, each matches the metric name pattern. |
| 486-516 | `get_metric_totals` | `SUM(metric_value)` and `SUM(chg_<p>_abs)` grouped by date + metric (+ branch when `by_branch`). |
| 518-548 | `get_metric_series` | CTE: daily totals per period, then `ROW_NUMBER() ... PARTITION BY period ORDER BY date_ad DESC` to take the **last day of each period**. Joins `DIM_DATE` for BS year/month. |
| 550-579 | `get_largest_daily_changes` | CTE with daily totals and `LAG(value)` -> `change`; ordered by `ABS(change)`, `change DESC` or `change ASC`; `top_n` clamped to 1..50. |
| 581-608 | `get_head_breakdown` | Leaf heads (`ah.is_leaf = 1`) under `<group>.%`, summed over branches, largest first. |
| 610-642 | `get_account_balances` | Heads matched by name or exact code (leaf and group heads), summed over branches; `TOP 50`; ordered by `cs_sort_key`. Requires `name_contains` or `head_code` (618-619). |
| 644-676 | `get_anomaly_summary` | Two queries: counts per `anomaly_type` (666-668) and top N of one type (669-674); leaf heads only. |
| 678-709 | `check_reconciliation` | Self-join `DIM_ACCOUNT_HEAD` parent/child (`c.parent_id = p.account_head_id`) and two joins to `vw_BalanceTrend`; returns `group_balance` and `sub_heads_total` per group/branch. |
| 711-740 | `check_data_coverage` | `DIM_DATE CROSS JOIN` distinct branches with `NOT EXISTS` in `vw_MetricSnapshot`; default range = whole data range via `COALESCE`. |
| 744-791 | `get_date_info` | `DIM_DATE` lookup by `date_ad`, `date_bs`, `year_bs`, `fiscal_year_bs`, `month_bs` (1-12). `TOP 50 ... ORDER BY date_ad DESC`. |
| 795-796 | `_DATE_RANGE_CACHE`, `_DATE_RANGE_TIMESTAMP` | Process-wide cache (no lock). |
| 799-822 | `_load_date_range` | `MIN/MAX(date_ad)` of `vw_MetricSnapshot`, cached for `CACHE_TTL_SECONDS` (default 300). On error returns None and does not cache. Uses a default `CopomisDataService()` (the shared engine, not a per-client one). |
| 825-831 | `get_dynamic_anchor_date` | Latest date with data, or the **system date** if the DB is unavailable. |
| 834-843 | `get_data_range_note` | Prompt sentence "Data exists only from X to Y (AD). Never query dates outside this range..." or `""`. |

**Used by:** `app/tools/copomis_tools.py`, `app/tools/summary_tools.py`, all prompt builders in
`app/prompts/*_prompt.py` (anchor date and data-range note), `tests/test_tenancy.py`.
**Depends on:** `app.config.get_settings`, `app.logger.console`, `app.services.database_service`,
`sqlalchemy.text`.

### `app/services/database_service.py` (87 lines)

**Purpose:** Builds the SQL Server connection URL and provides one shared, pooled read engine.

| Lines | Name | What it does |
|---|---|---|
| 1-26 | docstring | Notes the engine is global for all instances and clients. |
| 35 | `logger` | `ConsoleLogger("Database_Service")`. |
| 38 | `_engine` | Module-level singleton engine. |
| 41-47 | `build_connection_url` | `mssql+pyodbc:///?odbc_connect=<quoted>` with `DRIVER`, `SERVER`, `DATABASE`, auth fragment and `TrustServerCertificate=yes`. |
| 50-87 | `DatabaseService` | On first construction creates the engine (`pool_pre_ping=True`, connect timeout from `DB_CONNECT_TIMEOUT_SECONDS`, default 5). SQL auth when `SQL_USER` and `SQL_PASSWORD` are set (63-65), else Windows trusted auth (66-68). Exposes `.engine`. |

**Used by:** `copomis_data_service`, `user_service`, `audit_database_service`
(`build_connection_url`), `app/repositories/factory`, `app/tenancy/data_source`, `app/auth/factory`,
some scripts.
**Depends on:** `app.config`, `app.logger.console`, `sqlalchemy.create_engine`.

### `app/services/audit_database_service.py` (54 lines)

**Purpose:** Builds a separate, write-scoped engine used only for the conversation log, with its own
least-privilege login.

| Lines | Name | What it does |
|---|---|---|
| 30-31 | `AuditCredentialsMissingError` | Raised when the audit login is not configured. |
| 34-54 | `create_audit_engine` | Requires `SQL_AUDIT_USER` and `SQL_AUDIT_PASSWORD` (40-43), never falls back to the read login or Windows auth; builds the engine (45-49); logs only server and database names. |

**Used by:** `app/repositories/factory` (conversation log repository).
**Depends on:** `app.config.Settings`, `build_connection_url`, `sqlalchemy`.

### `app/services/user_service.py` (244 lines)

**Purpose:** `UserContext` (the principal used for branch access control everywhere) and
`UserService` (reads users and branch rights from the core-banking tables; used by the Streamlit
demo and scripts).

| Lines | Name | What it does |
|---|---|---|
| 1-33 | docstring | Security rules. `from __future__ import annotations` must stay right after it (35). |
| 48-129 | `UserContext` | Frozen dataclass. |
| 52-56 | fields | `user_id`, `full_name`, `allowed_branches: tuple`, `client_id` (default `""`), `all_branches` (default False). |
| 58-61 | `is_multi_branch` | True for all-branch users or more than one branch. |
| 63-68 | `branch_display` | `"ALL"` or comma list (used in prompts/errors). |
| 70-72 | `has_access` | `all_branches or code in allowed_branches`. |
| 74-110 | `validate_branch` | No branch: error if user has no rights (85-88); single-branch user -> their branch (89-91); multi -> None. Branch given: denied -> logs warning (97-104) and raises `PermissionError` (105-109). |
| 112-129 | `get_branch_filter_codes` | Validates first; returns `[branch]`, or `None` for all-branch users with no branch, or all allowed branches. |
| 132-244 | `UserService` | Queries the core-banking DB. |
| 135-156 | `_USER_BRANCH_QUERY` | CTE over `USER_RIGHTS_ASSIGN_MAST`, `USERS`, `USER_RIGHTS_ASSIGN_BRANCH`; `U.STATUS = '1'`; `ROW_NUMBER() PARTITION BY BR_CODE, USER_ID ORDER BY EFFECT_DATE DESC`; keeps `RN = 1` for `:user_id`. |
| 158-181 | `_ALL_USERS_QUERY` | Same CTE for all users, `STRING_AGG(BR_CODE, ',')` per user. |
| 183-188 | `_BRANCH_INFO_QUERY` | `DIM_BRANCH WHERE is_active = 1`. |
| 190-191 | `__init__` | Injected `DatabaseService`. |
| 193-221 | `get_user_context` | Runs the user query; `ValueError` if no rows; returns a `UserContext` **without `client_id`** (208-212). |
| 223-238 | `list_users` | `[{user_id, full_name, branches}]`. |
| 240-244 | `list_branches` | `[{branch_code, branch_name}]`. |

**Used by:** `UserContext`: `app/api/auth`, `app/api/main`, `app/api/quick_questions_handler`,
`app/auth/models`, `app/tools/copomis_tools`. `UserService`: `streamlit_app.py`,
`scripts/run_50_questions_trace.py`. Tests: `test_tenancy`, `test_quick_questions`,
`test_conversation_history`.
**Depends on:** `app.logger.console`, `app.services.database_service`, `sqlalchemy.text`.

### `app/services/analytics_service.py` (164 lines)

**Purpose:** Old matplotlib chart renderer returning base64 PNG. **Not imported anywhere**
(dead code; the app uses `app/plotting`).

| Lines | Name | What it does |
|---|---|---|
| 32 | `matplotlib.use("Agg")` | Headless backend, set at import. |
| 37-42 | `BaseChartGenerator` | Abstract strategy: `generate(title, labels, values) -> Figure`. |
| 45-68 | `BarChartGenerator` | Bars with value labels. |
| 71-86 | `LineChartGenerator` | Line with markers and fill. |
| 89-109 | `PieChartGenerator` | Donut pie. |
| 112-164 | `AnalyticsService` | `__init__` registry (118-124); `generate_chart_base64` (126-164) renders PNG at 120 dpi, returns base64 or `""` on error. |

**Used by:** nothing. **Depends on:** `matplotlib`, `app.logger.console`.

### `app/services/conversation_history_service.py` (91 lines)

**Purpose:** Use cases for browsing a user's past chats (list with cursor paging, read one chat).

| Lines | Name | What it does |
|---|---|---|
| 37-38 | `DEFAULT_PAGE_SIZE`, `MAX_PAGE_SIZE` | 20 and 50. |
| 41-42 | `ConversationNotFoundError` | Missing or not owned (same error, so ownership is not revealed). |
| 45-91 | `ConversationHistoryService` | Constructor takes the repository interface (52-53). |
| 55-76 | `list_conversations` | Clamps page size; fetches `page_size + 1` rows to know if there is another page; `next_before` = `last_activity_at` of the last item. |
| 78-91 | `get_conversation` | Normalises the id as a UUID (`ValueError` if malformed, 87); raises `ConversationNotFoundError` if no turns (88-90). |

**Used by:** `app/api/main.py` history endpoints, `streamlit_app.py`,
`tests/test_conversation_history.py`.
**Depends on:** `app.models.conversation_history`,
`app.repositories.conversation_history_repository`.

### `app/services/direct_turn_log_service.py` (135 lines)

**Purpose:** Writes conversation-log rows for turns that do not go through the graph's persistence
node: quick questions (fixed SQL, no LLM) and requests that failed early.

| Lines | Name | What it does |
|---|---|---|
| 35-38 | constants | `MILLISECONDS_PER_SECOND`, `NO_PRICING_VERSION = "n/a"`, `UNSANITIZED_MESSAGE_PLACEHOLDER`, `FAILED_RESPONSE`. |
| 41-135 | `DirectTurnLogService` | Never raises. |
| 48-52 | `__init__` | Repository may be None (persistence disabled -> no-op). |
| 54-75 | `log_quick_question` | Route = `<QUICK_QUESTION_ROUTE_PREFIX>:<suffix>`. |
| 77-96 | `log_failed_turn` | Stores a placeholder instead of the raw user message (it may not have been sanitised), status `ERROR`. |
| 98-135 | `_write` | Builds a zero-token, zero-cost `ConversationTurnRecord` (114-131) and calls `repository.add`; `ConversationLogWriteError` is logged and swallowed (132-135). |

**Used by:** `app/api/main.py`.
**Depends on:** `app.logger`, `app.models.conversation_turn`, `app.repositories.conversation_repository`.

### `app/tenancy/__init__.py` (6 lines)

**Purpose:** Package docstring only (describes `data_source`). Exports nothing.

### `app/tenancy/data_source.py` (89 lines)

**Purpose:** Maps the client id from the verified token to the database that client may query.
Fail closed for unknown clients.

| Lines | Name | What it does |
|---|---|---|
| 1-26 | docstring | Client id must come from the signed token; empty client id is allowed (legacy Streamlit demo); row-level tenant isolation is not provided here. |
| 38-41 | `EngineProvider` | Protocol: has `.engine`. `DatabaseService` satisfies it. |
| 44-45 | `UnknownDataSourceError` | No data source for that client. |
| 48-53 | `DataSourceResolver` | Protocol: `for_client(client_id) -> EngineProvider`. The interface business code depends on. |
| 56-58 | `parse_client_ids` | Comma-separated setting -> lowercase frozenset, blanks ignored. |
| 61-82 | `SingleDatabaseResolver` | Today's implementation. `for_client` (74-82): non-empty client id not in the served set -> `UnknownDataSourceError`; otherwise returns `database_factory()` (one shared DB). Case-insensitive. |
| 85-89 | `get_data_source_resolver` | `@lru_cache` singleton built from `DATA_SOURCE_CLIENT_IDS` with `DatabaseService` as factory. |

**Used by:** `app/tools/copomis_tools.py:152`, `app/api/quick_questions_handler.py:108`, tests.
**Depends on:** `app.config`, `app.services.database_service`.

### `app/plotting/__init__.py` (11 lines)

**Purpose:** Package docstring only.

### `app/plotting/graph_factory.py` (93 lines)

**Purpose:** Turns a chart payload into an SVG string with Plotly.

| Lines | Name | What it does |
|---|---|---|
| 30 | `logger` | `ConsoleLogger("GraphFactory")`. |
| 33-93 | `GraphFactory` | |
| 36-93 | `create_chart` (classmethod) | Reads payload with defaults (48-52); no series -> None (54-56). Per series: pie uses first series only, negatives/None clamped to 0, all-zero -> None (65-71); bar (72-73); scatter markers (74-75); default line+markers (76-77). Layout `plotly_white`, grouped bars (79-86). `pio.to_image(format="svg", width=800, height=500)` (88) needs an image export engine (kaleido). Any exception -> logged, None (91-93). |

**Used by:** `app/tools/analytics_tools.py`. **Depends on:** `plotly`, `app.logger.console`.

### `app/metric_definitions/__init__.py` (30 lines)

**Purpose:** Package for metric formulas. Re-exports `get_metric_catalog`, `load_metric_catalog`
(15) and the model classes (16-21). Not to be confused with `app.metrics` (telemetry).

### `app/metric_definitions/models.py` (81 lines)

**Purpose:** Frozen value objects for the metric definitions.

| Lines | Name | What it does |
|---|---|---|
| 19-24 | constants | `STOCK_KIND`, `FLOW_KIND`, `METRIC_KINDS`, `SUM_RULE`, `NET_RULE`, `GROUP_SUFFIX = ".*"`. |
| 27-28 | `MetricDefinitionError` | `ValueError` subclass for invalid definitions. |
| 31-45 | `MetricDefinition` | `name`, `kind`, `description`, `add`, `subtract`, `note`; `calculation_rule` (42-45) = `NET` if anything is subtracted else `SUM`. |
| 48-59 | `BalanceDefinition` | `group`, `label`, `description`; `pattern` (56-59) = `"90.*"`. |
| 62-81 | `MetricCatalog` | `metrics`, `balance`; `names` (69-72), `of_kind` (74-76), `find` (78-81, case-insensitive). |

**Used by:** loader, resolver, sync_plan, tools, `app/prompts/schema_context`, `scripts/apply_metrics`.

### `app/metric_definitions/loader.py` (167 lines)

**Purpose:** Reads and strictly validates `config/metrics.yaml`.

| Lines | Name | What it does |
|---|---|---|
| 42 | `PROJECT_ROOT` | Two levels above this file. |
| 44 | `_METRIC_NAME` | Same regex as the data service, so every defined metric can be queried. |
| 45 | `_HEAD_PATTERN` | `30.1`, `150.8.2`, `30.*` style (up to 5 levels). |
| 46 | `_GROUP_CODE` | Balance group: digits only. |
| 47 | `MAX_TEXT_LENGTH` | 500. |
| 49-52 | key sets | Allowed/required keys at top level, `balance`, and each metric. |
| 55-65 | `_mapping` | Rejects non-dict, unknown keys, missing keys. |
| 68-76 | `_text` | Non-empty, one line, <= 500 chars. |
| 79-91 | `_patterns` | List of valid, distinct head patterns. |
| 94-120 | `_metric` | Validates one metric (name, kind, add non-empty, subtract, no head both added and subtracted). |
| 123-133 | `_balance` | Validates `balance`. |
| 136-146 | `parse_metric_catalog` | Whole document; rejects duplicate names (case-insensitive). |
| 149-152 | `resolve_definitions_path` | Relative paths resolved against the project root. |
| 155-161 | `load_metric_catalog` | `yaml.safe_load` + parse; IO/YAML errors -> `MetricDefinitionError`. |
| 164-167 | `get_metric_catalog` | `@lru_cache(maxsize=1)`: the file at `METRIC_DEFINITIONS_FILE` (default `config/metrics.yaml`), read once per process. |

**Used by:** tools, `app/prompts/schema_context`, `scripts/apply_metrics`, `tests/test_metric_definitions.py`.
A broken file stops the service at import (fail closed).

### `app/metric_definitions/resolver.py` (77 lines)

**Purpose:** Expands head patterns into exact leaf heads with a sign (+1/-1). No DB access; the
caller passes the chart of accounts.

| Lines | Name | What it does |
|---|---|---|
| 27-28 | `ADD_SIGN`, `SUBTRACT_SIGN` | 1 and -1. |
| 31-36 | `AccountHead` | `code`, `is_leaf`. |
| 39-56 | `_matches` | `30.*` -> all leaf codes starting `30.` (error if none); exact code must exist and be a leaf (a group total row is refused). |
| 59-70 | `resolve_metric` | head code -> sign; error if a head is reached twice. |
| 73-77 | `resolve_catalog` | metric name -> mapping, for all metrics. |

**Used by:** `scripts/apply_metrics.py`, tests.

### `app/metric_definitions/sync_plan.py` (127 lines)

**Purpose:** Compares the YAML with what is stored in the database and lists what applying would
change. No DB access.

| Lines | Name | What it does |
|---|---|---|
| 23 | `Mapping` | `dict[metric name, dict[head code, sign]]`. |
| 26-32 | `StoredMetric` | Stored texts from `DIM_METRIC_GROUP`. |
| 35-49 | `MetricChange` | `is_new`, `added`, `removed`, `sign_flipped`, `text_changed`; `changes_formula` (46-49). |
| 52-61 | `SyncPlan` | `changes`; `formula_changes` (those needing a recompute). |
| 64-71 | `_text_changes` | Which of description / calculation_rule / note differ. |
| 74-86 | `_change` | Diff for one already-stored metric. |
| 89-117 | `build_sync_plan` | Refuses if a stored metric was removed or renamed (96-101); new metrics are `is_new`; unchanged metrics are omitted. |
| 120-127 | `metric_totals` | Sum of sign x balance per metric (to show money impact before applying). |

**Used by:** `scripts/apply_metrics.py`, tests.

### `config/metrics.yaml` (122 lines)

**Purpose:** The single source of every metric formula and of what "balance" means. The DB tables
`DIM_METRIC_GROUP` and `MAP_METRIC_ACCOUNT` are a copy of it; prompt and tool texts are built from it.

| Lines | Entry | Kind | Formula |
|---|---|---|---|
| 1-31 | header comments | | How to edit and apply (see Section 6.2). |
| 34-37 | `balance` | | group `"90"`, label Bank Balance |
| 40-44 | Total Deposits | stock | `30.*` |
| 46-50 | Total Loans | stock | `110.*` |
| 52-56 | Total Income | flow | `160.*` |
| 58-62 | Total Expenses | flow | `150.*` |
| 64-67 | Cash & Bank | stock | `80.*`, `90.*` |
| 69-72 | Total Investments | stock | `100.*` |
| 74-77 | Total Borrowings | stock | `40.*` |
| 79-82 | Share Capital | stock | `10.*` |
| 84-87 | Reserves & Funds | stock | `20.*` |
| 89-93 | Liquid Assets | stock | `80.*`, `90.*` (same as Cash & Bank; note says eligibility must be configured) |
| 95-98 | Total Liabilities | stock | `30.*`, `40.*`, `50.*`, `60.*`, `70.*` |
| 100-103 | Total Assets | stock | `80.*` .. `140.*` (7 groups) |
| 105-108 | Total Equity | stock | `10.*`, `20.*` |
| 110-115 | Net Interest Income | flow | add `160.4`, `160.5`, `160.13`; subtract `150.8.*` |
| 117-122 | Net Profit | flow | add `160.*`; subtract `150.*` |

### `app/models/nepali_calendar.py` (39 lines)

**Purpose:** Nepali (Bikram Sambat) month numbers and spellings. No infrastructure code.

| Lines | Name | What it does |
|---|---|---|
| 14-27 | `BS_MONTHS` | 1 Baisakh ... 12 Chaitra, each with several spellings; the first spelling is the name stored (upper-case) in `DIM_DATE.month_name_bs`. Must stay in step with `database/migration/6_dim_date_month_names.sql`. |
| 29 | `_MONTH_NUMBER` | spelling -> number. |
| 32-34 | `month_number` | Any spelling (case and outer spaces ignored) -> 1-12 or None. |
| 37-39 | `month_spellings` | All spellings longest first (for building a regex). |

**Used by:** `app/tools/copomis_tools.py` (`get_date_info`, `UNKNOWN_MONTH_REPLY`),
`app/tools/summary_tools.py` (`_bs_month_label`), `app/agent/date_hint.py:20,25,57,84`.

### `app/models/tags.py` (38 lines)

**Purpose:** `QueryTag` pydantic model (category, subcategory, intent, complexity, response type,
suggested chart) with `to_display_dict` (29-38). Only re-exported by `app/models/__init__.py:15`;
**no other code uses it** (dead code).

---

## 3. Tool catalogue

All tools read the user context from `config["configurable"]["user_context"]` (except the chart
tool). "Branch filter" below means `UserContext.get_branch_filter_codes(branch_code)`
(`user_service.py:112-129`) via `_scoped_service` (`copomis_tools.py:158-167`).

| Tool name | Defined at | Inputs | SQL / view | Returns | Branch filter |
|---|---|---|---|---|---|
| `get_metric_totals` | `app/tools/summary_tools.py:340-371` | `metric_names[]`, `date?`, `branch_code?`, `by_branch` | `copomis_data_service.py:486-516`: `SUM(metric_value)`, `SUM(chg_*_abs)` from `vw_MetricSnapshot`, latest date if none | `{date_ad, rows:[{metric, value, change_day/month/yoy/fytd (+_pct)}], not_found?}`; flow metrics as `fiscal_year_to_date` etc. | Yes (`IN` list or none for all-branch users) |
| `get_metric_series` | `summary_tools.py:374-406` | `metric_name`, `granularity` (`bs_month` default / `month` / `week` / `day`), `from_date?`, `to_date?`, `branch_code?` | `copomis_data_service.py:518-548`: `vw_MetricSnapshot` JOIN `DIM_DATE`, last day of each period | `{metric, granularity, summary, points:[{period, month?, period_end, value, change, change_pct}], note?}` | Yes |
| `get_largest_changes` | `summary_tools.py:409-443` | `metric_name`, `top_n` (5, max 50), `direction`, range, `branch_code?` | `copomis_data_service.py:550-579`: daily totals + `LAG` | `{metric, direction, days:[{date_ad, value, change, change_pct}]}` | Yes |
| `get_head_breakdown` | `summary_tools.py:446-488` | `group_code`, `date?`, `top_n` (10, listed max 30), `branch_code?` | `copomis_data_service.py:581-608`: leaf heads of `vw_BalanceTrend` JOIN `DIM_ACCOUNT_HEAD` | `{group_code, date_ad, group_total, heads:[{head_code, name, balance, share_pct}], other_heads?, other_total?}` | Yes |
| `get_account_balance` | `summary_tools.py:491-539` | `name_contains?`, `head_code?`, `date?`, `branch_code?` | `copomis_data_service.py:610-642`: `vw_BalanceTrend` JOIN `DIM_ACCOUNT_HEAD`, `TOP 50` | `{date_ad, total, total_note, heads:[{head_code, name, subcategory, is_group?, part_of?, balance}]}` or `NO_MATCH` text | Yes |
| `get_ratios` | `summary_tools.py:577-610` | `ratio_names?` (all if omitted), `date?`, `branch_code?`, `by_branch` | `get_metric_totals` for the needed metrics, ratio computed in Python from `RATIO_FORMULAS` | `{date_ad, ratios:[{ratio, value_pct}], by_branch?}` | Yes |
| `get_ratio_series` | `summary_tools.py:613-656` | `ratio_name`, granularity, range, `branch_code?` | Two `get_metric_series` calls (numerator and denominator) | `{ratio, unit:"percent", granularity, summary, points}` | Yes |
| `get_anomaly_summary` | `summary_tools.py:659-700` | `anomaly_type`, `top_n` (10, max 50), `date?`, `branch_code?` | `copomis_data_service.py:644-676`: `vw_Anomalies` JOIN `DIM_ACCOUNT_HEAD` (leaf only), counts + top N | `{date_ad, counts:{type:n}, type, anomalies:[{branch_code, head_code, name, balance, avg_30d, zscore_30d}]}` | Yes |
| `check_reconciliation` | `summary_tools.py:703-744` | `date?`, `group_code?`, `branch_code?` | `copomis_data_service.py:678-709`: parent/child `DIM_ACCOUNT_HEAD` + two `vw_BalanceTrend` joins | `{date_ad, groups_checked, mismatched, mismatches[<=30]}` | Yes |
| `check_data_coverage` | `summary_tools.py:747-778` | `from_date?`, `to_date?`, `branch_code?` | `copomis_data_service.py:711-740`: `DIM_DATE CROSS JOIN` branches, `NOT EXISTS` in `vw_MetricSnapshot` | `{missing_days, first_missing[<=30]:[{date_ad, date_bs, day, public_holiday?, branch_code}]}` | Yes (applied to the distinct-branch subquery) |
| `get_metric_snapshot` | `app/tools/copomis_tools.py:297-329` | `metric_name`, `branch_code?`, `date?`, `from_date?`, `to_date?` | `copomis_data_service.py:175-220`: `SELECT TOP 50 <SNAPSHOT_COLUMNS> FROM vw_MetricSnapshot` | JSON list of per-branch rows | Yes |
| `get_balance_trend` | `copomis_tools.py:332-365` | `head_code?`, `financial_category?`, `branch_code?`, range | `copomis_data_service.py:259-301`: `TOP 50 <TREND_COLUMNS> FROM vw_BalanceTrend` | JSON list | Yes |
| `get_total_balance` | `copomis_tools.py:368-396` | `branch_code?`, `date?` | `copomis_data_service.py:224-255`: `SUM(bal_current)` of `90.%` heads per branch | `{definition, date_ad, total_balance, by_branch?}` | Yes |
| `get_ratio_snapshot` | `copomis_tools.py:399-427` | `branch_code?`, `date?`, range | `copomis_data_service.py:305-338`: `TOP 50 * FROM vw_RatioSnapshot` | JSON list of stored per-branch ratios | Yes |
| `get_anomalies` | `copomis_tools.py:430-462` | `date?`, range, `financial_category?`, `branch_code?`, `min_zscore` (2.0) | `copomis_data_service.py:342-381`: `TOP 50 * FROM vw_Anomalies` | JSON list | Yes |
| `get_cagr` | `copomis_tools.py:465-494` | `metric_name`, `branch_code?`, `period_years?` | `copomis_data_service.py:385-411`: `TOP 50 * FROM vw_CAGR WHERE cagr_pct IS NOT NULL` | JSON list (per branch) or `NOT_APPLICABLE` text for flow metrics | Yes |
| `get_account_info` | `copomis_tools.py:497-529` | `head_code?`, `financial_category?`, `financial_subcategory?`, `name_contains?` | `copomis_data_service.py:415-453`: `TOP 50 * FROM DIM_ACCOUNT_HEAD` | JSON list of head metadata | **No branch filter** (metadata); user context still required for the client DB |
| `get_date_info` | `copomis_tools.py:532-569` | `date_ad?`, `date_bs?`, `year_bs?`, `fiscal_year_bs?`, `month_name_bs?` | `copomis_data_service.py:744-791`: `TOP 50 * FROM DIM_DATE ORDER BY date_ad DESC` | JSON list of date rows, `UNKNOWN_MONTH` text, or `INVALID_INPUT` error | **No branch filter**; user context required |
| `generate_analytical_chart` | `app/tools/analytics_tools.py:50-86` | `chart_type`, `title`, `x_label`, `y_label`, `series[]` | none (Plotly) | `CHART_SVG:<svg>` or `Error ...` text | Not applicable (no user context needed) |

Which node binds which tools (tuples passed to `prepare_executor_call`):

| Node (file:line of tuple) | Tools |
|---|---|
| `app/agent/nodes/balance_executor_node.py:60` `BALANCE_TOOLS` | get_account_balance, get_head_breakdown, get_metric_totals, get_account_info, get_balance_trend, get_date_info, get_total_balance, generate_analytical_chart |
| `app/agent/nodes/trend_executor_node.py:59` `TREND_TOOLS` | get_largest_changes, get_metric_series, get_metric_totals, get_ratio_series, get_account_info, get_balance_trend, get_date_info, generate_analytical_chart |
| `app/agent/nodes/ratio_executor_node.py:55` `RATIO_TOOLS` | get_ratio_series, get_ratios, get_date_info, get_ratio_snapshot, generate_analytical_chart |
| `app/agent/nodes/anomaly_executor_node.py:59` `ANOMALY_TOOLS` | get_anomaly_summary, get_largest_changes, get_metric_series, get_account_info, get_anomalies, get_balance_trend, get_date_info, generate_analytical_chart |
| `app/agent/nodes/comparison_executor_node.py:60` `COMPARISON_TOOLS` | get_account_balance, get_head_breakdown, get_metric_series, get_metric_totals, get_ratios, get_account_info, get_cagr, get_date_info, generate_analytical_chart |
| `app/agent/nodes/validation_executor_node.py:57` `VALIDATION_TOOLS` | check_data_coverage, check_reconciliation, get_head_breakdown, get_metric_totals, get_account_info, get_date_info |
| `app/agent/nodes/report_orchestrator_node.py:63` `REPORT_TOOLS` | get_head_breakdown, get_metric_series, get_metric_totals, get_ratios, get_date_info, get_total_balance, generate_analytical_chart |
| `app/agent/nodes/date_resolver_node.py:57` | get_date_info only |

Note: `get_metric_snapshot` is in `all_tools` (so the tool execution node can run it) but no
executor tuple binds it today.

---

## 4. How each feature is implemented

### 4.1 Balance, deposit and loan lookups

* **"What is my balance?"** -> `get_total_balance` (`copomis_tools.py:368-396`).
  1. `_scoped_service` gives the service and the branch filter (377).
  2. `get_group_balance(TOTAL_BALANCE_GROUP="90", date, branches)` (378-380) runs
     `SELECT date_ad, branch_code, SUM(bal_current) ... FROM vw_BalanceTrend WHERE head_code LIKE '90.%' ...
     GROUP BY date_ad, branch_code` (`copomis_data_service.py:241-253`). Only sub-heads are summed;
     the group's own roll-up row `90` is not matched by `90.%`, so nothing is counted twice.
  3. No date -> `date_ad = (SELECT MAX(date_ad) FROM vw_BalanceTrend)` (247).
  4. The tool adds the per-branch balances in Python (386) and returns the YAML definition text.
* **"Total deposits / total loans"** -> `get_metric_totals(["Total Deposits", "Total Loans"])`
  (`summary_tools.py:340-371`) -> `CopomisDataService.get_metric_totals`
  (`copomis_data_service.py:486-516`). The metric values themselves were precomputed by the ETL
  (`AGG_DAILY_METRICS`) using the YAML formula (`30.*` for deposits, `110.*` for loans).
* **Specific product ("child saving")** -> `get_account_balance` (`summary_tools.py:491-539`) ->
  `get_account_balances` (`copomis_data_service.py:610-642`, `head_name_clean LIKE '%child saving%'`).
  If both a group head and its sub-heads match, `_matched_parent` (542-547) marks the sub-heads
  `part_of` the group and they are not added to `total` again (512-517).
* **Composition of deposits** -> `get_head_breakdown("30")` (`summary_tools.py:446-488`): leaf
  heads only, with `share_pct`.
* **Raw rows of one head over time** -> `get_balance_trend` (`copomis_tools.py:332-365`).

### 4.2 Ratios (CD ratio etc.)

* `RATIO_FORMULAS` (`copomis_data_service.py:72-81`) defines 8 ratios as numerator metric /
  denominator metric x 100. The CD ratio is `loan_to_deposit` = Total Loans / Total Deposits.
* `get_ratios` (`summary_tools.py:577-610`):
  1. Checks names (`_check_ratio_names`, 567-574): `staff_expense_ratio` and `interest_income_ratio`
     are refused as "no data"; unknown names are refused with the list of valid ones.
  2. Collects every metric the ratios need (595) and gets their **summed** totals with
     `get_metric_totals` (597).
  3. `_ratio_values` (550-564) divides the sums (`_pct`). Ratios from sums are correct for several
     branches together; averaging per-branch ratios would not be.
  4. `by_branch=True` repeats with per-branch totals (604-607).
* `get_ratio_series` (`summary_tools.py:613-656`): one `get_metric_series` for the numerator and one
  for the denominator, matched by period, divided (639-643).
* `get_ratio_snapshot` (`copomis_tools.py:399-427`) returns the stored per-branch ratios from
  `vw_RatioSnapshot` (computed by `sp_RefreshDailyRatios`). It includes columns
  (`staff_expense_ratio`, `interest_income_ratio`, `net_interest_income`, `*_chg_30d`) that the
  summary tools do not offer. For multi-branch users, rows are per branch, not combined.

### 4.3 Trends and time series

* `get_metric_series` (`summary_tools.py:374-406`) -> `CopomisDataService.get_metric_series`
  (`copomis_data_service.py:518-548`):
  1. `granularity` must be a key of `PERIOD_EXPRESSIONS` (529-531). The period label SQL is a
     constant from code, never user text.
  2. CTE `daily`: per date, `SUM(metric_value)` over the allowed branches, labelled with its period
     (537-539). `bs_month` uses `DIM_DATE.year_bs`/`month_bs` -> `'2081-04'`.
  3. CTE `ranked`: `ROW_NUMBER() OVER (PARTITION BY period ORDER BY date_ad DESC)`; keeps `rn = 1`,
     i.e. the **last day with data in each period** (540-543). So a period's value is its
     closing value, not an average.
  4. The tool adds change from the previous point (`_with_changes`, 171-193), BS month names
     (`_bs_month_label`, 164-168), and a summary (`_series_summary`, 196-210).
  5. Flow metrics get `FLOW_SERIES_NOTE` (402-403): each value is a running total since Shrawan 1.
* Granularity default is `bs_month` (`summary_tools.py:38-39`), because a month in a Nepali bank is
  a Nepali month. English month only when the user names one.
* `get_largest_changes` (`summary_tools.py:409-443`, service 550-579) uses `LAG(value) OVER (ORDER BY date_ad)`
  on daily totals to rank the biggest day-over-day moves.
* Head-level trends with rolling stats (avg_30d/90d, z-score, trend direction/slope, 12-month
  high/low) come from `get_balance_trend` (`copomis_tools.py:332-365`); the stats are precomputed
  in `AGG_ROLLING_STATS`.

### 4.4 Anomaly detection

Anomalies are **precomputed in the database**, not in Python.

* `vw_Anomalies` (`database/views/vw_Anomalies.sql`) labels each row:
  `ABS(zscore_30d) > 2` -> `STATISTICAL_OUTLIER`, else `is_12m_high` -> `12M_HIGH`, else
  `is_12m_low` -> `12M_LOW` (lines 13-17), and only keeps rows matching one of those (26-28).
* `get_anomaly_summary` (`summary_tools.py:659-700`, service `copomis_data_service.py:644-676`):
  validates `anomaly_type` (652-653), counts per type (666-668), returns the top N of the chosen
  type by `ABS(zscore_30d)` (669-674). Leaf heads only (`ah.is_leaf = 1`). The tool docstring
  warns that with only one year of history most heads are `12M_HIGH`, so prefer
  `STATISTICAL_OUTLIER` (671-672).
* `get_anomalies` (`copomis_tools.py:430-462`, service 342-381): raw rows with
  `zscore_30d >= min OR zscore_30d <= -min` (360-361).

### 4.5 Branch comparison

* `get_metric_totals(..., by_branch=True)` groups by `branch_code` too
  (`copomis_data_service.py:509`) so each branch gets its own row.
* `get_ratios(..., by_branch=True)` gives each branch's ratio (`summary_tools.py:604-607`).
* `get_total_balance` returns `by_branch` whenever more than one branch has rows
  (`copomis_tools.py:388-391`).
* The comparison executor binds these plus `get_cagr` and `get_metric_series`
  (`comparison_executor_node.py:60`). A user can only compare branches they are allowed to see,
  because the branch list is the validated filter.

### 4.6 CAGR / growth

* `get_cagr` (`copomis_tools.py:465-494`):
  1. If the metric is a **flow** (YAML `kind: flow`), it returns `FLOW_CAGR_REPLY` (102-110) without
     querying: a running total that restarts at zero on Shrawan 1 has no meaningful compound
     growth; the model is told to use `get_metric_totals.change_yoy` instead.
  2. Otherwise `CopomisDataService.get_cagr` (`copomis_data_service.py:385-411`) reads `vw_CAGR`
     (from `AGG_CAGR`, filled by `sp_RefreshCAGR`) with `cagr_pct IS NOT NULL` (longer periods are
     empty without enough history). Rows include `beginning_date_ad`, `beginning_value`, `date_ad`,
     `ending_value`, `period_years`, `cagr_pct`.
  3. Rows are per branch; there is no combined CAGR across several branches.
* Year-on-year and fiscal-year-to-date growth come from `chg_yoy_abs` / `chg_fytd_abs` in
  `vw_MetricSnapshot`, shown by `get_metric_totals` as `change_yoy(_pct)` / `change_fytd(_pct)`.

### 4.7 Summary tool details (running totals, FYTD, % direction)

* **Stock vs flow:** `_metric_row` (`summary_tools.py:143-156`) checks the YAML kind (`_is_flow`, 113-116).
  * Stock: `value`, and for each of `day`, `month`, `yoy`, `fytd`: `change_<p>` and
    `change_<p>_pct`. The previous value is `value - change` (154).
  * Flow (`_flow_row`, 119-140): the stored value **is** a running total since Shrawan 1, so it is
    renamed `fiscal_year_to_date`; `chg_month_abs` becomes `bs_month_to_date` (what came in during
    the BS month so far); `chg_day_abs` becomes `this_day`. Percent changes of a running total
    against its own earlier total are dropped; only `change_yoy` and `change_yoy_pct` are kept.
    `kind` carries `FLOW_ROW_NOTE` (41-45) so the model reads it correctly.
* **% change direction:** `_change_pct` (82-88) divides by `abs(previous)`, so a negative earlier
  value (e.g. a loss) does not flip the sign.
* **Totals across branches** are always computed in SQL (`SUM ... GROUP BY`), never by the model.
* **No data:** `_no_data` (159-161) appends the real data range so the model does not guess a date.
* **Rounding:** 2 decimals for amounts and percents (51-52).

### 4.8 Nepali (Bikram Sambat) month/date handling and fiscal year

* The Nepali fiscal year runs from **Shrawan 1 (month 4)** to the **last day of Ashadh (month 3)**
  of the next BS year; written `YYYY/YY` (e.g. `2081/82`). See `DateInfoInput.fiscal_year_bs`
  (`copomis_tools.py:277-283`).
* The calendar itself lives in the database table `DIM_DATE` (columns used here: `date_ad`,
  `date_bs`, `year_bs`, `month_bs`, `fiscal_year_bs`, `day_name`, `is_public_holiday`,
  `is_month_end_bs`, `month_name_bs`). There is no BS<->AD conversion algorithm in Python.
* `get_date_info` (`copomis_tools.py:532-569`):
  1. Month names in any spelling are converted to a number with `month_number`
     (`app/models/nepali_calendar.py:32-34`); the DB is queried by `month_bs` number, never by
     stored name (`copomis_data_service.py:755`).
  2. Unknown month -> `UNKNOWN_MONTH_REPLY` telling the model to ask the user, not substitute.
  3. `month_bs` must be 1..12 (758-759); `fiscal_year_bs` must fully match `\d{4}/\d{2}` (760-763).
  4. With `year_bs` + month, the tool returns every day of that month that has data; the row with
     `is_month_end_bs` true is the month end (field description, 284-291).
* Series by Nepali month use `PERIOD_EXPRESSIONS["bs_month"]`
  (`copomis_data_service.py:66`) and are labelled `'Shrawan 2081'` by `_bs_month_label`
  (`summary_tools.py:164-168`).
* `app/agent/date_hint.py` (outside scope) uses `month_spellings()` to find BS dates in questions.
* The date resolver node binds only `get_date_info` (`date_resolver_node.py:57`).
* "Today" for the AI is the latest date with data (`get_dynamic_anchor_date`,
  `copomis_data_service.py:825-831`), not the system date.

### 4.9 Metric definitions (metrics.yaml, loader, resolver, sync plan)

**What it is for:** one human-editable file that defines which account heads make up each metric,
so the database figures, the AI's tool descriptions and the prompts always agree.

How metrics map to accounts:

1. `config/metrics.yaml` lists metrics with `add` and optional `subtract` head patterns
   (`30.1` exact leaf, or `30.*` every leaf under group 30).
2. `loader.get_metric_catalog()` (`loader.py:164-167`) reads and validates it once per process. The
   tools use it at import time for names, kinds and descriptions
   (`copomis_tools.py:44-64`, `summary_tools.py:40`). `app/prompts/schema_context` also uses it.
3. `scripts/apply_metrics.py` (outside scope) connects with an admin login, reads the chart of
   accounts and what is stored, and uses:
   * `resolver.resolve_catalog` (`resolver.py:73-77`) to expand patterns into leaf heads with sign
     +1/-1 (rejecting typos, group-total rows, overlaps);
   * `sync_plan.build_sync_plan` (`sync_plan.py:89-117`) to diff file vs DB
     (`DIM_METRIC_GROUP` texts, `MAP_METRIC_ACCOUNT` head mapping); it refuses dropping/renaming a
     stored metric;
   * `sync_plan.metric_totals` (120-127) to show the money impact.
   Dry run by default; `--apply` writes the tables; `--recompute` re-runs `sp_RefreshDailyMetrics`,
   `sp_RefreshDailyRatios`, `sp_RefreshCAGR` per date (`scripts/apply_metrics.py:11-17`).
4. The ETL procedures then compute `AGG_DAILY_METRICS` from `FACT_DAILY_BALANCE` x
   `MAP_METRIC_ACCOUNT`, which `vw_MetricSnapshot` exposes.

`kind` matters at runtime: `flow` metrics change CAGR behaviour (4.6) and summary output (4.7).

### 4.10 Tenancy: data-source selection and refusal

1. The verified token's client id is in the user context (`turn_config.py:66-72`).
2. Every tool call does `get_data_source_resolver().for_client(ctx.client_id)`
   (`copomis_tools.py:152`).
3. `SingleDatabaseResolver.for_client` (`data_source.py:74-82`):
   * client id in `DATA_SOURCE_CLIENT_IDS` (comma list, case-insensitive) -> the one shared
     `DatabaseService`;
   * non-empty client id not in the list -> `UnknownDataSourceError` -> `PermissionError`
     (`copomis_tools.py:153-154`) -> tool returns `ACCESS_DENIED: No data source is configured for client '...'`;
   * **empty client id** -> allowed, uses the shared DB (legacy Streamlit demo path,
     `data_source.py:7-8,80`).
4. If `DATA_SOURCE_CLIENT_IDS` is empty, every non-empty client is refused (fail closed).
5. Quick questions use the same resolver (`app/api/quick_questions_handler.py:108`).
6. All served clients share one database and one engine; there is no `tenant_id` column or
   row-level security in the data tables. DB-per-client is only a seam: replace
   `SingleDatabaseResolver` with a registry (`data_source.py:22-25`).

### 4.11 Branch access control in tools

* `_get_user_context` (`copomis_tools.py:128-146`): **no user context -> `PermissionError` ->
  `ACCESS_DENIED`** for every data tool, including the metadata tools `get_account_info` and
  `get_date_info`. Only `generate_analytical_chart` runs without context.
* `UserContext.get_branch_filter_codes` (`user_service.py:112-129`), called by `_scoped_service`:

| User type | `branch_code` from LLM | Result |
|---|---|---|
| No branches, not all-branch | any/None | `PermissionError` "has no branch rights" (85-88) |
| Single branch | None | `[their branch]` (auto-scoped, 89-91) |
| Single or multi | allowed branch | `[that branch]` |
| Single or multi | not allowed | `PermissionError` + warning log (96-109) |
| Multi-branch | None | all allowed branches (129) |
| All-branch (head office) | None | `None` = no branch condition = every branch of the client's DB (126-127) |
| All-branch | any | `[that branch]` |

* The repository turns the list into bound parameters (`copomis_data_service.py:134-152`).
* Denials are returned to the LLM as text, not raised, so the graph continues and the model tells
  the user it is not allowed.

### 4.12 SQL safety

* **Parameterisation:** every value (dates, names, codes, branch list, limits from validated
  ints) is a SQLAlchemy bound parameter (`:name`) via `text()` (`copomis_data_service.py:162`).
* **Things interpolated with f-strings are all fixed or validated:** view/table names (constants),
  `PERIOD_EXPRESSIONS` (chosen by whitelisted key), `ORDER BY` from a fixed dict
  (`order[direction]`, 562-576), column lists filtered by `^[A-Za-z0-9_]+$` (127-132), `TOP n`
  from ints clamped by `_clamp_limit` / `MAX_TOP_N`, and generated placeholder names.
* **Input validation regexes:** 54-59 (branch, date, head code, group code, metric name, name search).
  `name_contains` cannot hold `%`, `_` or `[`, so it cannot inject LIKE wildcards. `head_code`
  may hold `%` on purpose (LIKE in `get_balance_trend`, 280-281); in other methods it is compared
  with `=`.
* **Read-only:** the class only issues `SELECT`/`WITH ... SELECT`. Read-only is not enforced by the
  code itself; it depends on the database login used by `DatabaseService` having only read rights
  (least privilege). Writes for the conversation log use a separate login
  (`audit_database_service.py:34-54`).
* **No LLM SQL:** there is no tool that accepts SQL text.
* Errors: the tool returns the exception text to the model (e.g. `copomis_tools.py:328-329`,
  `summary_tools.py:109-110`); see Section 5.

### 4.13 Chart generation

Covered in 1.3. Details: `ChartInput` (`analytics_tools.py:36-47`) restricts `chart_type` to a
Literal; `GraphFactory.create_chart` (`graph_factory.py:36-93`) handles pie specially (first series
only, negatives clamped to 0, all-zero -> None); any failure returns None and the tool returns an
`Error ...` string, so a chart problem never breaks the answer. Plotly static export needs the
`kaleido` package installed. `app/services/analytics_service.py` is an older matplotlib/PNG
implementation that nothing uses.

### 4.14 user_service

* `UserService.get_user_context` (`user_service.py:193-221`) reads the **core-banking** tables
  (`USERS`, `USER_RIGHTS_ASSIGN_MAST`, `USER_RIGHTS_ASSIGN_BRANCH`) with `_USER_BRANCH_QUERY`
  (135-156): active users (`STATUS = '1'`), and for each (branch, user) the assignment with the
  latest `EFFECT_DATE`.
* It does not set `client_id` and never sets `all_branches`. In the API the user context comes from
  the auth module / control DB (`app/auth/models.py:50`, `app/auth/sqlserver_directory.py:92`),
  not from `UserService`. `UserService` is used by the Streamlit demo and scripts.
* **Open question (revoked branches):** the query partitions by `BR_CODE, USER_ID` and keeps the
  newest row *per branch*. If a later assignment no longer lists a branch, the older assignment
  that did list it is still the newest row for that branch, so the branch may stay visible. The
  query also does not look at any active/revoked flag on the assignment. This was raised with the
  product owner and is waiting for an answer; do not change it without agreeing the business rule.

### 4.15 Conversation history service and direct turn log service

* `ConversationHistoryService` (`conversation_history_service.py:45-91`): the caller must pass a
  `ConversationOwner(client_id, user_id)` taken from the verified token/session, never from the
  request body. The service adds no filters of its own; the repository scopes by owner. Missing
  and not-yours both give `ConversationNotFoundError` (no ownership leak). Cursor paging uses
  `last_activity_at` of the last item and the "fetch one extra" trick (68-76).
* `DirectTurnLogService` (`direct_turn_log_service.py:41-135`): logs quick questions (zero tokens,
  zero cost, route `<prefix>:<suffix>`) and failed turns (raw message withheld). Never raises; if
  persistence is disabled (`repository is None`) it does nothing (111-112).

---

## 5. Gotchas, known limitations, TODOs, hardcoded values

`grep -i "TODO|FIXME|XXX|HACK"` over the whole scope returns **no matches**. The items below were
found by reading the code.

**Correctness / behaviour**

1. **`get_metric_snapshot` docstring is wrong** (`copomis_data_service.py:185-190`): it says rows
   are summed across branches when no branch is given; the code returns per-branch rows. Use
   `get_metric_totals` for sums.
2. **Row limits silently cut results.** Row tools use `TOP 50` (`DEFAULT_LIMIT`, line 95) ordered
   by date DESC. A range query over many days and branches returns only the newest 50 rows. Then
   `tool_execution_node` trims the output again to `MAX_TOOL_RESULT_ROWS=30` /
   `MAX_TOOL_RESULT_CHARS=12000` (`app/config.py:191-192`, `tool_execution_node.py:125-127`).
   Example: `get_date_info(fiscal_year_bs="2081/82")` returns only the last 50 days of that year.
3. **`vw_Anomalies` threshold is fixed at 2 in the view** (`vw_Anomalies.sql:14,26`).
   `get_anomalies(min_zscore < 2)` cannot return more outliers. With `min_zscore >= 2`, 12-month
   highs/lows that have a small z-score are filtered out by the tool's z-score condition
   (`copomis_data_service.py:360`).
4. **Liquid Assets = Cash & Bank** (`config/metrics.yaml:64-67` and `89-93` both `80.*`, `90.*`), so
   `liquid_assets_to_deposit` equals `cash_to_deposit`. The YAML note says eligibility must be
   configured.
5. **`RATIO_FORMULAS` duplicates `sp_RefreshDailyRatios`** (`copomis_data_service.py:69-81`) and
   uses metric names that must exist in `metrics.yaml`. Renaming a metric breaks ratios silently
   (they return null `value_pct`). Keep all three in step.
6. **`UNAVAILABLE_RATIOS`** (`summary_tools.py:59`) names ratios that exist only in
   `vw_RatioSnapshot`; `get_ratio_snapshot` still returns those columns.
7. **`get_head_breakdown` lists at most 30 heads** (`MAX_LISTED_ITEMS`, `summary_tools.py:467`)
   although its field description says "max 50" (279).
8. **CAGR is per branch only**; there is no combined CAGR across a user's branches.
9. **Week periods** (`copomis_data_service.py:64`): `DATEADD(week, DATEDIFF(week, 0, d), 0)` labels
   each week by a Monday date, but SQL Server's `DATEDIFF(week, ...)` counts Sunday boundaries,
   so a Sunday is grouped with the following Monday-Saturday. Be aware when explaining weekly figures.
10. **`_DATE_PATTERN` checks format only** (`2025-13-45` passes the regex and fails in SQL Server).
11. **`get_metric_series` service default granularity is `"month"`** (line 521) while the tool
    default is `bs_month` (`summary_tools.py:39`). Callers outside the tool get English months.

**Tenancy / security**

12. **Empty `client_id` is not refused** (`data_source.py:80`). This keeps the legacy Streamlit demo
    working. Any new entry point must always put a real client id from a verified token into the
    user context, or it will reach the shared DB.
13. **One shared engine for all clients** (`database_service.py:38`, `data_source.py:89`). No
    row-level tenant column. Adding a second client with different data needs a real resolver.
14. **`get_dynamic_anchor_date` / `get_data_range_note` are not tenant- or branch-aware**
    (`copomis_data_service.py:799-822` uses `CopomisDataService()` with the default engine and
    `MIN/MAX` over all branches). Fine with one DB; revisit with per-client DBs. If the DB is down,
    the anchor date falls back to the **server's system date** (831), which may be far from the
    data's dates.
15. **Global cache without a lock** (`copomis_data_service.py:795-796`); harmless races only.
16. **Exception text goes to the LLM** (e.g. `copomis_tools.py:328-329`, `summary_tools.py:109-110`).
    A database error message (object names, driver text) can be shown to the model and possibly
    echoed to the user. Consider a generic message plus a log entry.
17. **`_execute` logs full SQL text on error** (`copomis_data_service.py:167-170`), not the
    parameters. Fine, but keep it that way (parameters may carry user text).
18. **Read-only is a database permission, not code.** Make sure the `SQL_USER` login has only
    `SELECT` on the views/dimensions. Never point it at an admin/`sa` login in production.
19. **Revoked-branch question in `UserService`** (Section 4.14).
20. `UserService.get_user_context` does not set `client_id` (`user_service.py:208-212`).

**Hard-coded values (all are named constants unless noted)**

* Limits: `DEFAULT_LIMIT=50`, `MAX_LIMIT=200`, `MAX_TOP_N=50` (`copomis_data_service.py:85,95-96`);
  `DEFAULT_TOP_N=10`, `MAX_LISTED_ITEMS=30` (`summary_tools.py:53-54`); `TOP {MAX_TOP_N}` in
  `get_account_balances` (634).
* Reconciliation tolerance: literal `Decimal("0.01")` at `summary_tools.py:725`
  (`RECONCILIATION_TOLERANCE` at `copomis_data_service.py:86` is unused).
* Default `min_zscore=2.0` (`copomis_tools.py:231-234,437`; `copomis_data_service.py:349`).
* Anomaly type list (`copomis_data_service.py:652`) must match the view's labels.
* Example metric names in `MetricSnapshotInput.metric_name` description (`copomis_tools.py:177`)
  and group codes in `BreakdownInput.group_code` description (`summary_tools.py:276`) are free
  text and can drift from `metrics.yaml`.
* Chart size 800x500 (`graph_factory.py:88`).
* No hard-coded calendar dates exist in the scoped files.

**Vendor-specific SQL (SQL Server only)** — all inside `copomis_data_service.py` and `user_service.py`:
`SELECT TOP n` (everywhere), `CONVERT(VARCHAR, date, 23)` and `DATEADD/DATEDIFF(week, ...)`
(63-65), `CONCAT`/`RIGHT`/`CAST` (66), `ROW_NUMBER() OVER` (541, `user_service.py:142-145`), `LAG`
(573), `STRING_AGG` (`user_service.py:176`), `mssql+pyodbc` URL with `TrustServerCertificate=yes`
(`database_service.py:44-47`). Porting to another database means a new repository implementation.

**Dead / stale code**

* `app/services/analytics_service.py` and `app/models/tags.py` are not used.
* `app/tools/__init__.py:5-6` docstring describes an old tool order.
* `analytics_tools.py:76` uses pydantic v1 `s.dict()` (deprecated in v2; `model_dump()` is the
  replacement).

**Charts, needs verification:** the chart tool's output goes through `limit_tool_output` with a
12000-character cap (`tool_execution_node.py:125-127`) like any tool result, and an 800x500 Plotly
SVG is usually larger than that. The API only sends a `chart` event when a node's `final_output`
starts with `CHART_SVG:` (`app/api/main.py:366`). Before relying on charts in production, check
end-to-end that full SVGs reach the client (this part of the flow is outside this document's scope).

**LLM-facing text:** docstrings of `@tool` functions and the `Field(description=...)` of every
input schema are sent to the model. Changing them changes model behaviour; re-run the golden /
trace tests after any change (`copomis_tools.py:26-28`, `analytics_tools.py:17-19`).

---

## 6. "How do I..." recipes

### 6.1 Add a new tool

1. Decide the layer: a query that returns one finished answer belongs in `summary_tools.py`; raw
   rows in `copomis_tools.py`.
2. Add a repository method to `CopomisDataService` (`app/services/copomis_data_service.py`):
   * validate every input with the existing helpers (`_validate_date`, `_validate_branch_code`,
     `_validate_head_code`, `_validate_metric_names`, the group/name regexes);
   * build conditions with bound params only (`params["x"] = value`, `"col = :x"`);
   * apply the branch filter with `_apply_branch_filter(conditions, params, branch_code, column=...)`;
   * use `_date_condition` / `_range_conditions` for dates; clamp any `TOP n`;
   * run with `self._execute(query, params)`.
3. Add a pydantic input schema and the `@tool` function. **Always** start with
   `service, branches = _scoped_service(branch_code, config)` (or `_data_service(_get_user_context(config))`
   for data that is truly not branch-sensitive) and accept `*, config: RunnableConfig = None`.
   In `summary_tools.py`, wrap the body in `_run(action)`; in `copomis_tools.py` follow the
   `try/except PermissionError` pattern.
4. Return a small JSON string; return `_no_data()` / `ERROR_NO_DATA_FOUND` text when empty.
5. Append the tool to `summary_tools` (781-792) or `copomis_tools` (574-583) so it joins
   `all_tools` (otherwise `tool_execution_node` reports it as unknown).
6. Bind it in the executor node tuple(s) that should use it (Section 3) and update that node's
   prompt in `app/prompts/` if needed.
7. Add tests next to `tests/test_summary_tools.py` / `tests/test_tenancy.py`, including a "no user
   context -> ACCESS_DENIED" and a "branch not allowed" case.

### 6.2 Add a new metric

1. Edit `config/metrics.yaml`: add an entry with `name` (letters, spaces, `&` only), `kind`
   (`stock` or `flow`), one-line `description`, optional `note`, `add` patterns and optional
   `subtract`. Use `NN.*` for a whole group; never the group's own code (it is refused).
2. Dry run (changes nothing): `python -m scripts.apply_metrics`. Read the plan and money impact.
3. Apply and recompute: `python -m scripts.apply_metrics --apply --recompute`
   (`--from-date YYYY-MM-DD` to limit). Needs the admin SQL login used by `scripts/admin_db.py`.
4. Restart the service (the catalog is cached per process, `loader.py:164`). The new name then
   appears in tool descriptions and prompts automatically.
5. If a ratio should use it, add it to `RATIO_FORMULAS` (`copomis_data_service.py:72-81`) **and** to
   `sp_RefreshDailyRatios`, so stored and computed ratios match.
6. Renaming or removing a metric is not supported (`sync_plan.py:96-101`); the script refuses it.

### 6.3 Point a client to a data source

* **Same shared database (today):** add the client id to the `DATA_SOURCE_CLIENT_IDS` setting
  (comma separated, case-insensitive) in the environment, then restart (the resolver is
  `lru_cache`d, `data_source.py:85`). Without this, every tool call for that client returns
  `ACCESS_DENIED: No data source is configured for client '...'`.
* **Separate database per client (future):** write a new class implementing `DataSourceResolver`
  (`data_source.py:48-53`) that maps client id -> its own `EngineProvider` (e.g. a dict of engines
  built with `build_connection_url`) and raises `UnknownDataSourceError` for unknown clients; return
  it from `get_data_source_resolver`. Callers do not change. Also make `_load_date_range`
  (`copomis_data_service.py:799-822`) per client, because it currently uses the default engine.
  Do not take the client id from the request body or headers, only from the verified token.

### 6.4 Change a SQL query safely

1. Keep the query in `CopomisDataService`; tools must not contain SQL.
2. Never put a user/LLM value into the SQL string. Use `:param` and `params[...]`. Only constants,
   whitelisted keys (like `PERIOD_EXPRESSIONS`, the `order` dict), validated ints and generated
   placeholder names may be formatted into the string.
3. Keep the branch filter (`_apply_branch_filter`) on the right alias (`m.`, `bt.`, `a.`, `pb.`)
   for joined queries; a missing filter leaks other branches.
4. Keep `TOP n` with a clamped int.
5. If you need a new view column, change the view in `database/views/` (it is deployed separately)
   and, for row tools, add the column to `SNAPSHOT_COLUMNS` / `TREND_COLUMNS`
   (`copomis_tools.py:68-98`) if the model should see it.
6. Remember SQL Server syntax (Section 5); keep vendor-specific expressions inside the repository.
7. Run `tests/test_summary_tools.py`, `tests/test_tenancy.py` and the golden/trace scripts, and test
   once with a single-branch, a multi-branch and an all-branch user.
