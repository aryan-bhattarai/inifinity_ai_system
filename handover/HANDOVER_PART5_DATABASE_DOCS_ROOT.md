# Handover Part 5: Database, documentation, data files and root files

> **Part 5 of the INFINITY AI handover.** Start with [HANDOVER.md](HANDOVER.md) for the overview, the feature map
> and the list of risks. Line numbers refer to git commit `9c987d9` (2026-12-08); if the code has changed since,
> search for the function or class name shown next to the line number.

Scope of this part: everything under `database/`, `docs/`, `data/`, `deploy/`, `.streamlit/`, and the files in the repository root (scripts, config, `streamlit_app.py`). Line numbers come from reading each file with line numbers (`cat -n`). Paths are relative to the repository root.

---

## 1. Data model in plain language

### 1.1 Where the numbers come from

1. **The raw source is one wide table, `dbo.COPOMIS_LLM`**, in the SQL Server database `INFINITY_120_001` (server `192.168.50.62`, port 1433). The core-banking system (COPOMIS) dumps into it. There is one row per **date x branch x account head** (a ledger line such as "30.1 SAVING DEPOSIT"). The ETL uses these columns: `ENG_DATE` (Gregorian date), `NEP_DATE` (Nepali/BS date), `BR_CODE`, `BR_NAME`, `HEAD_NAME` (code + name in one string, e.g. `"30.1 SAVING ..."`), `CS` (sort key), `ITEM` (`YES` = leaf line), `SHOW_TOTAL` (`YES` = group total line), `BAL_CURRENT`, `BAL_CURRENT_DR`, `BAL_CURRENT_CR`, `BAL_PREV_MONTH`, `BAL_PREV_YEAR`, `BAL_THIS_MONTH`, `INCR_DECR_BAL`. `NEP_MONTH` exists but is **no longer used** because it is wrong (see migration 6).
   - **Nothing in this repository loads `COPOMIS_LLM`.** It is filled from outside, by the core-banking side. Nothing in the repo schedules the refresh either (see 1.4).
2. **The ETL script** `database/migration/1_master_etl.sql` copies the new rows from `COPOMIS_LLM` into a **star schema** (dimensions plus one fact table). It only adds rows that are missing, so you can run it again safely.
3. **Four stored procedures** compute, for one date at a time, the **pre-calculated tables** (`AGG_*`): metric totals with changes, rolling statistics, ratios and CAGR. The rule is "the database computes, the AI explains" (`docs/agent_tools.md:3`).
4. **Five views** (`vw_*`) join the `AGG_*` and fact tables to the dimensions, adding readable names and dates. **The application reads only these views and three dimension tables.** It never reads `COPOMIS_LLM`, `FACT_DAILY_BALANCE` or the `AGG_*` tables directly.

### 1.2 Tables (from `database/schema/star_schema_design.sql`)

| Table | Kind | Grain (one row per...) | What it holds |
|---|---|---|---|
| `DIM_ACCOUNT_HEAD` | dimension | account head (ledger line) | code (`head_code`, e.g. `30.1`), name, sort key, parent link (`parent_id`), leaf/group flags, `financial_category` (ASSET/LIABILITY/EQUITY/INCOME/EXPENSE/OTHER), `financial_subcategory`, `is_cumulative_fy` (1 = income/expense that restarts each fiscal year, a "flow"; 0 = a balance, a "stock") |
| `DIM_BRANCH` | dimension | branch | `branch_code` (`001`...), `branch_name` |
| `DIM_DATE` | dimension | calendar day | `date_id` as `YYYYMMDD` int, Gregorian parts, Nepali BS parts (`date_bs`, `year_bs`, `month_bs`, `day_bs`, `month_name_bs`), `fiscal_year_bs` (e.g. `2081/82`; the Nepali fiscal year runs Shrawan 1 to end of Ashadh), flags `is_fiscal_year_start`, `is_fiscal_year_end`, `is_month_end_bs` |
| `DIM_METRIC_GROUP` | dimension | business metric | the 15 named metrics ("Total Deposits", "Total Loans", "Net Profit", ...), description, `calculation_rule` (`SUM`/`NET`), guardrail note |
| `MAP_METRIC_ACCOUNT` | bridge | metric x account head | which leaf heads make up each metric, with `sign_multiplier` +1/-1 (for "net" metrics such as Net Interest Income) |
| `FACT_DAILY_BALANCE` | fact | date x account head x branch (unique constraint `UQ_DAILY_BALANCE`) | the balances copied from `COPOMIS_LLM` |
| `AGG_DAILY_METRICS` | aggregate | date x branch x metric | metric value plus pre-computed day / BS-month / year-on-year / fiscal-year-to-date changes (absolute and %) |
| `AGG_ROLLING_STATS` | aggregate | date x account head x branch | 7/30/90/365-row averages, std-devs, z-scores, 365-row min/max, 12-month high/low flags, coefficient of variation |
| `AGG_RATIO_DAILY` | aggregate | date x branch | ratios such as loan-to-deposit (CD ratio), expense-to-income |
| `AGG_CAGR` | aggregate | as-of date x metric x branch x period (1/3/5 years) | beginning and ending value, beginning date, CAGR % |

Other tables in the same database that this repository touches:

| Table | Created by | Used by |
|---|---|---|
| `dbo.conversation_turns` | `database/migration/3_conversation_log.sql` + `4_...` | the API writes one row per chat turn (audit writer login) and reads history (reader login) |
| `control.client`, `control.app_user`, `control.user_branch_right` | `database/control/001_control_schema.sql` | login: who may sign in, branch rights (covered in detail in the auth part) |
| `USERS`, `USER_RIGHTS_ASSIGN_MAST`, `USER_RIGHTS_ASSIGN_BRANCH`, `USER_RIGHTS_ASSIGN_ROLE`, `USER_GROUP` | core-banking system (not this repo) | legacy user list; read by `app/services/user_service.py` and `scripts/provision_demo.py`; ad-hoc queries in `database/scripts/user_script.sql` |

### 1.3 Views the AI reads

| View | Built from | Answers |
|---|---|---|
| `vw_MetricSnapshot` | `AGG_DAILY_METRICS` + dims | "What is X on date Y?", with day/month/YoY/FYTD changes. Also used by quick questions q1 to q4. |
| `vw_BalanceTrend` | `FACT_DAILY_BALANCE` + `AGG_ROLLING_STATS` (left join) + dims | balance of a single account head over time |
| `vw_RatioSnapshot` | `AGG_RATIO_DAILY` + dims | stored ratios per branch |
| `vw_Anomalies` | `FACT_DAILY_BALANCE` + `AGG_ROLLING_STATS` (inner join) + dims, filtered | rows with abs(z-score 30) > 2 or 12-month high/low |
| `vw_CAGR` | `AGG_CAGR` + dims | CAGR with beginning and ending dates |

What the application's least-privilege login may read (`scripts/create_app_login.py:53-63`): the five views, `DIM_ACCOUNT_HEAD`, `DIM_DATE`, `DIM_BRANCH`, and `dbo.conversation_turns`. The views work without rights on the base tables because SQL Server "ownership chaining" applies (same owner `dbo`). The ratio tool in the app recomputes ratios from summed metrics (`app/services/copomis_data_service.py:69-80`, "the formulas of sp_RefreshDailyRatios") so that totals over several branches are correct; `vw_RatioSnapshot` is used only for the row tool.

