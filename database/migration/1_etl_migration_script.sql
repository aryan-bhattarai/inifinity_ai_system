  -- Step 1: Populate DIM_DATE FIRST
    INSERT INTO DIM_DATE (
        date_id, date_ad, year_ad, month_ad, day_ad,
        day_of_week, day_name, is_weekend,
        date_bs, year_bs, month_bs, day_bs, month_name_bs,
        fiscal_year_bs
    )
    SELECT DISTINCT
        CONVERT(INT, FORMAT(c.ENG_DATE, 'yyyyMMdd')),
        c.ENG_DATE,
        YEAR(c.ENG_DATE), MONTH(c.ENG_DATE), DAY(c.ENG_DATE),
        DATEPART(WEEKDAY, c.ENG_DATE),
        DATENAME(WEEKDAY, c.ENG_DATE),
        CASE WHEN DATEPART(WEEKDAY, c.ENG_DATE) IN (1,7) THEN 1 ELSE 0 END,
        CONVERT(VARCHAR(10), c.NEP_DATE, 23),
        YEAR(c.NEP_DATE),
        MONTH(c.NEP_DATE),
        DAY(c.NEP_DATE),
        c.NEP_MONTH,
        CASE
            WHEN MONTH(c.NEP_DATE) >= 4
            THEN CAST(YEAR(c.NEP_DATE) AS VARCHAR) + '/' + RIGHT(CAST(YEAR(c.NEP_DATE)+1 AS VARCHAR),2)
            ELSE CAST(YEAR(c.NEP_DATE)-1 AS VARCHAR) + '/' + RIGHT(CAST(YEAR(c.NEP_DATE) AS VARCHAR),2)
        END
    FROM COPOMIS_LLM c
    WHERE c.ENG_DATE IS NOT NULL
      AND NOT EXISTS (
          SELECT 1 FROM DIM_DATE d
          WHERE d.date_id = CONVERT(INT, FORMAT(c.ENG_DATE, 'yyyyMMdd'))
      );

-- Update fiscal year columns
UPDATE DIM_DATE SET
    is_fiscal_year_start = CASE WHEN month_bs = 4 AND day_bs = 1 THEN 1 ELSE 0 END,
    is_fiscal_year_end = CASE WHEN month_bs = 3 AND date_id = (
        SELECT MAX(d2.date_id) FROM DIM_DATE d2
        WHERE d2.year_bs = DIM_DATE.year_bs AND d2.month_bs = 3
    ) THEN 1 ELSE 0 END,
    is_month_end_bs = CASE WHEN date_id = (
        SELECT MAX(d2.date_id) FROM DIM_DATE d2
        WHERE d2.year_bs = DIM_DATE.year_bs AND d2.month_bs = DIM_DATE.month_bs
    ) THEN 1 ELSE 0 END;

-- Step 2: Populate DIM_BRANCH
INSERT INTO DIM_BRANCH (branch_code, branch_name)
SELECT DISTINCT BR_CODE, BR_NAME 
FROM COPOMIS_LLM
WHERE BR_CODE IS NOT NULL;

