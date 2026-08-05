# View Design Analysis for AI Chat Feature

## Verdict: Your approach is correct and NOT overkill

Separating stock vs flow into dedicated views is **exactly** the right move for an LLM-driven analytical system. Here's why:

| Without separation | With your view design |
|---|---|
| LLM might `SUM(LOAN_OUTSTANDING)` across months (catastrophically wrong — you can't sum a balance) | LLM sees `v_monthly_stock` and knows to use `MAX`, `LAST_VALUE`, or point lookups |
| LLM has to write `ROW_NUMBER()` partitions to deduplicate daily dumps | Views handle deduplication internally |
| LLM has to reason about fiscal years to do YTD sums | `v_monthly_flow_cumulative` has it pre-computed |
| LLM has to do `LAG()` joins to compute month-over-month changes | `v_monthly_stock_change` has it ready |
| LLM has to figure out what data even exists before querying | `v_coverage` tells it the boundaries |

**This is not overkill — it's defensive design against LLM mistakes.**

---

## Critical Issue #1: Deduplication

The dump table re-dumps **all 12 months every day**. So `MONTH_CODE = 2079/04` with `BR_CODE = 001` appears on every single dump date. If you don't deduplicate, a `SUM(TOTAL_DISBURSE) WHERE MONTH_CODE = '2079/04'` would sum the SAME month's value 365 times.

**Strategy**: For each `(BR_CODE, MONTH_CODE)` pair, keep only the row from the **latest `TRAN_DATE`**. This gives the most complete/accurate data.

```sql
-- Deduplication CTE (reuse across all dump views)
WITH deduped_dump AS (
    SELECT 
        M.BR_CODE,
        M.TRAN_DATE,
        D.*,
        ROW_NUMBER() OVER (
            PARTITION BY M.BR_CODE, D.MONTH_CODE 
            ORDER BY M.TRAN_DATE DESC
        ) AS rn
    FROM DASHBOARD_DUMP_DETL D
    JOIN DASHBOARD_DUMP_MAST M ON D.DASHBOARD_DUMP_MAST_ID = M.TRAN_ID
)
-- All dump views filter WHERE rn = 1
```

---

## Critical Issue #2: Partial Month Flag

The latest `MONTH_CODE` in any dump is the **current, incomplete month**. Add this flag so the LLM can:
- Warn users: *"Note: 2080/03 only has 6 days of data"*
- Exclude it from trend comparisons
- Handle it differently in aggregations

Detection logic:
```sql
-- Within each dump (same TRAN_DATE + BR_CODE), the max MONTH_CODE is the current month
CASE 
    WHEN MONTH_CODE = MAX(MONTH_CODE) OVER (PARTITION BY BR_CODE, TRAN_DATE) 
    THEN 0 ELSE 1 
END AS IS_MONTH_COMPLETE
```

---

## Recommended View Definitions

### 1. `v_monthly_flow` — Monthly flow metrics (deduplicated)

> **Purpose**: Answer questions like *"How much was disbursed in 2080/01?"* or *"Show me recovery trend for last 6 months"*

```sql
CREATE VIEW v_monthly_flow AS
WITH deduped AS (
    SELECT 
        M.BR_CODE,
        M.TRAN_DATE          AS DATA_AS_OF_DATE,
        D.MONTH_CODE,
        D.TOTAL_DISBURSE,
        D.TOTAL_RECOVERY,
        D.TOTAL_NPL,
        D.NEW_MEMBER_CNT,
        D.DROPOUT_MEMBER_CNT,
        D.PROFIT_LOSS,
        ROW_NUMBER() OVER (
            PARTITION BY M.BR_CODE, D.MONTH_CODE 
            ORDER BY M.TRAN_DATE DESC
        ) AS rn,
        -- Partial month detection
        CASE 
            WHEN D.MONTH_CODE = MAX(D.MONTH_CODE) OVER (PARTITION BY M.BR_CODE, M.TRAN_DATE) 
            THEN 0 ELSE 1 
        END AS IS_MONTH_COMPLETE
    FROM DASHBOARD_DUMP_DETL D
    JOIN DASHBOARD_DUMP_MAST M ON D.DASHBOARD_DUMP_MAST_ID = M.TRAN_ID
)
SELECT 
    BR_CODE,
    MONTH_CODE,
    DATA_AS_OF_DATE,
    TOTAL_DISBURSE,
    TOTAL_RECOVERY,
    TOTAL_NPL,
    NEW_MEMBER_CNT,
    DROPOUT_MEMBER_CNT,
    PROFIT_LOSS,
    IS_MONTH_COMPLETE
FROM deduped
WHERE rn = 1;
```

> [!IMPORTANT]
> **LLM instruction**: *"Use this view for period-based questions about disbursement, recovery, NPL, member changes, and profit/loss. Values represent the total for that month. You can safely SUM across months for multi-month totals. Check IS_MONTH_COMPLETE before including the latest month."*

---

### 2. `v_monthly_stock` — Monthly stock metrics (deduplicated)

> **Purpose**: Answer questions like *"What is the current loan outstanding?"* or *"What was collateral loan in 2079/10?"*

```sql
CREATE VIEW v_monthly_stock AS
WITH deduped AS (
    SELECT 
        M.BR_CODE,
        M.TRAN_DATE          AS DATA_AS_OF_DATE,
        D.MONTH_CODE,
        D.LOAN_OUTSTANDING,
        D.COLLR_LOAN,
        D.NON_COLLR_LOAN,
        ROW_NUMBER() OVER (
            PARTITION BY M.BR_CODE, D.MONTH_CODE 
            ORDER BY M.TRAN_DATE DESC
        ) AS rn,
        CASE 
            WHEN D.MONTH_CODE = MAX(D.MONTH_CODE) OVER (PARTITION BY M.BR_CODE, M.TRAN_DATE) 
            THEN 0 ELSE 1 
        END AS IS_MONTH_COMPLETE
    FROM DASHBOARD_DUMP_DETL D
    JOIN DASHBOARD_DUMP_MAST M ON D.DASHBOARD_DUMP_MAST_ID = M.TRAN_ID
)
SELECT 
    BR_CODE,
    MONTH_CODE,
    DATA_AS_OF_DATE,
    LOAN_OUTSTANDING,
    COLLR_LOAN,
    NON_COLLR_LOAN,
    IS_MONTH_COMPLETE
FROM deduped
WHERE rn = 1;
```

> [!WARNING]
> **LLM instruction**: *"NEVER SUM stock values across months. For point-in-time queries, filter to a specific MONTH_CODE. For 'current' or 'latest' queries, use the MAX(MONTH_CODE). You CAN sum across branches for a given month."*

---

### 3. `v_monthly_stock_change` — Month-over-month stock changes

> **Purpose**: Answer *"How much did loan outstanding grow last month?"* or *"Show me the trend of collateral loan changes"*

```sql
CREATE VIEW v_monthly_stock_change AS
SELECT
    BR_CODE,
    MONTH_CODE,
    DATA_AS_OF_DATE,
    LOAN_OUTSTANDING,
    COLLR_LOAN,
    NON_COLLR_LOAN,
    -- Previous month values
    LAG(LOAN_OUTSTANDING) OVER w AS PREV_LOAN_OUTSTANDING,
    LAG(COLLR_LOAN)       OVER w AS PREV_COLLR_LOAN,
    LAG(NON_COLLR_LOAN)   OVER w AS PREV_NON_COLLR_LOAN,
    -- Absolute change
    LOAN_OUTSTANDING - LAG(LOAN_OUTSTANDING) OVER w AS LOAN_OUTSTANDING_CHANGE,
    COLLR_LOAN       - LAG(COLLR_LOAN)       OVER w AS COLLR_LOAN_CHANGE,
    NON_COLLR_LOAN   - LAG(NON_COLLR_LOAN)   OVER w AS NON_COLLR_LOAN_CHANGE,
    -- Percentage change
    CASE WHEN LAG(LOAN_OUTSTANDING) OVER w > 0 
         THEN (LOAN_OUTSTANDING - LAG(LOAN_OUTSTANDING) OVER w) * 100.0 / LAG(LOAN_OUTSTANDING) OVER w 
         ELSE NULL END AS LOAN_OUTSTANDING_PCT_CHANGE,
    IS_MONTH_COMPLETE
FROM v_monthly_stock
WINDOW w AS (PARTITION BY BR_CODE ORDER BY MONTH_CODE);
```

> [!NOTE]
> SQL Server doesn't support the `WINDOW` clause. The actual implementation should inline the window specification in each `LAG()` / `OVER()` call. Example shown below in the implementation notes.

---

### 4. `v_monthly_flow_cumulative` — Fiscal-year-to-date running totals

> **Purpose**: Answer *"What is YTD disbursement?"* or *"Total recovery so far this fiscal year?"*

```sql
CREATE VIEW v_monthly_flow_cumulative AS
SELECT
    BR_CODE,
    MONTH_CODE,
    DATA_AS_OF_DATE,
    -- The fiscal year: extract from MONTH_CODE (e.g., '2079/04' → FY 2079)
    -- Months 04-12 → same year; Months 01-03 → previous year
    CASE 
        WHEN CAST(RIGHT(MONTH_CODE, 2) AS INT) >= 4 
        THEN LEFT(MONTH_CODE, 4)
        ELSE CAST(CAST(LEFT(MONTH_CODE, 4) AS INT) - 1 AS VARCHAR)
    END AS FISCAL_YEAR,
    -- Current month values
    TOTAL_DISBURSE,
    TOTAL_RECOVERY,
    TOTAL_NPL,
    NEW_MEMBER_CNT,
    DROPOUT_MEMBER_CNT,
    PROFIT_LOSS,
    -- YTD cumulative sums
    SUM(TOTAL_DISBURSE) OVER (
        PARTITION BY BR_CODE, 
        CASE WHEN CAST(RIGHT(MONTH_CODE, 2) AS INT) >= 4 
             THEN LEFT(MONTH_CODE, 4)
             ELSE CAST(CAST(LEFT(MONTH_CODE, 4) AS INT) - 1 AS VARCHAR) END
        ORDER BY MONTH_CODE
        ROWS UNBOUNDED PRECEDING
    ) AS YTD_DISBURSE,
    SUM(TOTAL_RECOVERY) OVER (
        PARTITION BY BR_CODE,
        CASE WHEN CAST(RIGHT(MONTH_CODE, 2) AS INT) >= 4 
             THEN LEFT(MONTH_CODE, 4)
             ELSE CAST(CAST(LEFT(MONTH_CODE, 4) AS INT) - 1 AS VARCHAR) END
        ORDER BY MONTH_CODE
        ROWS UNBOUNDED PRECEDING
    ) AS YTD_RECOVERY,
    SUM(TOTAL_NPL) OVER (
        PARTITION BY BR_CODE,
        CASE WHEN CAST(RIGHT(MONTH_CODE, 2) AS INT) >= 4 
             THEN LEFT(MONTH_CODE, 4)
             ELSE CAST(CAST(LEFT(MONTH_CODE, 4) AS INT) - 1 AS VARCHAR) END
        ORDER BY MONTH_CODE
        ROWS UNBOUNDED PRECEDING
    ) AS YTD_NPL,
    SUM(PROFIT_LOSS) OVER (
        PARTITION BY BR_CODE,
        CASE WHEN CAST(RIGHT(MONTH_CODE, 2) AS INT) >= 4 
             THEN LEFT(MONTH_CODE, 4)
             ELSE CAST(CAST(LEFT(MONTH_CODE, 4) AS INT) - 1 AS VARCHAR) END
        ORDER BY MONTH_CODE
        ROWS UNBOUNDED PRECEDING
    ) AS YTD_PROFIT_LOSS,
    IS_MONTH_COMPLETE
FROM v_monthly_flow;
```

---

### 5. `v_daily_stock` — Full daily history from count table

> **Purpose**: Answer *"Show me member count trend from June 21 to June 25"* or *"When did deposit count cross 300?"*

```sql
CREATE VIEW v_daily_stock AS
SELECT
    M.BR_CODE,
    M.TRAN_DATE           AS DATA_AS_OF_DATE,
    D.MEMBER_CNT,
    D.MALE_MEMBER_CNT,
    D.FEMALE_MEMBER_CNT,
    D.DEPOSIT_COUNT,
    D.BORROWER_COUNT,
    D.MALE_EMPLOYEE_CNT,
    D.FEMALE_EMPLOYEE_CNT,
    D.TOTAL_EMPLOYEE_CNT,
    D.CENTER_CNT,
    D.GROUP_CNT,
    D.SAVING_DEPOSIT,
    D.RECURRING_DEPOSIT,
    D.FIXED_DEPOSIT,
    D.VALUE_DATE
FROM DASHBOARD_COUNT_DUMP_DETL D
JOIN DASHBOARD_COUNT_DUMP_MAST M ON D.DASHBOARD_COUNT_DUMP_MAST_ID = M.TRAN_ID;
```

> [!NOTE]
> Since this is 1:1 and pure stock, no deduplication or complex logic is needed. This is your simplest view.

---

### 6. `v_daily_current` — Latest daily snapshot per branch

> **Purpose**: Answer *"How many members do we have right now?"* or *"What's the current deposit count?"*

```sql
CREATE VIEW v_daily_current AS
WITH ranked AS (
    SELECT 
        *,
        ROW_NUMBER() OVER (PARTITION BY BR_CODE ORDER BY DATA_AS_OF_DATE DESC) AS rn
    FROM v_daily_stock
)
SELECT 
    BR_CODE,
    DATA_AS_OF_DATE,
    MEMBER_CNT,
    MALE_MEMBER_CNT,
    FEMALE_MEMBER_CNT,
    DEPOSIT_COUNT,
    BORROWER_COUNT,
    MALE_EMPLOYEE_CNT,
    FEMALE_EMPLOYEE_CNT,
    TOTAL_EMPLOYEE_CNT,
    CENTER_CNT,
    GROUP_CNT,
    SAVING_DEPOSIT,
    RECURRING_DEPOSIT,
    FIXED_DEPOSIT,
    VALUE_DATE
FROM ranked
WHERE rn = 1;
```

---

### 7. `v_coverage` — Metadata/data availability helper

> **Purpose**: Help the LLM know what data exists before it queries. Prevents "no data found" errors.

```sql
CREATE VIEW v_coverage AS
SELECT 
    'monthly' AS data_type,
    BR_CODE,
    MIN(MONTH_CODE) AS earliest_month,
    MAX(MONTH_CODE) AS latest_month,
    COUNT(DISTINCT MONTH_CODE) AS month_count,
    NULL AS earliest_date,
    NULL AS latest_date,
    NULL AS day_count
FROM v_monthly_flow
GROUP BY BR_CODE

UNION ALL

SELECT 
    'daily' AS data_type,
    BR_CODE,
    NULL AS earliest_month,
    NULL AS latest_month,
    NULL AS month_count,
    MIN(DATA_AS_OF_DATE) AS earliest_date,
    MAX(DATA_AS_OF_DATE) AS latest_date,
    COUNT(*) AS day_count
FROM v_daily_stock
GROUP BY BR_CODE;
```

---

## Additional Recommendations

### A. Consider adding `v_daily_stock_change`
Same concept as `v_monthly_stock_change` but for daily data. Useful for *"How many new members joined yesterday?"* — computed as `MEMBER_CNT - LAG(MEMBER_CNT)`.

### B. Nepali Calendar Mapping Table
You mentioned you're planning this. Here's a suggested schema:

```sql
CREATE TABLE nepali_calendar_map (
    english_date    DATE PRIMARY KEY,
    nepali_year     INT,
    nepali_month    INT,
    nepali_day      INT,
    nepali_date_str VARCHAR(12),   -- e.g., '2080-03-06'
    month_code      VARCHAR(7),    -- e.g., '2080/03' (matches MONTH_CODE)
    fiscal_year     VARCHAR(9),    -- e.g., '2079/80'
    month_name_np   NVARCHAR(20),  -- e.g., 'असार'
    month_name_en   VARCHAR(20),   -- e.g., 'Ashad'
    is_fiscal_start BIT            -- 1 if month = 04
);
```

This lets the LLM join any English date to a MONTH_CODE, and answer queries in either calendar.

### C. SQL Server Specific Notes

1. **No `WINDOW` clause**: SQL Server doesn't support named windows. Inline the `OVER()` in each function call.
2. **View-on-view performance**: `v_monthly_stock_change` builds on `v_monthly_stock`, which itself has a CTE. Consider **indexed views** or **materializing** the base deduplication if performance is an issue.
3. **String-based MONTH_CODE ordering**: `'2079/04' < '2079/05' < ... < '2079/12' < '2080/01'` — this sorts correctly as a string because of the `YYYY/MM` format. ✅

### D. Summary: View Selection Guide for the LLM

| User asks about... | Use this view |
|---|---|
| Disbursement, recovery, NPL for a month | `v_monthly_flow` |
| YTD totals, fiscal year aggregates | `v_monthly_flow_cumulative` |
| Loan outstanding, collateral loan at a point | `v_monthly_stock` |
| Growth/change in loan outstanding | `v_monthly_stock_change` |
| Member count, employee count on a date | `v_daily_stock` |
| Current/latest member count | `v_daily_current` |
| What data is available, date ranges | `v_coverage` |
