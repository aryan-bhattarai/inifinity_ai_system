# Agent tools: what each executor can answer

Principle: **the database computes, the AI explains.** Every tool returns a finished, small answer
(totals, rankings, series, checks) computed in SQL, so the model never adds up rows itself. Totals are
over the branches the user may see (taken from the login token); `by_branch=true` splits them.
Without a date, the latest date with data is used. Breakdowns use leaf account heads only, so no
amount is counted twice.

## Tools (computed in the database)

| Tool | Answers | Typical size |
|---|---|---|
| `get_total_balance` | "balance" / "total balance" = sum of the 90.* heads (Bank Balance) | ~60 tokens |
| `get_metric_totals` | any metric value(s) on a date, with day / month / year / fiscal-year change and %; several metrics in one call | ~100 tokens |
| `get_metric_series` | a metric over time: per month, Nepali month, week or day, with change per period and a summary | ~400 tokens |
| `get_largest_changes` | biggest day-over-day rises or falls of a metric | ~80 tokens |
| `get_head_breakdown` | what a group is made of (30 deposits, 150 expenses, ...), largest first, with % share | ~160 tokens |
| `get_account_balance` | the balance of a named account or product ("child saving") in one call; `total` never counts a group and its sub-heads (`part_of`) twice | ~50 tokens |
| `get_ratios` | ratios computed from summed metrics (correct for several branches together); per branch on request | ~60 tokens |
| `get_ratio_series` | a ratio over time | ~350 tokens |
| `get_anomaly_summary` | counts per anomaly type and the strongest outliers (leaf heads) | ~140 tokens |
| `check_reconciliation` | group heads whose balance does not equal the sum of their sub-heads | ~200 tokens |
| `check_data_coverage` | days with no data per branch | ~10 tokens |

Row tools kept for specific needs: `get_balance_trend` (one head over time), `get_anomalies` (one head
or category), `get_ratio_snapshot` (stored 30-day ratio changes), `get_cagr` (only 1-year CAGR exists),
`get_account_info`, `get_date_info`, `generate_analytical_chart`. `get_metric_snapshot` is no longer
bound to any executor.

## Executors

| Executor | Tools |
|---|---|
| Balance | total balance, metric totals, head breakdown, account balance, balance trend, account info, date info, chart |
| Trend | metric series, largest changes, ratio series, balance trend, account info, date info, chart |
| Comparison | metric totals (`by_branch`, change fields), metric series, ratios, head breakdown, account balance, CAGR, account info, date info, chart |
| Ratio | ratios, ratio series, ratio snapshot, date info, chart |
| Anomaly | anomaly summary, largest changes, metric series, anomalies, balance trend, account info, date info, chart |
| Validation | reconciliation, data coverage, head breakdown, metric totals, account info, date info |
| Report | metric totals, ratios, total balance, head breakdown, metric series, date info, chart |

Not available in the data (the AI says so): NPL, `staff_expense_ratio`, `interest_income_ratio` (always
empty), CAGR over more than one year (the data covers one year).

## Data findings from the checks (development database, 2025-07-15)

- `check_reconciliation`: 6 of 40 group checks do not match, e.g. `10 Share Capital` shows 0 while its
  sub-heads total 16,560,200 (branch 001), `150 Purchase Expense` 869,035 against 61,188,026, and
  `20 Reserve & Other Fund` 5,553,514 against -24,069,106. Group rows such as `90 Bank Balance` do match.
  Totals in the tools never rely on group rows.
- With one year of history, 229 of 245 anomaly flags on the latest day are `12M_HIGH`; the anomaly
  tool therefore defaults to statistical outliers (z-score beyond +-2).

## Running the whole question catalogue

`python -m scripts.run_query_catalogue` runs every question of `CBS_LLM_Query_Catalogue.xlsx` (195)
through the agent, one at a time with 15 s between questions, traced in LangSmith (run name = query id,
tag = category, the expected answer in the metadata). Results, with route, tools, tokens, cost and the
answer, go to `data/eval_runs/*.jsonl` (git-ignored). Options: `--limit`, `--ids`, `--delay`,
`--project`, `--username`, and `--resume --out <file>` to continue a stopped run (failed questions are
run again; the summary counts the latest result of each question). It needs the LLM Guard
reachable and costs money (about $0.001 per simple question).