-- Step 3: Populate DIM_ACCOUNT_HEAD (simplified — needs manual hierarchy mapping)
INSERT INTO DIM_ACCOUNT_HEAD (
    head_code, head_name, head_name_clean, cs_sort_key,
    hierarchy_level, is_leaf, is_group_total, hierarchy_path,
    financial_category, financial_subcategory, normal_balance_side, is_cumulative_fy
)
SELECT DISTINCT
    -- Extract numeric code from HEAD_NAME (e.g., '110.1' from '110.1 BUSINESS LOAN')
    LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) AS head_code,
    HEAD_NAME,
    LTRIM(RTRIM(HEAD_NAME)) AS head_name_clean,
    CS AS cs_sort_key,
    CASE WHEN ITEM = 'YES' THEN 2 ELSE 1 END AS hierarchy_level,
    CASE WHEN ITEM = 'YES' THEN 1 ELSE 0 END AS is_leaf,
    CASE WHEN SHOW_TOTAL = 'YES' THEN 1 ELSE 0 END AS is_group_total,
    '/' + LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))),
    -- Map financial category based on CS code ranges
    CASE 
        WHEN CS LIKE '01%' OR CS LIKE '02%' THEN 'EQUITY'
        WHEN CS LIKE '03%' THEN 'LIABILITY'  -- Deposits
        WHEN CS LIKE '04%' THEN 'LIABILITY'  -- Borrowings
        WHEN CS LIKE '05%' THEN 'LIABILITY'  -- Security Deposits
        WHEN CS LIKE '06%' OR CS LIKE '07%' OR CS LIKE '08%' THEN 'LIABILITY'
        WHEN CS LIKE '14%' OR CS LIKE '15%' THEN 'ASSET'  -- Cash, Bank
        WHEN CS LIKE '16%' THEN 'ASSET'      -- Investment
        WHEN CS LIKE '17%' THEN 'ASSET'      -- Loans
        WHEN CS LIKE '18%' OR CS LIKE '19%' THEN 'ASSET'  -- Receivables, Fixed Assets
        WHEN CS LIKE '2[0-9]%' THEN 'EXPENSE'
        WHEN CS LIKE '3[0-9]%' THEN 'INCOME'
        ELSE 'OTHER'
    END,
    NULL, -- financial_subcategory (populate manually or with a mapping table)
    CASE WHEN CS >= '14' THEN 'DR' ELSE 'CR' END,
    CASE WHEN CS LIKE '2[0-9]%' OR CS LIKE '3[0-9]%' THEN 1 ELSE 0 END
FROM COPOMIS_LLM;


-- Run AFTER DIM_ACCOUNT_HEAD is populated
UPDATE DIM_ACCOUNT_HEAD SET parent_id = NULL;

    -- Walk up: try removing last segment, then next, until a match is found
    ;WITH ParentLookup AS (
        SELECT
            child.account_head_id,
            child.head_code,
            -- Level 1: strip last segment (e.g., '150.17.8' → '150.17')
            CASE WHEN CHARINDEX('.', child.head_code) > 0
                 THEN LEFT(child.head_code, LEN(child.head_code) - CHARINDEX('.', REVERSE(child.head_code)))
            END AS parent_l1
        FROM DIM_ACCOUNT_HEAD child
        WHERE CHARINDEX('.', child.head_code) > 0  -- skip roots (no dot)
    ),
    ParentL2 AS (
        SELECT *,
            -- Level 2: strip one more segment (e.g., '150.17' → '150', '20.2' → '20')
            CASE WHEN CHARINDEX('.', parent_l1) > 0
                 THEN LEFT(parent_l1, LEN(parent_l1) - CHARINDEX('.', REVERSE(parent_l1)))
            END AS parent_l2
        FROM ParentLookup
    ),
    ParentL3 AS (
        SELECT *,
            -- Level 3: one more (e.g., '150' → NULL, but '20.2.1' → '20.2' → '20')
            CASE WHEN parent_l2 IS NOT NULL AND CHARINDEX('.', parent_l2) > 0
                 THEN LEFT(parent_l2, LEN(parent_l2) - CHARINDEX('.', REVERSE(parent_l2)))
            END AS parent_l3
        FROM ParentL2
    )
    UPDATE ah SET
        parent_id = COALESCE(p1.account_head_id, p2.account_head_id, p3.account_head_id)
    FROM DIM_ACCOUNT_HEAD ah
    JOIN ParentL3 pl ON ah.account_head_id = pl.account_head_id
    LEFT JOIN DIM_ACCOUNT_HEAD p1 ON p1.head_code = pl.parent_l1  -- try exact parent first
    LEFT JOIN DIM_ACCOUNT_HEAD p2 ON p2.head_code = pl.parent_l2  -- fallback one level up
    LEFT JOIN DIM_ACCOUNT_HEAD p3 ON p3.head_code = pl.parent_l3; -- fallback two levels up