### 1.4 Order of execution

**A. Fresh database (one time), as a DBA/owner login:**

1. Make sure `dbo.COPOMIS_LLM` exists and has data (external).
2. `database/schema/star_schema_design.sql`: creates the 10 tables. It already contains `AGG_CAGR.beginning_date_id` (`:233`), so migration 5 is then a no-op.
3. `database/migration/1_master_etl.sql`: loads the dimensions, seeds the 15 metrics and their mapping (only when empty), loads the fact table.
4. `database/migration/2_fix_metric_mappings.sql`: marked "HISTORICAL, already applied". **On a brand-new database its step 1 (reclassify 100.x heads as ASSET/Investments) is still needed**, because the ETL's `LIKE '10%'` test (`1_master_etl.sql:91`) runs before the `LIKE '100%'` test (`:100`), so 100.x heads are still classified as EQUITY / "Share Capital". Its mapping steps should be done with `scripts.apply_metrics` instead (see step 8). Confirm with the team before running it.
5. `database/migration/3_conversation_log.sql`, then `4_conversation_log_client.sql` (conversation log + tenant column). `5_cagr_beginning_date.sql` and `6_dim_date_month_names.sql` are idempotent and harmless on a fresh database.
6. `database/control/001_control_schema.sql` (or let `python -m scripts.provision_demo` apply it in development).
7. The 4 stored procedures in `database/stored_procedure/` and the 5 views in `database/views/` (all `CREATE OR ALTER`; any order among themselves, but after the tables).
8. `python -m scripts.apply_metrics --apply --recompute`: replaces the seeded mapping with the formulas in `config/metrics.yaml` (the master copy, see `docs/metrics_formula_guide.txt`) and recomputes metrics, ratios and CAGR for every date. This script uses the admin login (`scripts/admin_db.py`).
9. `python -m scripts.run_all_aggregations` if rolling stats are also needed for all dates (it runs all four procedures for every date in ascending order). **Note:** it connects with the normal app settings (`SQL_USER`, via `DatabaseService`, `scripts/run_all_aggregations.py:71`), not the admin login, so it fails if `SQL_USER` is the read-only `infinity_app_reader`. Run it with a `.env` whose `SQL_USER` can execute procedures and write.
10. `python -m scripts.create_app_login`: creates `infinity_app_reader` and `infinity_audit_writer` with least privilege.

**B. Every day, after the new COPOMIS dump has landed in `COPOMIS_LLM`:**