-- Step 4: Load FACT_DAILY_BALANCE
INSERT INTO FACT_DAILY_BALANCE (
    date_id, account_head_id, branch_id,
    bal_current, bal_current_dr, bal_current_cr,
    bal_prev_month, bal_prev_year, bal_this_month, incr_decr_bal
)
SELECT
    CONVERT(INT, FORMAT(c.ENG_DATE, 'yyyyMMdd')) AS date_id,
    ah.account_head_id,
    br.branch_id,
    c.BAL_CURRENT,
    c.BAL_CURRENT_DR,
    c.BAL_CURRENT_CR,
    c.BAL_PREV_MONTH,
    c.BAL_PREV_YEAR,
    c.BAL_THIS_MONTH,
    TRY_CAST(c.INCR_DECR_BAL AS DECIMAL(18,2))
FROM COPOMIS_LLM c
JOIN DIM_ACCOUNT_HEAD ah ON LTRIM(RTRIM(c.HEAD_NAME)) = ah.head_name_clean
JOIN DIM_BRANCH br ON c.BR_CODE = br.branch_code;


-- Updating financial subcategory
UPDATE DIM_ACCOUNT_HEAD SET financial_subcategory =
        CASE
            WHEN cs_sort_key IN ('01','02')              THEN 'Share Capital'
            WHEN cs_sort_key LIKE '03%'                  THEN 'Reserves & Funds'
            WHEN cs_sort_key LIKE '04%'                  THEN 'Deposits'
            WHEN cs_sort_key LIKE '05%'                  THEN 'Borrowings'
            WHEN cs_sort_key LIKE '06%'                  THEN 'Security Deposits'
            WHEN cs_sort_key LIKE '07%'                  THEN 'Payables'
            WHEN cs_sort_key LIKE '08%'                  THEN 'Other Liabilities'
            WHEN cs_sort_key = '09'                      THEN 'Net Profit/Loss'
            WHEN cs_sort_key LIKE '10%'                  THEN 'Cash'
            WHEN cs_sort_key LIKE '11%'                  THEN 'Bank Balance'
            WHEN cs_sort_key LIKE '12%'                  THEN 'Investments'
            WHEN cs_sort_key LIKE '13%'                  THEN 'Loans'
            WHEN cs_sort_key LIKE '14%'                  THEN 'Receivables'
            WHEN cs_sort_key = '15'                      THEN 'Receivables'
            WHEN cs_sort_key LIKE '16%'                  THEN 'Fixed Assets'
            WHEN cs_sort_key LIKE '17%'                  THEN 'Other Assets'
            WHEN cs_sort_key IN ('18','19')              THEN 'Purchase Expense'
            WHEN cs_sort_key LIKE '20%'                  THEN 'Staff Expense'
            WHEN cs_sort_key LIKE '22%'                  THEN 'Interest Expense'
            WHEN cs_sort_key LIKE '23%'                  THEN 'Committee Expense'
            WHEN cs_sort_key IN ('21') OR cs_sort_key LIKE '24%' OR cs_sort_key LIKE '25%' OR cs_sort_key LIKE '26%'
                 OR cs_sort_key LIKE '27%' OR cs_sort_key LIKE '28%' OR cs_sort_key LIKE '29%'
                                                THEN 'Operating Expense'
            WHEN cs_sort_key LIKE '3[0-9]%'              THEN 'Interest Income'
            WHEN cs_sort_key LIKE '31%' OR cs_sort_key LIKE '32%' THEN 'Other Income'
            ELSE 'Unclassified'
        END;