1. Run `database/migration/1_master_etl.sql` again (it only inserts new dates, branches, heads and fact rows).
2. For the new date `D`, in this order (each later step reads the earlier step's output):
   ```sql
   EXEC sp_RefreshDailyMetrics  @target_date = 'D';  -- needs earlier dates already in AGG_DAILY_METRICS
   EXEC sp_RefreshRollingStats  @target_date = 'D';  -- independent of metrics (reads the fact table)
   EXEC sp_RefreshDailyRatios   @target_date = 'D';  -- reads AGG_DAILY_METRICS
   EXEC sp_RefreshCAGR          @target_date = 'D';  -- reads AGG_DAILY_METRICS
   ```
3. **Nothing in the repository does this automatically.** The comment `sp_RefreshDailyMetrics.sql:1` says "runs daily after the COPOMIS dump", but there is no SQL Agent job, cron or script for the daily step. The inheriting team must create one (e.g. a SQL Server Agent job that runs the ETL and then the four procedures for `CAST(GETDATE() AS DATE)` or for every date newer than the last one in `AGG_DAILY_METRICS`). `scripts/run_all_aggregations.py` recomputes *all* dates and is slow; it has no `--from-date` option (only `scripts.apply_metrics --recompute --from-date` has one, and that one skips rolling stats).
4. Dates must be processed **in ascending order**: the day and month comparisons in `sp_RefreshDailyMetrics` look up earlier rows in `AGG_DAILY_METRICS`. If an old date is recomputed, later dates keep their old comparison values until they are recomputed too.

**C. After changing a metric formula:** edit `config/metrics.yaml`, then `python -m scripts.apply_metrics` (dry run), then `--apply --recompute` (see `docs/metrics_formula_guide.txt`).

### 1.5 Known data-model limitations (verified in the SQL)

- `AGG_RATIO_DAILY.staff_expense_ratio`, `interest_income_ratio`, `loan_to_deposit_chg_30d`, `expense_to_income_chg_30d` are **never filled** by `sp_RefreshDailyRatios` (its INSERT list at `:28-33` omits them), so they are always NULL. `docs/agent_tools.md:42-43` says the same.
- `AGG_ROLLING_STATS.trend_direction_30d` and `trend_slope_30d` are **never filled** by `sp_RefreshRollingStats` (INSERT list `:23-30`), so `vw_BalanceTrend` always shows NULL for them.
- `DIM_DATE.fiscal_quarter`, `is_business_day`, `is_public_holiday` are never set by the ETL (only defaults).
- "7d/30d/90d/365d" in rolling stats are counts of **stored rows**, not calendar days (`ROWS BETWEEN n PRECEDING`), so gaps in the data stretch the window.
- CAGR looks for a beginning value within about +-1 month of exactly N years back using `YYYYMMDD` integer arithmetic (`sp_RefreshCAGR.sql:36`). The data starts on 2024-07-16 (`5_cagr_beginning_date.sql:7`), so only 1-year CAGR has values today.
- There are no foreign keys from the `AGG_*` tables to `DIM_DATE` / `DIM_BRANCH`; `AGG_CAGR` has none at all.
- `DIM_ACCOUNT_HEAD.head_code` has no unique constraint; the ETL deduplicates on `head_name_clean` only (`1_master_etl.sql:136-139`) but its `SELECT DISTINCT` also includes `HEAD_NAME`, `CS`, `ITEM`, `SHOW_TOTAL`. If one head ever appears with two different `CS`/flag values, two rows are inserted, the fact join (`:320`) then doubles rows and the unique constraint fails, so the whole ETL rolls back. `database/scripts/select_script.sql:23-26` is a check query for exactly this.
- `hierarchy_path` is only `'/' + head_code` (`1_master_etl.sql:87`), not a real full path.

---

## 2. `database/` folder, file by file

All SQL is **Microsoft SQL Server T-SQL** (uses `IDENTITY`, `DATETIME2`, `FORMAT`, `TRY_CAST`, `CREATE OR ALTER` (SQL Server 2016 SP1+), `OUTER/CROSS APPLY`, `STRING_SPLIT` (2016+), `STRING_AGG` (2017+), `ISJSON` (2016+), `THROW`, `RAISERROR`, `sys.*` catalog views, `msdb`). None of it is portable to another database engine without rewriting, which matters for the AGENTS.md rule "database implementation must remain abstract".

### `database/schema/star_schema_design.sql` (241 lines)

**Purpose:** creates the star schema (10 tables, 2 indexes). Run once, as owner/DBA.

| Lines | Object/Section | What it does |
|---|---|---|
| 1 | `USE [INFINITY_120_001]` | hard-coded database name |
| 3-29 | `DIM_ACCOUNT_HEAD` | account heads: code, name, cleaned name, sort key, self-referencing `parent_id` (`:11`), `is_leaf`, `is_group_total`, `hierarchy_path`, category/subcategory, `is_cumulative_fy`; `hierarchy_level` and `normal_balance_side` are commented out (`:12`, `:23`) |
| 32-38 | `DIM_BRANCH` | branch code (unique) and name |
| 41-71 | `DIM_DATE` | `date_id` YYYYMMDD primary key; Gregorian fields; BS fields; fiscal-year fields; business-day/holiday flags |
| 75-84 | `DIM_METRIC_GROUP` | named metrics, unique `metric_name`, `calculation_rule` default `SUM` |
| 86-93 | `MAP_METRIC_ACCOUNT` | metric-to-head mapping with `sign_multiplier`; PK (metric, head) |
| 95-117 | `FACT_DAILY_BALANCE` | balances per date/head/branch, FKs to 3 dims, unique (date, head, branch) at `:116` |
| 119-126 | indexes `IX_FACT_DATE_HEAD`, `IX_FACT_HEAD_DATE` | covering indexes (include `bal_current`, `branch_id`) |
| 129-159 | `AGG_DAILY_METRICS` | value + prev day / prev month end / prev year / FY opening values and their abs/% changes; PK (date, branch, metric) |
| 162-196 | `AGG_ROLLING_STATS` | rolling averages, std-devs, z-scores (note column `ZSCORE_90D` in upper case at `:180`), extremes, CV, trend columns |
| 199-223 | `AGG_RATIO_DAILY` | 11 ratios + 2 "chg_30d" columns; PK (date, branch) |
| 226-239 | `AGG_CAGR` | CAGR per as-of date/metric/branch/period, including `beginning_date_id` (`:233`) |

**Notes:** not idempotent (plain `CREATE TABLE`; fails if the tables exist; use `database/scripts/drop_tables_script.sql` first to rebuild). At `:155` there is no comma between the last column and `PRIMARY KEY (...)` at `:157`; SQL Server tolerates this, other engines would not. Comments contain small typos ("datw", "computer value", "anamoly").

### `database/migration/1_master_etl.sql` (342 lines)

**Purpose:** incremental load from `COPOMIS_LLM` into the star schema, in one transaction. Safe to re-run (every insert has `NOT EXISTS` / "only if empty" guards). Needs INSERT/UPDATE on the star tables and SELECT on `COPOMIS_LLM`.

| Lines | Object/Section | What it does |
|---|---|---|
| 1-4 | header, `USE [INFINITY_120_001]` | hard-coded database |
| 6-7 | `BEGIN TRY` / `BEGIN TRANSACTION` | everything below is all-or-nothing |
| 9-47 | step 1, `DIM_DATE` insert | one row per new `ENG_DATE`: Gregorian parts, weekday (`DATEPART(WEEKDAY)` depends on the server's `DATEFIRST` setting), BS parts from `NEP_DATE`, month name derived from the BS month number (`:30-36`), fiscal year label `YYYY/YY` (month >= 4 = Shrawan starts a new FY, `:37-41`) |
| 49-59 | fiscal flags update | sets `is_fiscal_year_start` (Shrawan 1), `is_fiscal_year_end` (last stored day of Ashadh), `is_month_end_bs` (last **stored** day of each BS month) for the whole table on every run |
| 61-69 | step 2, `DIM_BRANCH` | new branch codes/names |
| 71-139 | step 3, `DIM_ACCOUNT_HEAD` | head code = first word of `HEAD_NAME` (`:81`); leaf/group flags; category by code prefix (`:89-108`); subcategory by code prefix plus `CS`/name tests (`:110-127`); `is_cumulative_fy` = 1 for 150.x (expenses) and 160.x (income) (`:129-134`) |
| 141-177 | step 4, hierarchy linking | resets `parent_id`, then strips the last `.part` of the code up to three times and links to the nearest existing ancestor |
| 179-201 | step 5, seed `DIM_METRIC_GROUP` | only if the table is empty: 15 metrics (`:186-200`) |
| 203-297 | step 6, seed `MAP_METRIC_ACCOUNT` | only if empty: maps leaf heads by subcategory/category; Net Interest Income and Net Profit use -1 for the subtracted side (`:283-296`). Comment `:206-208` says the real formulas live in `config/metrics.yaml` and must be applied with `python -m scripts.apply_metrics --apply --recompute` |
| 299-327 | step 7, `FACT_DAILY_BALANCE` | joins source rows to heads (by cleaned name) and branches (by code); `INCR_DECR_BAL` is `TRY_CAST` to decimal |
| 329-330 | `COMMIT` | |
| 332-342 | `CATCH` | rollback and re-raise the error |

**Notes / issues:** the comment at `:89` says "Migration 3 logic", but migration 3 is the conversation log (stale comment). The category test order bug for `100.x` described in section 1.4 step 4. `FORMAT()` is slow on large tables.

### `database/migration/2_fix_metric_mappings.sql` (79 lines)

**Purpose:** historical one-off fix (header `:1-6`): 100.x heads were classified as EQUITY/Share Capital instead of ASSET/Investments, and "Total Investments" was unmapped.

| Lines | Object/Section | What it does |
|---|---|---|
| 1-6 | header | "HISTORICAL, already applied. Do not use it to change formulas" |
| 8 | `BEGIN TRANSACTION` | no TRY/CATCH, so an error leaves the transaction open |
| 10-16 | step 1 | `UPDATE DIM_ACCOUNT_HEAD` 100.x -> ASSET / Investments |
| 18-32 | steps 2-3 | delete 100.x from Share Capital and Total Equity mappings |
| 34-70 | steps 4-5 | map 100.x leaves to Total Investments and Total Assets (guarded by `NOT EXISTS`) |
| 72 | `COMMIT` | |
| 74-79 | verification | heads per metric |

**Notes:** idempotent in effect (updates/deletes repeatable, inserts guarded). No `USE`, so run it in the right database.

### `database/migration/3_conversation_log.sql` (48 lines)

**Purpose:** creates `dbo.conversation_turns`, the durable, append-only log of every chat turn (content, tokens, cost, models).

| Lines | Object/Section | What it does |
|---|---|---|
| 1-5 | header | append-only; app writes with an INSERT-only login |
| 7-36 | `CREATE TABLE dbo.conversation_turns` (if missing) | `turn_id` identity PK, `conversation_id` GUID, `user_id`, `user_full_name`, `user_message`/`assistant_response` (sanitized), `route`, `status` CHECK in (`ok`,`security_blocked`,`error`) (`:17-18`), `created_at` UTC, latency, token counts, `cost_usd`, `models_used` and `llm_calls` (JSON, `ISJSON` checks `:25-26`), `pricing_version` |
| 30-35 | two indexes | `(user_id, created_at DESC)` and `(conversation_id, created_at)`; both later dropped by migration 4 |
| 39-48 | comment | how a DBA creates the INSERT-only login `infinity_audit_writer` (password placeholder only); then set `SQL_AUDIT_USER`/`SQL_AUDIT_PASSWORD` |

**Notes:** idempotent (`IF OBJECT_ID ... IS NULL`). Uses `GO` batch separators (works in SSMS/sqlcmd, not in a single driver call; `scripts/provision_demo.py` splits them).

### `database/migration/4_conversation_log_client.sql` (77 lines)

**Purpose:** makes the conversation log tenant-aware: adds `client_id` and re-indexes so every lookup is by `(client_id, user_id, ...)`. Must run **before** deploying an app version that writes `client_id` (`:9-11`). Needs ALTER rights.

| Lines | Object/Section | What it does |
|---|---|---|
| 1-15 | header | why (same user id may exist at two clients), run order, rights |
| 17-25 | add column | `client_id VARCHAR(64) NOT NULL DEFAULT ''` if missing |
| 27-49 | two new indexes | `IX_..._client_user_created` (with INCLUDE) and `IX_..._client_user_conversation` |
| 51-67 | drop old indexes | removes the two indexes from migration 3 |
| 69-77 | optional backfill (commented) | assign old rows with `client_id = ''` to one client, only if they all belong to one organisation |

**Notes:** idempotent. The text at `:18` and `docs/demo.md:46-48` refer to "the legacy Streamlit demo" having no client id; the current `streamlit_app.py` signs in through the API with client `demo`, so rows with `''` now only come from before the migration.

### `database/migration/5_cagr_beginning_date.sql` (20 lines)

**Purpose:** adds `AGG_CAGR.beginning_date_id` (`:16-19`) so answers can name both dates of a CAGR. Run order (`:9-11`): this file, then `sp_RefreshCAGR.sql` and `vw_CAGR.sql`, then recompute CAGR for every date. Idempotent. Needs ALTER.

### `database/migration/6_dim_date_month_names.sql` (22 lines)

**Purpose:** fixes `DIM_DATE.month_name_bs` by deriving it from `month_bs` (`:14-21`), because the source column `NEP_MONTH` had wrong names (`:5-8`). The spellings must stay in step with `app/models/nepali_calendar.py` (`:10`). Idempotent.

### `database/stored_procedure/sp_RefreshDailyMetrics.sql` (131 lines)

**Purpose:** for one date, recompute every metric per branch and its comparisons. Run first in the daily refresh. Idempotent per date (delete then insert).

| Lines | Object/Section | What it does |
|---|---|---|
| 1-9 | header, parameters | `@target_date`; constants `@shortest_bs_month = 29`, `@max_days_back = 3` |
| 10 | delete | removes that date's rows |
| 12-23 | insert | `metric_value = SUM(bal_current * sign_multiplier)` over mapped heads, per branch and metric |
| 25-51 | update, comparisons | day, month, YoY, FYTD absolute and % changes. % is divided by `ABS(previous)` so the sign shows the direction (`:25-26`) |
| 55-63 | `k` (CROSS APPLY) | `is_flow` = 1 when every head of the metric is cumulative (income/expense) |
| 65-74 | `p1` | previous stored day (for flows only within the same fiscal year; flows start at 0 otherwise, `:33`) |
| 76-87 | `pm` | previous BS month end (same rule) |
| 89-114 | `py` | same BS month/day one BS year earlier; month ends match the previous year's last day of that month; otherwise up to 3 days back |
| 116-129 | `fo` | first stored day of the current fiscal year (balances only) |
| 130 | `WHERE m.date_id = @date_id` | |

### `database/stored_procedure/sp_RefreshRollingStats.sql` (46 lines)

**Purpose:** per head and branch, rolling statistics for one date. Reads `FACT_DAILY_BALANCE` only (independent of metrics).

| Lines | Object/Section | What it does |
|---|---|---|
| 1-6 | header, delete | idempotent per date |
| 8-22 | `RawStats` CTE | window AVG/STDEV/MIN/MAX over 7/30/90/365 previous **rows**, over the last year of data (`:21`, `@date_id - 10000`) |
| 23-45 | insert | z-scores (0 when std-dev is 0), 12-month high/low flags, CV = std-dev / abs(mean); only the target date's rows |

### `database/stored_procedure/sp_RefreshDailyRatios.sql` (48 lines)

**Purpose:** per branch, ratios for one date from `AGG_DAILY_METRICS`. Run after metrics.

| Lines | Object/Section | What it does |
|---|---|---|
| 1-7 | header, delete | idempotent per date |
| 9-27 | `DailyMetrics` CTE | pivots 10 metrics by name (a missing metric counts as 0) |
| 28-47 | insert | loan/deposit, liquid assets/deposit, borrowing/deposit, loan/assets, investment/assets, borrowing/assets, expense/income, cash&bank/deposit (all x100, NULL when the denominator is not > 0), plus Net Interest Income copied as a value |

**Note:** depends on exact metric **names** (`'Total Loans'`, ...). Renaming a metric in `config/metrics.yaml` breaks this silently (it would give NULL/0).

### `database/stored_procedure/sp_RefreshCAGR.sql` (40 lines)

**Purpose:** 1/3/5-year CAGR for one date from `AGG_DAILY_METRICS`. Run after metrics.

| Lines | Object/Section | What it does |
|---|---|---|
| 1-6 | header, delete | idempotent per date |
| 8-10 | `@Periods` | 1, 3, 5 years |
| 12-26 | insert | `((ending / beginning) ^ (1/years) - 1) x 100`, only if both values > 0 |
| 29-38 | `hist` (OUTER APPLY) | nearest stored day within +-100 of `date_id - years x 10000` (YYYYMMDD arithmetic, about +-1 month) |

### `database/views/vw_MetricSnapshot.sql` (19 lines)

`:2-16` view over `AGG_DAILY_METRICS` + `DIM_DATE` + `DIM_METRIC_GROUP` + `DIM_BRANCH`: date (AD, BS, fiscal year, BS month name), metric name, branch, value and the 8 change columns. Main view for the AI and for quick questions. Lines 17-19 are blank.

### `database/views/vw_BalanceTrend.sql` (18 lines)

`:2-18` fact rows per head/branch/date with head info and rolling stats (LEFT JOIN, so rows without stats still appear). Trend columns are always NULL (section 1.5).

### `database/views/vw_RatioSnapshot.sql` (21 lines)

`:2-21` all ratio columns per date/branch with BS date and fiscal year.

### `database/views/vw_Anomalies.sql` (28 lines)

`:2-28` fact + rolling stats, only rows where abs(`zscore_30d`) > 2, or a 12-month high or low. `anomaly_type` (`:13-17`) is `STATISTICAL_OUTLIER`, `12M_HIGH` or `12M_LOW` (first match wins). It has **no** `metric_name` column (it is per account head).

### `database/views/vw_CAGR.sql` (18 lines)

`:3-18` `AGG_CAGR` with as-of date (`date_ad`), `beginning_date_ad` (LEFT JOIN, NULL for rows computed before migration 5), metric, branch, values, `cagr_pct`.

### `database/quick-questions-answers/*.sql`

Loaded and run by `app/api/quick_questions_handler.py` (`_read_sql`, path at `:62-72`) for `POST /api/chat/quick`. `:branch_codes` is bound as an expanding list (the user's allowed branches); `:date_ad` defaults to the latest date with data.

| File | Lines | What it does |
|---|---|---|
| `q1_total_deposits.sql` | 6 | `SUM(metric_value)` of "Total Deposits" for the user's branches on a date (`:2-6`) |
| `q2_total_loans.sql` | 6 | same for "Total Loans" |
| `q3_cd_ratio.sql` | 8 | loans / deposits x 100 over the user's branches (`NULLIF` avoids divide-by-zero) |
| `q4_branch_comparison.sql` | 7 | deposits of branches **`'001'` and `'002'` hard-coded** (`:5`); the handler refuses unless the user may see both |

### `database/scripts/drop_tables_script.sql` (24 lines)

**Purpose:** tears down the whole star schema. **Destructive.** `:1` `use [INFINITY_120_001]`; `:3-8` drops the 5 views; `:10-14` the 4 `AGG_*` tables; `:16-18` fact and map; `:20-24` dimensions. Idempotent (`IF OBJECT_ID ... IS NOT NULL`). Does not touch `conversation_turns`, `control.*` or `COPOMIS_LLM`.

### `database/scripts/select_script.sql` (130 lines) — has an uncommitted local change

**Purpose:** developer scratch queries, read-only (no writes), not used by the app. Described as it is now on disk.

| Lines | What it does |
|---|---|
| 1-13 | `select *` from every star table and `COPOMIS_LLM` (comment `-- tables` at `:1` is new, uncommitted) |
| 15-20 | `select *` from the 5 views (new, uncommitted) |
| 23-26 | head names with max sort key (checks duplicate heads) |
| 29-39 | active core-banking users with groups (legacy user tables) |
| 42-49 | currently running SQL Agent jobs (`msdb.dbo.sysjobactivity`; needs msdb rights) |
| 52-71 | metric-to-head mappings (two variants) |
| 74-77 | duplicate (date, branch, head) rows in `COPOMIS_LLM` |
| 82-122 | check that group-total rows equal the sum of children per date and parent code |
| 125-130 | latest source date; CAGR rows for one branch and for Total Income on 2025-07-15 (new, uncommitted) |

The uncommitted diff only adds comments and the queries at `:15-20` and `:125-130`. Commit or discard it.

### `database/scripts/user_script.sql` (34 lines)

Ad-hoc read-only queries against the **core-banking** user tables: active users with groups and branch (`:1-13`), raw tables (`:16-18`), latest branch assignment per user (`:21-33`). The same logic lives in `app/services/user_service.py:146-172`.

### `database/control/001_control_schema.sql` (65 lines) — brief

Creates schema `control` (`:11`) and tables `control.client` (`:14-23`), `control.app_user` (`:25-41`, PK (client_id, user_id), unique (client_id, username), `password_hash` scrypt format), `control.user_branch_right` (`:43-54`). Comment `:56-65` shows how to create the read-only `infinity_control_reader` login. Idempotent. Not run by the app; `scripts/provision_demo.py` applies it in development.

### `database/control/inspect_control.sql` (68 lines) — brief

Nine read-only queries: control tables (`:9-13`), clients (`:15-19`), users with the first 14 characters of the hash and their branches (`:21-28`), head-office vs branch users (`:30-36`), branch rights (`:38-41`), users who cannot see any branch (`:43-48`), conversation rows per client (`:50-54`), latest 20 turns (`:56-60`), permissions of the app logins (`:62-68`).

### `database/control/manage_users.sql` (88 lines) — brief

Section A (`:22-61`): add a user with validation (`THROW 50001-50005` for unknown client, non-scrypt hash, duplicate, no branches, unknown branch), in a transaction. Sections B-H (`:63-88`): commented single statements to change a password, (de)activate, grant/revoke a branch, toggle all-branches, delete a user, add a client, deactivate a client. Run as admin. Note `:85`: a new client must also be added to `DATA_SOURCE_CLIENT_IDS` in `.env`.

---

## 3. `docs/` folder, file by file

| File | Tracked? | Purpose and contents | Current or outdated? |
|---|---|---|---|
| `docs/agent_tools.md` (62 lines) | yes | List of the agent's database tools (`:11-23`), extra row tools (`:25-28`), which executor uses which tools (`:30-40`), what is not available (NPL, two always-empty ratios, CAGR > 1 year, `:42-43`), data findings from 2025-07-15 (reconciliation mismatches, anomaly flags, `:45-52`), how to run the question catalogue (`:54-62`) | Current. Spot-checked: the always-empty ratios match `sp_RefreshDailyRatios`. The catalogue file `CBS_LLM_Query_Catalogue.xlsx` is **not in the repo**; `scripts/run_query_catalogue.py:67` defaults to a path on the developer's OneDrive. Get a copy before the developer leaves. |
| `docs/api_reference.html` (34 lines) | yes | Offline Swagger UI page. The whole OpenAPI spec is inlined at `:26`; it loads `swagger-ui-dist@5.17.14` from the jsDelivr CDN (`:7`, `:22`), so it needs internet. "Try it out" is disabled (`supportedSubmitMethods: []`, `:29`). Regenerate with `python -m scripts.export_openapi` | Routes match `app/api/main.py` (10 paths). Generated 2026-10-28; `app/api/main.py` changed on 2026-10-29, so regenerate before handing it out. |
| `docs/auth_and_tenancy.md` (111 lines) | yes | Login flow, refresh tokens, token claims, cross-client protection layers, conversation-log scoping, `.env` settings, control DB setup, Redis memory keys, demo setup | Current (covered in detail by the auth part). |
| `docs/demo.md` (125 lines) | yes | How to run a demo: what `provision_demo` set up (`:3-14`), start Redis/Guard/API (`:16-25`), demo flow (`:27-40`), laptop-only run (`:53-81`), where data lives and how to add users (`:83-111`), the Streamlit page (`:113-125`) | Mostly current. `:49-51` says the app still connects as `sa`; `docs/deployment.md:14-26` and `.env.example:28` now use `infinity_app_reader`, and production refuses `sa`. Check the local `.env`. `:46-48` mentions the "Streamlit demo (which has no client)", which is no longer true (see migration 4 note). |
| `docs/deployment.md` (218 lines) | yes | What runs where (API, Guard with 3 GPU replicas + load balancer on 50050, Redis on the GPU server, SQL Server) (`:3-12`), the three least-privilege logins (`:14-26`), production settings checked at startup (`:28-45`), start/stop/check (`:47-60`), managing users (`:62-79`), rotating secrets (`:86-91`), what is not done yet (TLS, per-client DB isolation, load test, monitoring, backups) (`:93-105`), deploying to the GPU server with `scripts/deploy_to_gpu_server.sh` (`:107-128`), verification (`:130-151`), launcher commands (`:153-174`), viewing docs from another laptop (`:176-198`), sharing the API and the firewall situation (`:200-218`) | Current. Important: the GPU server cannot reach SQL Server itself; the database route depends on someone keeping `connect_gpu_server.bat` open (`:122-125`). The SSH command examples name the departing developer's account (`:143`, `:189`). |
| `docs/login-token-walkthrough.html` (1003 lines) | yes | Self-contained, interactive teaching page (no external files): `<title>` at `:11`, heading "How the login token travels" `:181`. Four tabs: sign in and ask, attacks that fail, head office vs branch (`:208`), refresh token; a token "tamper lab" (`:240`); glossary (`:267`); "Still to decide with your senior" open questions (`:280-281`: SSO vs stored passwords, branch on login form, token lifetimes, where the frontend keeps tokens). Script from about `:300` to the end draws the steps | Explanatory, uses invented people and figures. Says real tokens use RS256/ES256, but the code's default is `HS256` (`docs/auth_and_tenancy.md:56`). The open questions are still open. |
| `docs/network_access_request.md` (35 lines) | yes | Ready-to-send request to the network admin: open TCP 443 (nginx + TLS) or 8090 to the office subnets on `192.168.10.121`; allow that server to reach SQL Server `192.168.50.62:1433` (then `DATABASE_TARGET=database_server` replaces the laptop bridge); optionally reach GitLab `192.168.50.225:80`; do not open Guard ports 50050-50053 or Redis 6379 | Current. Bracketed subnets must be filled in. Not known whether it was ever sent. |
| `docs/project_description.txt` (92 lines) | yes | High-level vision "Enterprise SQL Intelligence Platform": natural language to **generated SQL**, SQL validator, semantic cache, long-term memory, module list | **Aspirational / partly outdated.** The current app does not let the LLM write SQL: tools run fixed, parameterised SQL (`app/services/copomis_data_service.py`); `sqlglot` is not imported anywhere in `app/`; there is no semantic cache. |
| `docs/view_design_analysis.md` (396 lines) | yes | An earlier design note proposing views `v_monthly_flow`, `v_monthly_stock`, `v_monthly_stock_change`, `v_monthly_flow_cumulative`, `v_daily_stock`, `v_daily_current`, `v_coverage` over the dashboard dump tables `DASHBOARD_DUMP_MAST/DETL` and `DASHBOARD_COUNT_DUMP_MAST/DETL` (disbursement, recovery, NPL, member counts), plus a Nepali calendar table idea | **Not implemented.** None of these views or tables appear in any `.sql` or `.py` file in the repo. Background reading only; the live design is the `COPOMIS_LLM` star schema. |
| `docs/uml_class_diagram.svg` (500 lines) | yes | A UML class diagram exported from a drawing tool (1440x720). Classes: `SQLAgent`, `SecurityPipeline` (`InputSanitizer`, `PIIDetector`), `QueryGeneration` (`generateSQL`), `SQLValidator`, `SQLExecutor`, `OutputValidator`, `Logger` interface with Console/JSON/File/Database loggers, `MetricsCollector`, `SemanticCache` interface + `RedisSemanticCache` + `CachedQueryPlan` + `EmbeddingProvider`, `LongTermMemory` interface + Vector/Postgres versions, `CheckpointManager` with LangGraph `SqliteSaver`/`PostgresSaver` | This is the "UML architecture" that AGENTS.md says must not be violated, but it describes the original text-to-SQL design. The code has since moved to a LangGraph agent with fixed tools and executors, Redis short-term memory and SQL Server conversation log. Treat it as the original target architecture, not a map of the code. |
| `docs/Dashboard API Documentation For LLM (3).pdf` | yes | INFODEV document "Technical API Documentation of Dashboard Data for LLM". Contents (page 2): Introduction, Nomenclature (status codes 0 success, 1 error, 2 warning, 3 exception), Endpoints: Token Authentication (`POST http://192.168.50.62:8091/api/v1/Token`, JWT bearer), 1.1 Dashboard Bulk List (`POST .../api/v1/Dashboard/DashboardBulk`, paged, `isCountData` 1 = counts / 0 = amounts; fields branch, date, borrower/center/deposit/member/employee counts, fixed/recurring/saving deposit), 1.2 Dashboard List by Date, 2. User | External API of the core-banking dashboard, the source behind the `DASHBOARD_*` ideas in `view_design_analysis.md`. **Not used by the current code.** Page 5 contains example login values and a sample JWT for that internal API: **contains credentials – keep private** (it is committed to git). |
| `docs/metrics_formula_guide.txt` (55 lines) | **untracked** | Plain-English guide: `config/metrics.yaml` is the master copy of metric formulas; `DIM_METRIC_GROUP` + `MAP_METRIC_ACCOUNT` are the working copy; `AGG_DAILY_METRICS` holds the results. The 4 steps: dry run `python -m scripts.apply_metrics`, `--apply` (backs up old rows to `data/metric_backups/`), `--recompute` (re-runs the procedures for every date, optional `--from-date`), commit + deploy if names/descriptions changed. Needs the admin DB login | Current and useful. No credentials (only env-variable names). It contains example deposit totals (bank figures). Decide whether to commit it. |
| `docs/services addresses.txt` (24 lines, last 6 empty) | **untracked** | Address list: GPU server `192.168.10.121` (API 8090 `/docs` `/openapi.json` `/healthz` `/readyz` `/api/...`, Streamlit 8501, Guard load balancer 50050, Guard replicas 50051-50053, Redis 6379); database server `192.168.50.62:1433`, database `INFINITY_120_001` (data + control schema); outside services: OpenRouter (primary `gpt-4o-mini`, backup `google/gemini-2.5-flash`), LangSmith project `test011` | No passwords or keys. Note `/docs` is off in production (`docs/deployment.md:178`). Useful for the handover; consider committing it. |
| `docs/demo_accounts.local.md` | git-ignored (`*.local.md`) | Written by `scripts/provision_demo.py`: the demo client's login details | **Contains credentials – keep private.** Never commit. |

---

## 4. `data/` folder

| File | Tracked? | What it is |
|---|---|---|
| `data/api_endpoints.md` (50 lines) | yes | Plain-English endpoint guide: the token flow (`:5-12`), endpoints without login (`:14-22`), with login (`:24-32`), status codes (`:34-44`), "try it in 3 steps" (`:46-50`). **One outdated claim:** `:30` says "the AI writes SQL, the SQL is validated"; the current agent calls fixed database tools and the LLM never writes SQL. The rest matches the code (routes, 20/minute rate limit at `app/config.py:181`, token lifetimes). |
| `data/metric_account_mapping.local.xlsx` | **untracked, NOT git-ignored** | One sheet "Metric mapping", 16 rows x 3 columns: `Metric`, `Heads`, `Account heads used`. A human-readable export of which account heads make up each of the 15 metrics (for review with the business). |
| `data/langsmith_test010_traces.local.xlsx` | **untracked, NOT git-ignored** | One sheet "Traces", about 266 rows x 14 columns: `Trace`, `Tags`, `Started (UTC)`, `Seconds`, `Status`, prompt/completion/total tokens, `Cost (USD)`, `Steps`, `Error`, `Input (question)`, `Output (answer)`, `Metadata`. An export of LangSmith project `test010` evaluation runs. The answers contain bank figures, so keep it private. |
| `data/START_HERE.local.md` | git-ignored | Demo login instructions, branch codes and a list of 46 demo users. **Contains credentials – keep private.** |
| `data/demo_users.local.csv` | git-ignored | 46 demo users: `client_id,username,name,can_see`. Names come from the core-banking user table (personal data). |
| `data/eval_runs/*.jsonl` | git-ignored | Results of `scripts/run_query_catalogue.py` (one JSON per question: id, category, question, route, tools, tokens, cost, answer). `catalogue_20261029_121254.jsonl` (195 questions) and `check_q0001.jsonl` (1). Contain bank figures. |
| `data/metric_backups/metric_definitions_20261117_124337.local.json` | git-ignored | Backup written by `scripts.apply_metrics --apply` (keys `mapping`, `metrics`): the database mapping before a change, used to roll back. |

---

## 5. Root files, file by file

| File | What it is |
|---|---|
| `.env` | **Git-ignored; holds all secrets** (DB passwords, admin login, JWT key, LLM API keys, Guard token, LangSmith key). Not read for this document. Never commit; the new owner must make their own from `.env.example`. |
| `.env.example` (87 lines) | Template with placeholders: application (`:6-15`, `APP_ENV=production`, port 8090, 2 workers, rate limit), tokens (`:17-21`), data DB (`:23-29`, `SQL_DB=INFINITY_120_001`, ODBC Driver 18, `SQL_USER=infinity_app_reader`), control DB (`:31-36`), conversation log writer (`:38-41`), Redis (`:43-46`, memory TTL 86400 s, window 2), LLM Guard (`:48-55`, `LLM_GUARD_CERT_PATH=server.crt`, fail closed, max 2000 chars), LLM providers primary/secondary/presenter/classifier (`:57-72`), LangSmith telemetry (`:74-77`), operator-only admin login (commented, `:79-81`), optional size limits (`:83-87`). No real secrets. `SQL_SERVER` is not listed: when empty, `app/config.py:248-256` derives it from `DATABASE_TARGET`. |
| `.gitattributes` (5 lines in file) | Forces LF line endings for all text (`* text=auto eol=lf`) so shell scripts work on Linux, except `*.bat`/`*.cmd` which keep CRLF. |
| `.gitignore` (29 lines) | Ignores Python caches, `.venv`, `.env`, `logs/`, `.agent_cache.db`, two old test scripts, `*.crt`, `*.key`, `*.local.md`, `/data/*.local.csv`, `/data/metric_backups/`, `/data/eval_runs/`. **Gap:** `*.local.xlsx` is not ignored, so the two spreadsheets in `data/` show as untracked and could be committed by accident. |
| `.python-version` | `3.13` (used by `uv`/pyenv). |
| `.streamlit/config.toml` (4 lines) | Streamlit server: `enableCORS = false`, `enableXsrfProtection = false`, `enableWebsocketCompression = false`. Turning off XSRF protection is acceptable only for the internal demo page. |
| `AGENTS.md` (164 lines) | Rules for AI coding assistants and developers: project identity (`:3`), architecture (`:15`), security (`:33`), database (`:57`), LLM (`:71`), caching (`:83`), memory (`:93`), code style (`:104`), testing (`:128`), "before implementing: explain and wait for approval" (`:138`), "never" list (`:151`). |
| `API_DOCS.md` (205 lines) | Frontend-facing API guide: auth (`:18-92`), quick questions (`:96-139`), chat stream with SSE events (`:143-180`), history (`:182-204`). **Outdated in places:** `:10-14` starts the server on **port 8000** with `--reload` (the real port is 8090, `run_api.bat:11`); the stream example uses tool `get_metric_snapshot` (`:167`), which is no longer bound to any executor (`docs/agent_tools.md:27-28`); the list of events (`:176-180`) misses the `error` event that `app/api/main.py:388` sends; `/healthz` and `/readyz` are not documented; two sections are both numbered "3". |
| `README.md` | **Empty (0 bytes).** The real entry points are `docs/demo.md`, `docs/deployment.md`, `API_DOCS.md`. |
| `pyproject.toml` (38 lines) | Project metadata (`infinity-ai-system` 0.1.0, Python >= 3.13), a **partial** dependency list (`:7-23`), pytest only collects `tests/` (`:25-27`, so `scripts/test_*.py` live-DB scripts are never collected), ruff settings (line length 100, excludes `app/security/generated`, rules E/F/W/I, E501 ignored). |
| `requirements.txt` (51 lines) | The **real install list** (unpinned): LangChain/LangGraph (+groq, openai, google-genai), FastAPI, uvicorn, sse-starlette, PyJWT, streamlit, dotenv, pydantic, SQLAlchemy, pyodbc, sqlglot, sqlparse, pandas, redis, grpcio(+tools), protobuf, matplotlib, plotly, kaleido, httpx, psutil, tiktoken, pytest. Both `run_*.bat` say "install requirements.txt". |
| `uv.lock` (about 310 KB) | Lock file generated by `uv` from `pyproject.toml` (64 packages). Because `pyproject.toml` lacks FastAPI, uvicorn, redis, pyodbc, grpcio, etc., **`uv sync` alone does not give a working install**. Nothing is pinned for `requirements.txt`. |
| `openapi.json` (837 lines) | OpenAPI 3.1.0 spec "COPOMIS AI Backend" 0.1.0, server `http://localhost:8090` ("through the SSH bridge"). Paths: `GET /healthz`, `GET /readyz`, `POST /api/auth/login`, `/refresh`, `/logout`, `GET /api/chat/quick-questions`, `POST /api/chat/quick`, `GET /api/conversations`, `GET /api/conversations/{conversation_id}`, `POST /api/chat/stream`. Schemas: `ChatRequest`, `ConversationListResponse`, `ConversationResponse`, `ConversationSummaryResponse`, `ConversationTurnResponse`, `LoginRequest`, `QuickQuestionRequest`, `RefreshRequest`, `TokenResponse`, plus validation errors. Bearer auth. Generated by `python -m scripts.export_openapi` (same content as `docs/api_reference.html`). Last generated 2026-10-28; regenerate after API changes. |
| `run_api.bat` (11 lines) | Starts the API on this Windows machine: checks `.venv` (`:7-10`), then `.venv\Scripts\python.exe -m uvicorn app.api.main:app --host 0.0.0.0 --port 8090` (`:11`). Listens on **all interfaces, port 8090**. Needs Redis and the control DB settings (`:3-4`). |
| `run_streamlit.bat` (10 lines) | Starts the Streamlit demo with the venv interpreter (`:10`, default port 8501). Avoids a bare `streamlit`, which on this machine resolves to Anaconda (`:3-4`). Needs the API running. |
| `stop_api.bat` (3 lines) | PowerShell one-liner (`:3`): finds processes whose command line matches `uvicorn app.api.main` and force-stops them. |
| `connect_api_only.bat` (12 lines) | SSH tunnel for one person, API only: `ssh -N -L 8090:localhost:8090 <login>@192.168.10.121` (`:12`). Asks for the login if not given (`:8-9`). Must not add the database route (`:5-6`). |
| `connect_gpu_server.bat` (16 lines) | The **main bridge**: `ssh -N -L 8090:localhost:8090 -L 50050:localhost:50050 -R 1433:192.168.50.62:1433 <developer>@192.168.10.121` (`:16`). It forwards the API (8090) and the Guard (50050) to the laptop, and gives the GPU server a reverse route to SQL Server port 1433 through the laptop. **The SSH account is hard-coded to the departing developer**; another person must edit it. Only one person at a time can hold the `-R 1433` route. |
| `connect_guard_only.bat` (13 lines) | Tunnel to the Guard only: `-L 50050:localhost:50050` (`:13`), for an API running on the laptop with `LLM_GUARD_TARGET=tunneled`. Default login is the departing developer's account (`:11`). |
| `streamlit_app.py` (222 lines) | Demo frontend, see the table below. |
| `deploy/nginx/infinity-api.conf` (52 lines) | Optional nginx TLS reverse proxy (not installed). Install steps (`:8-14`); `server` on 443 with placeholder name and certificate paths to change (`:17-23`); `client_max_body_size 1m` (`:26`); `location /` proxies to `127.0.0.1:8090` with forwarded headers and `X-Request-ID` (`:28-37`); `location /api/chat/stream` with buffering off and a 600 s timeout for SSE (`:39-51`). |
| `gpu_server.crt`, `office_server.crt`, `server.crt` | **Git-ignored** TLS certificates (public certificates, no private keys) for the gRPC connection to the LLM Guard. `LLM_GUARD_CERT_PATH` defaults to `server.crt` (`app/config.py:118`, `.env.example:52`); `app/security/guard_client.py:62-77` loads it and falls back to `server.crt` in the repo root; `scripts/load_balancer.py:118` (Guard side) uses `server.crt`/`server.key`. `gpu_server.crt` is self-signed for `CN=localhost`, valid until Oct 2027; `office_server.crt` and `server.crt` have an empty subject and are valid until Aug 2027 (they look like the same certificate). The deployment keeps certificates on the server (`docs/deployment.md:118`). A new developer needs copies of these files. |

### `streamlit_app.py` (222 lines)

**Purpose:** a small demo web page that behaves like a real frontend. It talks only to the API (via `scripts/demo_api_client.py`), never to the database, the LLM or the Guard directly. It will be replaced by the real frontend.

| Lines | Object/Section | What it does |
|---|---|---|
| 1-20 | module docstring | purpose, needs the API (`INFINITY_API_URL`, default `http://localhost:8090`), started by `run_streamlit.bat` / `scripts/run_streamlit.sh` |
| 22-32 | imports | `DemoApiClient`, `ApiError`, `SessionExpiredError`, `DEFAULT_BASE_URL` |
| 34-37 | constants | API URL, default client `demo`, 15 chats in history, chart height 550 |
| 39-40 | page setup | title "INFINITY AI demo" |
| 42-47 | session state | one `DemoApiClient` per browser session, message list, new conversation id |
| 50-53 | `start_new_chat` | new conversation id, clears messages |
| 56-63 | `open_past_chat` | loads a stored conversation's turns and continues it under the same id |
| 66-69 | `sign_out` | logs out through the API and resets the chat |
| 72-78 | `render_message` | shows text or an SVG chart |
| 81-95 | `render_sign_in` | form for client id, username, password; calls `client.login` |
| 98-109 | `render_status` | calls `/readyz`; warns when the API is down or the Guard is unreachable (chat refused by design) |
| 112-141 | `render_user_panel` | who is signed in, scope/branches, sign-out, new chat, list of previous chats as buttons |
| 144-161 | `render_quick_questions` | buttons for q1 to q4; answer added to the chat |
| 164-201 | `stream_answer` | sends the question to `POST /api/chat/stream`; handles `token`, `chart`, `tool_start`, `error` events and session expiry |
| 204-209 | sidebar | sign-in form or user panel |
| 211-222 | main page | status line; stops if not signed in (points to `data/START_HERE.local.md`); quick questions; past messages; chat input |

---

## 6. Gotchas

**Secrets and private files (never commit, hand over securely):**
- `.env` (all secrets), `*.crt` certificates, `docs/demo_accounts.local.md`, `data/START_HERE.local.md`, `data/demo_users.local.csv` (real staff names), `data/eval_runs/`, `data/metric_backups/`: all git-ignored. They exist only on the developer's laptop and must be handed over securely (certificates and a working `.env`, without copying secrets into documents).
- `data/metric_account_mapping.local.xlsx` and `data/langsmith_test010_traces.local.xlsx` are **untracked but NOT ignored**. Add `/data/*.local.xlsx` to `.gitignore` or delete them. The traces file contains bank figures.
- `docs/Dashboard API Documentation For LLM (3).pdf` is **committed** and contains example login values and a sample JWT for the internal dashboard API on `192.168.50.62:8091`. Check whether they are real and, if so, rotate them and remove the file from history.

**Uncommitted / untracked work:**
- `database/scripts/select_script.sql` has a small uncommitted change (comments and scratch queries).
- `docs/metrics_formula_guide.txt` and `docs/services addresses.txt` are untracked. Neither has credentials; both are useful handover material.

**Outdated or misleading documents:**
- `README.md` is empty.
- `API_DOCS.md`: port 8000 instead of 8090; old tool name; missing `error` event and health endpoints.
- `data/api_endpoints.md:30` and `docs/project_description.txt`: "the AI writes SQL". The current design uses fixed SQL tools; no `sqlglot` use in `app/`; no semantic cache.
- `docs/uml_class_diagram.svg`: original text-to-SQL design, not the current LangGraph executor design, although AGENTS.md calls it "the UML architecture".
- `docs/view_design_analysis.md`: views and tables that were never built.
- `docs/demo.md:49-51`: says the app connects as `sa`; the intended setup is `infinity_app_reader`.
- `docs/api_reference.html` and `openapi.json` were generated one day before the last API change; regenerate.
- `1_master_etl.sql:89` comment "Migration 3 logic" points to the wrong migration.

**Database operations:**
- **No daily refresh is scheduled anywhere in the repo.** Someone must run the ETL plus four procedures per new date (section 1.4 B), in date order. Without it, answers stay at the last loaded date.
- Nothing in the repo loads `COPOMIS_LLM`; find out who owns that dump on the core-banking side.
- A fresh rebuild from these files reproduces the 100.x "EQUITY" misclassification unless step 1 of migration 2 is run (section 1.4 A step 4).
- `scripts/run_all_aggregations.py` uses the app's `SQL_USER`, so it fails with the read-only login; `scripts/apply_metrics.py` uses the admin login.
- `sp_RefreshDailyRatios` and quick-question SQL depend on exact metric names; `q4_branch_comparison.sql` hard-codes branches `001` and `002`.
- Several stored columns are always NULL (two ratios, two 30-day ratio changes, trend direction/slope, fiscal quarter, holidays).
- `scripts/test_golden.py:26` (outside this part's scope) queries `vw_Anomalies` with `metric_name`, a column that view does not have.
- The schema, ETL and drop scripts hard-code `USE [INFINITY_120_001]`. Other client databases on the same server (`INFINITY_136_001`, `INFINITY_171_001`, ... per `docs/demo.md:94`) would need edited copies.
- All SQL is SQL Server-specific T-SQL.

**Infrastructure:**
- The GPU server (`192.168.10.121`) cannot reach SQL Server (`192.168.50.62:1433`) by itself. The live API depends on `connect_gpu_server.bat` running on the developer's laptop with the developer's SSH account (hard-coded in `connect_gpu_server.bat:16` and `connect_guard_only.bat:11`). **When the developer's laptop or account goes away, the deployed API loses its database.** Priority: get `docs/network_access_request.md` actioned (allow server to SQL Server on 1433, set `DATABASE_TARGET=database_server`).
- No TLS yet (`deploy/nginx/infinity-api.conf` is prepared but not installed); tokens travel in clear text on the LAN.
- The question catalogue `CBS_LLM_Query_Catalogue.xlsx` lives only on the developer's OneDrive (`scripts/run_query_catalogue.py:67`).
- `docs/api_reference.html` needs internet (Swagger UI from a CDN).
- Dependencies: `pyproject.toml`/`uv.lock` are incomplete; `requirements.txt` is the real list but unpinned, so a fresh install may pull newer, incompatible versions. Consider pinning from the working `.venv` (`pip freeze`).