-- Seed data for DIM_METRIC_GROUP
INSERT INTO DIM_METRIC_GROUP (metric_name, metric_description, calculation_rule, guardrail_note) VALUES
    ('Total Deposits',       'Sum of all deposit account heads (30.x leaves)',                     'SUM', 'Use governed hierarchy. Leaves only.'),
    ('Total Loans',          'Sum of all loan investment heads (110.x leaves)',                     'SUM', 'Confirm gross vs net presentation.'),
    ('Total Income',         'Sum of all income heads (160.x leaves)',                              'SUM', 'Cumulative within FY.'),
    ('Total Expenses',       'Sum of all expense heads (150.x leaves)',                             'SUM', 'Cumulative within FY.'),
    ('Cash & Bank',          'Cash in hand + bank balances (80.x + 90.x leaves)',                   'SUM', NULL),
    ('Total Investments',    'Sum of all investment heads (100.x leaves)',                           'SUM', NULL),
    ('Total Borrowings',     'Sum of all borrowing heads (40.x leaves)',                             'SUM', NULL),
    ('Share Capital',        'Paid-up share capital (10.x leaves)',                                  'SUM', NULL),
    ('Reserves & Funds',     'All reserve and fund heads (20.x leaves)',                             'SUM', NULL),
    ('Liquid Assets',        'Cash + Bank + eligible liquid investments (80.x + 90.x + 100.x)',      'SUM', 'Eligibility must be configured.'),
    ('Total Liabilities',    'Deposits + Borrowings + Security Deposits + Payables + Other Liabilities', 'SUM', NULL),
    ('Total Assets',         'Cash + Bank + Investments + Loans + Receivables + Fixed + Other Assets',    'SUM', NULL),
    ('Total Equity',         'Share Capital + Reserves & Funds',                                     'SUM', NULL),
    ('Net Interest Income',  'Interest income minus interest expense',                               'NET', 'Map all interest heads.'),
    ('Net Profit',           'Total Income minus Total Expenses',                                    'NET', 'Cumulative FY figures.');



-- Seed MAP_METRIC_ACCOUNT
 -- Example: Total Deposits = all leaves under CS '04%'
    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT
        mg.metric_group_id,
        ah.account_head_id,
        1
    FROM DIM_METRIC_GROUP mg
    CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Total Deposits' AND ah.is_leaf = 1 AND ah.cs_sort_key LIKE '04%';

    -- Total Loans = leaves under CS '13%'
    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Total Loans' AND ah.is_leaf = 1 AND ah.cs_sort_key LIKE '13%';

    -- Cash & Bank = leaves under CS '10%' + '11%'
    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Cash & Bank' AND ah.is_leaf = 1 AND ah.cs_sort_key LIKE '1[01]%';

    -- Total Investments = leaves under CS '12%'
    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Total Investments' AND ah.is_leaf = 1 AND ah.cs_sort_key LIKE '12%';

    -- Total Borrowings = leaves under CS '05%'
    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Total Borrowings' AND ah.is_leaf = 1 AND ah.cs_sort_key LIKE '05%';

    -- Total Income = leaves under CS '3x%'  (30+)
    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Total Income' AND ah.is_leaf = 1 AND ah.cs_sort_key LIKE '3[0-9]%';

    -- Total Expenses = leaves under CS '18%' to '29%'
    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Total Expenses' AND ah.is_leaf = 1
      AND ah.cs_sort_key >= '18' AND ah.cs_sort_key < '30';

    -- Share Capital = leaves under CS '01%' or '02%'
    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Share Capital' AND ah.is_leaf = 1 AND ah.cs_sort_key LIKE '0[12]%';

    -- Reserves & Funds = leaves under CS '03%'
    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Reserves & Funds' AND ah.is_leaf = 1 AND ah.cs_sort_key LIKE '03%';

    -- Net Interest Income = interest income (+1) minus interest expense (-1)
    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1  -- positive: interest income
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Net Interest Income' AND ah.is_leaf = 1
      AND ah.financial_subcategory = 'Interest Income';

    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, -1  -- negative: interest expense
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Net Interest Income' AND ah.is_leaf = 1
      AND ah.financial_subcategory = 'Interest Expense';

    -- Net Profit = Income (+1) minus Expense (-1)
    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Net Profit' AND ah.is_leaf = 1 AND ah.cs_sort_key >= '30';

    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, -1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Net Profit' AND ah.is_leaf = 1
      AND ah.cs_sort_key >= '18' AND ah.cs_sort_key < '30';