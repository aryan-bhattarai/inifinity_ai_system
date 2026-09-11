-- Step 1: Populate the DIM_DATE table first
INSERT INTO DIM_DATE (
	date_id, date_ad, year_ad, month_ad, day_ad, 
	day_of_week, day_name, is_weekend,
	date_bs, year_bs, month_bs, day_bs, month_name_bs,
	fiscal_year_bs
)
SELECT DISTINCT
	CONVERT(INT, FORMAT(c.ENG_DATE, 'yyyyMMdd')) AS date_id,
	c.ENG_DATE AS date_ad,
	YEAR(c.ENG_DATE) AS year_ad, MONTH(c.ENG_DATE) AS month_ad, DAY(c.ENG_DATE) AS day_ad,
	DATEPART(WEEKDAY, c.ENG_DATE) AS day_of_week,
	DATENAME(WEEKDAY, c.ENG_DATE) AS day_name, 
	CASE WHEN DATEPART(WEEKDAY, c.ENG_DATE) IN (1,7) THEN 1 ELSE 0 END AS is_weekend,
	CONVERT(VARCHAR(10), c.NEP_DATE, 23) AS date_bs,
	YEAR(c.NEP_DATE) AS year_bs,
	MONTH(c.NEP_DATE) AS month_bs,
	DAY(c.NEP_DATE) AS day_bs,
	c.NEP_MONTH AS month_name_bs,
	CASE
		WHEN MONTH(c.NEP_DATE) >= 4
		THEN CAST(YEAR(c.NEP_DATE) AS VARCHAR) + '/' + RIGHT(CAST(YEAR(c.NEP_DATE)+1 AS VARCHAR), 2)
		ELSE CAST(YEAR(c.NEP_DATE)-1 AS VARCHAR) + '/' + RIGHT(CAST(YEAR(c.NEP_DATE) AS VARCHAR), 2)
	END AS fiscal_year_bs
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
		WHERE d2.year_bs = DIM_DATE.year_bs AND d2.month_bs = DIM_DATE.month_bs
	) THEN 1 ELSE 0 END,
    is_month_end_bs = CASE WHEN date_id = (
            SELECT MAX(d2.date_id) FROM DIM_DATE d2
            WHERE d2.year_bs = DIM_DATE.year_bs AND d2.month_bs = DIM_DATE.month_bs
        ) THEN 1 ELSE 0 END;


-- Step 2: Populate the DIM_BRANCH	
INSERT INTO DIM_BRANCH (branch_code, branch_name)
SELECT DISTINCT BR_CODE, BR_NAME
FROM COPOMIS_LLM
WHERE BR_CODE IS NOT NULL;


-- Step 3: Populate DIM_ACCOUNT_HEAD 
INSERT INTO DIM_ACCOUNT_HEAD (
	head_code, head_name, head_name_clean, cs_sort_key,
	is_leaf, is_group_total, hierarchy_path,
    financial_category, financial_subcategory, is_cumulative_fy
)
SELECT DISTINCT	
	-- Extract numeric code from HEAD_NAME (e.g., '110.1' from '110.1 BUSINESS LOAN')
    LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) AS head_code,
    HEAD_NAME,
    LTRIM(RTRIM(HEAD_NAME)) AS head_name_clean,
    CS AS cs_sort_key,
    CASE WHEN ITEM = 'YES' THEN 1 ELSE 0 END AS is_leaf,
    CASE WHEN SHOW_TOTAL = 'YES' THEN 1 ELSE 0 END AS is_group_total,
    '/' + LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) AS hierarchy_path,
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
    END AS financial_category,
    NULL AS financial_subcategory, -- financial_subcategory (populate manually or with a mapping table)
    -- CASE WHEN CS >= '14' THEN 'DR' ELSE 'CR' END AS normal_balance_side, -- needs to be filled manually
    CASE WHEN CS LIKE '2[0-9]%' OR CS LIKE '3[0-9]%' THEN 1 ELSE 0 END AS is_cumulative_fy -- needs to be filled manually
FROM COPOMIS_LLM;


-- Fill up the parent_id column 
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


    -- Updating financial subcategory
UPDATE DIM_ACCOUNT_HEAD SET financial_subcategory =
        CASE
            WHEN head_code LIKE '10%'           THEN 'Share Capital'
            WHEN head_code LIKE '20%'           THEN 'Reserves & Funds'
            WHEN head_code LIKE '30%'           THEN 'Deposits'
            WHEN head_code LIKE '110%'          THEN 'Loans'
            WHEN head_code LIKE '40%'           THEN 'Borrowings'
            WHEN head_code LIKE '160%'          THEN 'Income'
            WHEN head_code LIKE '50%'           THEN 'Security Deposits'
            WHEN head_code LIKE '60%'           THEN 'Payables'
            WHEN head_code LIKE '70%'           THEN 'Other Liabilities'
            WHEN head_code LIKE '80%'           THEN 'Cash'
            WHEN head_code LIKE '90%'           THEN 'Bank Balance'
            WHEN head_code LIKE '100%'          THEN 'Investment'
            WHEN head_code LIKE '120%'          THEN 'Receivables'
            WHEN head_code LIKE '130%'          THEN 'Fixed Assets'
            WHEN head_code LIKE '140%'          THEN 'Other Assets'
            WHEN head_code LIKE '150.8%'        THEN 'Staff Expense'
            WHEN head_code LIKE '150.9%'        THEN 'Interest Expense'
            WHEN head_code LIKE '150.12%'       THEN 'Committee Expense'
            WHEN head_code LIKE '150.17%'       THEN 'Operating Expense'
            WHEN head_code LIKE '150%'          THEN 'Purchase Expense'
            WHEN head_code LIKE '160%'          THEN 'Interest & Other Income'
        END;



-- Step 4: Load FACT_DAILY_BALANCE

 INSERT INTO FACT_DAILY_BALANCE (
        date_id, account_head_id, branch_id,
        bal_current, bal_current_dr, bal_current_cr,
        bal_prev_month, bal_prev_year, bal_this_month, incr_decr_bal
    )
SELECT
    date_id, account_head_id, branch_id,
    bal_current, bal_current_dr, bal_current_cr,
    bal_prev_month, bal_prev_year, bal_this_month, incr_decr_bal
FROM (
    SELECT 
        CONVERT(INT, FORMAT(c.ENG_DATE, 'yyyyMMdd')) AS date_id,
        ah.account_head_id,
        br.branch_id,
        c.BAL_CURRENT AS bal_current,
        c.BAL_CURRENT_DR AS bal_current_dr,
        c.BAL_CURRENT_CR AS bal_current_cr,
        c.BAL_PREV_MONTH AS bal_prev_month,
        c.BAL_PREV_YEAR AS bal_prev_year,
        c.BAL_THIS_MONTH AS bal_this_month,
        TRY_CAST(c.INCR_DECR_BAL AS DECIMAL(18,2)) AS incr_decr_bal,

        -- This function assigns a "1" to the first row it finds. If it finds an exact duplicate, 
        -- it assigns a "2", "3", etc
        ROW_NUMBER() OVER (
            PARTITION BY CONVERT(INT, FORMAT(c.ENG_DATE, 'yyyyMMdd')), ah.account_head_id, br.branch_id
            ORDER BY c.BAL_CURRENT DESC
        ) AS rn
FROM COPOMIS_LLM c
JOIN DIM_ACCOUNT_HEAD ah ON LTRIM(RTRIM(c.HEAD_NAME)) = ah.head_name_clean
JOIN DIM_BRANCH br ON c.BR_CODE = br.branch_code
) deduplicated_data
WHERE rn = 1;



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
    -- Example: Total Deposits = all leaves under Head code 30.%'
     INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
     SELECT 
        mg.metric_group_id,
        ah.account_head_id,
        1
     FROM DIM_METRIC_GROUP mg
     CROSS JOIN DIM_ACCOUNT_HEAD ah
     WHERE mg.metric_name = 'Total Deposits' AND ah.is_leaf = 1 AND ah.head_code LIKE '30%';

     
    -- Total Loans = leaves under 110.%
    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
     SELECT 
        mg.metric_group_id,
        ah.account_head_id,
        1
     FROM DIM_METRIC_GROUP mg
     CROSS JOIN DIM_ACCOUNT_HEAD ah
     WHERE mg.metric_name = 'Total Loans' AND ah.is_leaf = 1 AND ah.head_code LIKE '110%';


    -- Cash & Bank = leaves under 80% and 90%
    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
     SELECT 
        mg.metric_group_id,
        ah.account_head_id,
        1
     FROM DIM_METRIC_GROUP mg
     CROSS JOIN DIM_ACCOUNT_HEAD ah
     WHERE mg.metric_name = 'Cash & Bank' AND ah.is_leaf = 1 AND (ah.head_code LIKE '80%' OR ah.head_code LIKE '90%');

    
    -- Total Investments = leaves under 100%
    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
     SELECT 
        mg.metric_group_id,
        ah.account_head_id,
        1
     FROM DIM_METRIC_GROUP mg
     CROSS JOIN DIM_ACCOUNT_HEAD ah
     WHERE mg.metric_name = 'Total Investments' AND ah.is_leaf = 1 AND ah.head_code LIKE '100%';


    -- Total Borrowings = leaves under 40%
    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
     SELECT 
        mg.metric_group_id,
        ah.account_head_id,
        1
     FROM DIM_METRIC_GROUP mg
     CROSS JOIN DIM_ACCOUNT_HEAD ah
     WHERE mg.metric_name = 'Total Borrowings' AND ah.is_leaf = 1 AND ah.head_code LIKE '40%';

    
    -- Total Income = leaves under 160%
    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
     SELECT 
        mg.metric_group_id,
        ah.account_head_id,
        1
     FROM DIM_METRIC_GROUP mg
     CROSS JOIN DIM_ACCOUNT_HEAD ah
     WHERE mg.metric_name = 'Total Income' AND ah.is_leaf = 1 AND ah.head_code LIKE '160%';

    
    -- Total Expenses = leaves under 150%
    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
     SELECT 
        mg.metric_group_id,
        ah.account_head_id,
        1
     FROM DIM_METRIC_GROUP mg
     CROSS JOIN DIM_ACCOUNT_HEAD ah
     WHERE mg.metric_name = 'Total Expenses' AND ah.is_leaf = 1 AND ah.head_code LIKE '150%';


    -- Share Capital = leaves under 10%
    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
     SELECT 
        mg.metric_group_id,
        ah.account_head_id,
        1
     FROM DIM_METRIC_GROUP mg
     CROSS JOIN DIM_ACCOUNT_HEAD ah
     WHERE mg.metric_name = 'Share Capital' AND ah.is_leaf = 1 AND ah.head_code LIKE '10%';


    -- Reserves & Funds = leaves under 20%
    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
     SELECT 
        mg.metric_group_id,
        ah.account_head_id,
        1
     FROM DIM_METRIC_GROUP mg
     CROSS JOIN DIM_ACCOUNT_HEAD ah
     WHERE mg.metric_name = 'Reserves & Funds' AND ah.is_leaf = 1 AND ah.head_code LIKE '20%';


    -- Net Interest Income = interest income (+1) minus interest expense (-1)
    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1  -- positive: interest income
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Net Interest Income' AND ah.is_leaf = 1
      AND ah.financial_subcategory = 'Interest & Other Income';

    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, -1  -- negative: interest expense
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Net Interest Income' AND ah.is_leaf = 1
      AND ah.financial_subcategory = 'Interest Expense';


    -- Net Profit = Income (+1) minus Expense (-1)
    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Net Profit' AND ah.is_leaf = 1 
        AND ah.head_code LIKE '160%';

    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, -1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Net Profit' AND ah.is_leaf = 1
      AND ah.head_code LIKE '150%';

     -- 1. Liquid Assets = Cash (80%) + Bank (90%) + Investments (100%)
    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Liquid Assets' AND ah.is_leaf = 1
        AND (ah.head_code LIKE '80%' OR ah.head_code LIKE '90%' OR ah.head_code LIKE '100%');


    -- 2. Total Equity = Share Capital (10%) + Reserves & Funds (20%)
    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Total Equity' AND ah.is_leaf = 1
        AND (ah.head_code LIKE '10%' OR ah.head_code LIKE '20%');


    -- 3. Total Liabilities = Deposits (30%) + Borrowings (40%) + Security Dep (50%) + Payables (60%) + Other (70%)
    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Total Liabilities' AND ah.is_leaf = 1
        AND (ah.head_code LIKE '30%' OR ah.head_code LIKE '40%' OR ah.head_code LIKE '50%'
            OR ah.head_code LIKE '60%' OR ah.head_code LIKE '70%');


    -- 4. Total Assets = Cash (80%) + Bank (90%) + Invest (100%) + Loans (110%) + Recv (120%) + Fixed (130%) + Other (140%)
    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Total Assets' AND ah.is_leaf = 1
        AND (ah.head_code LIKE '80%' OR ah.head_code LIKE '90%' OR ah.head_code LIKE '100%'
            OR ah.head_code LIKE '110%' OR ah.head_code LIKE '120%' OR ah.head_code LIKE '130%' OR ah.head_code LIKE '140%');

-- MIGRATION SCRIPT FOR AGG_DAILY_METRICS

 -- Step 1: Calculate the base metric values for ALL historical dates at once
    INSERT INTO AGG_DAILY_METRICS (date_id, branch_id, metric_group_id, metric_value)
    SELECT
        f.date_id, f.branch_id, mg.metric_group_id, SUM(f.bal_current * ma.sign_multiplier)
    FROM FACT_DAILY_BALANCE f
    JOIN MAP_METRIC_ACCOUNT ma ON f.account_head_id = ma.account_head_id
    JOIN DIM_METRIC_GROUP mg ON ma.metric_group_id = mg.metric_group_id
    GROUP BY f.date_id, f.branch_id, mg.metric_group_id;

    -- Step 2: Fast-update "Prior Day" values using SQL Window Functions
    WITH CTE_Lag AS (
        SELECT
            date_id, branch_id, metric_group_id, metric_value,
            LAG(metric_value, 1) OVER (PARTITION BY branch_id, metric_group_id ORDER BY date_id) AS prev_day_val
        FROM AGG_DAILY_METRICS
    )
    UPDATE m
    SET
        m.val_prev_day = c.prev_day_val,
        m.chg_day_abs = m.metric_value - c.prev_day_val,
        m.chg_day_pct = CASE WHEN c.prev_day_val <> 0
                        THEN TRY_CAST(((CAST(m.metric_value AS FLOAT) - CAST(c.prev_day_val AS FLOAT)) / CAST(c.prev_day_val AS
  FLOAT)) * 100.0 AS DECIMAL(18,4)) END
    FROM AGG_DAILY_METRICS m
    JOIN CTE_Lag c ON m.date_id = c.date_id AND m.branch_id = c.branch_id AND m.metric_group_id = c.metric_group_id;

    -- Step 3: Update Month-End and Year-Over-Year using OUTER APPLY
    UPDATE m SET
        val_prev_month_end = pm.metric_value,
        chg_month_abs = m.metric_value - pm.metric_value,
        chg_month_pct = CASE WHEN pm.metric_value <> 0
                             THEN TRY_CAST(((CAST(m.metric_value AS FLOAT) - CAST(pm.metric_value AS FLOAT)) / CAST(pm.metric_value
  AS FLOAT)) * 100.0 AS DECIMAL(18,4)) END,
        val_prev_year = py.metric_value,
        chg_yoy_abs = m.metric_value - py.metric_value,
        chg_yoy_pct = CASE WHEN py.metric_value <> 0
                           THEN TRY_CAST(((CAST(m.metric_value AS FLOAT) - CAST(py.metric_value AS FLOAT)) / CAST(py.metric_value
  AS FLOAT)) * 100.0 AS DECIMAL(18,4)) END
    FROM AGG_DAILY_METRICS m
    OUTER APPLY (
        SELECT TOP 1 am2.metric_value
        FROM AGG_DAILY_METRICS am2
        JOIN DIM_DATE d2 ON am2.date_id = d2.date_id
        WHERE am2.metric_group_id = m.metric_group_id AND am2.branch_id = m.branch_id AND d2.is_month_end_bs = 1 AND am2.date_id <
  m.date_id
        ORDER BY am2.date_id DESC
    ) pm
    OUTER APPLY (
        SELECT TOP 1 metric_value FROM AGG_DAILY_METRICS
        WHERE metric_group_id = m.metric_group_id AND branch_id = m.branch_id AND date_id BETWEEN (m.date_id - 10100) AND (m.
  date_id - 9900)
        ORDER BY ABS(date_id - (m.date_id - 10000))
    ) py;


    -- MIGRATION SCRIPT FOR AGG_RATIO_DAILY
    WITH DailyMetrics AS (
        SELECT
            m.date_id, m.branch_id,
            MAX(CASE WHEN mg.metric_name = 'Total Loans' THEN m.metric_value ELSE 0 END) AS TotalLoans,
            MAX(CASE WHEN mg.metric_name = 'Total Deposits' THEN m.metric_value ELSE 0 END) AS TotalDeposits,
            MAX(CASE WHEN mg.metric_name = 'Liquid Assets' THEN m.metric_value ELSE 0 END) AS LiquidAssets,
            MAX(CASE WHEN mg.metric_name = 'Total Borrowings' THEN m.metric_value ELSE 0 END) AS TotalBorrowings,
            MAX(CASE WHEN mg.metric_name = 'Total Assets' THEN m.metric_value ELSE 0 END) AS TotalAssets,
            MAX(CASE WHEN mg.metric_name = 'Total Investments' THEN m.metric_value ELSE 0 END) AS TotalInvestments,
            MAX(CASE WHEN mg.metric_name = 'Total Expenses' THEN m.metric_value ELSE 0 END) AS TotalExpenses,
            MAX(CASE WHEN mg.metric_name = 'Total Income' THEN m.metric_value ELSE 0 END) AS TotalIncome,
            MAX(CASE WHEN mg.metric_name = 'Cash & Bank' THEN m.metric_value ELSE 0 END) AS CashAndBank,
            MAX(CASE WHEN mg.metric_name = 'Net Interest Income' THEN m.metric_value ELSE 0 END) AS NetInterestIncome
       FROM AGG_DAILY_METRICS m
       JOIN DIM_METRIC_GROUP mg ON m.metric_group_id = mg.metric_group_id
       GROUP BY m.date_id, m.branch_id
    )
    INSERT INTO AGG_RATIO_DAILY (
        date_id, branch_id,
        loan_to_deposit, liquid_assets_to_deposit, borrowing_to_deposit,
        loan_to_assets, investment_to_assets, borrowing_to_assets,
        expense_to_income, cash_to_deposit, net_interest_income
    )
    SELECT
       date_id, branch_id,
       CASE WHEN TotalDeposits > 0 THEN (CAST(TotalLoans AS FLOAT) / CAST(TotalDeposits AS FLOAT)) * 100.0 ELSE NULL END,
       CASE WHEN TotalDeposits > 0 THEN (CAST(LiquidAssets AS FLOAT) / CAST(TotalDeposits AS FLOAT)) * 100.0 ELSE NULL END,
       CASE WHEN TotalDeposits > 0 THEN (CAST(TotalBorrowings AS FLOAT) / CAST(TotalDeposits AS FLOAT)) * 100.0 ELSE NULL END,
       CASE WHEN TotalAssets > 0 THEN (CAST(TotalLoans AS FLOAT) / CAST(TotalAssets AS FLOAT)) * 100.0 ELSE NULL END,
       CASE WHEN TotalAssets > 0 THEN (CAST(TotalInvestments AS FLOAT) / CAST(TotalAssets AS FLOAT)) * 100.0 ELSE NULL END,
       CASE WHEN TotalAssets > 0 THEN (CAST(TotalBorrowings AS FLOAT) / CAST(TotalAssets AS FLOAT)) * 100.0 ELSE NULL END,
       CASE WHEN TotalIncome > 0 THEN (CAST(TotalExpenses AS FLOAT) / CAST(TotalIncome AS FLOAT)) * 100.0 ELSE NULL END,
       CASE WHEN TotalDeposits > 0 THEN (CAST(CashAndBank AS FLOAT) / CAST(TotalDeposits AS FLOAT)) * 100.0 ELSE NULL END,
       NetInterestIncome
    FROM DailyMetrics;


    -- MIGRATION SCRIPT FOR AGG_ROLLING_STATS
    WITH RawStats AS (
        SELECT
               date_id, account_head_id, branch_id, bal_current,
               AVG(bal_current) OVER (PARTITION BY account_head_id, branch_id ORDER BY date_id ROWS BETWEEN 6 PRECEDING AND CURRENT
  ROW) as avg_7d,
               AVG(bal_current) OVER (PARTITION BY account_head_id, branch_id ORDER BY date_id ROWS BETWEEN 29 PRECEDING AND
  CURRENT ROW) as avg_30d,
               AVG(bal_current) OVER (PARTITION BY account_head_id, branch_id ORDER BY date_id ROWS BETWEEN 89 PRECEDING AND
  CURRENT ROW) as avg_90d,
               AVG(bal_current) OVER (PARTITION BY account_head_id, branch_id ORDER BY date_id ROWS BETWEEN 364 PRECEDING AND
  CURRENT ROW) as avg_365d,
               STDEV(bal_current) OVER (PARTITION BY account_head_id, branch_id ORDER BY date_id ROWS BETWEEN 29 PRECEDING AND
  CURRENT ROW) as stddev_30d,
               STDEV(bal_current) OVER (PARTITION BY account_head_id, branch_id ORDER BY date_id ROWS BETWEEN 89 PRECEDING AND
  CURRENT ROW) as stddev_90d,
               MIN(bal_current) OVER (PARTITION BY account_head_id, branch_id ORDER BY date_id ROWS BETWEEN 364 PRECEDING AND
  CURRENT ROW) as min_365d,
               MAX(bal_current) OVER (PARTITION BY account_head_id, branch_id ORDER BY date_id ROWS BETWEEN 364 PRECEDING AND
  CURRENT ROW) as max_365d
       FROM FACT_DAILY_BALANCE
    )
    INSERT INTO AGG_ROLLING_STATS (
            date_id, account_head_id, branch_id,
            avg_7d, avg_30d, avg_90d, avg_365d,
            stddev_30d, stddev_90d, zscore_30d, ZSCORE_90D,
            min_365d, max_365d, is_12m_high, is_12m_low, coeff_of_variation_30d
    )
    SELECT
        date_id, account_head_id, branch_id,
        avg_7d, avg_30d, avg_90d, avg_365d, stddev_30d, stddev_90d,
        CASE WHEN stddev_30d > 0 THEN TRY_CAST((CAST(bal_current AS FLOAT) - CAST(avg_30d AS FLOAT)) / CAST(stddev_30d AS FLOAT) AS
  DECIMAL(18,4)) ELSE 0 END AS zscore_30d,
        CASE WHEN stddev_90d > 0 THEN TRY_CAST((CAST(bal_current AS FLOAT) - CAST(avg_90d AS FLOAT)) / CAST(stddev_90d AS FLOAT) AS
  DECIMAL(18,4)) ELSE 0 END AS ZSCORE_90D,
        min_365d, max_365d,
        CASE WHEN bal_current = max_365d THEN 1 ELSE 0 END AS is_12m_high,
        CASE WHEN bal_current = min_365d THEN 1 ELSE 0 END AS is_12m_low,
        CASE WHEN avg_30d <> 0 THEN TRY_CAST(CAST(stddev_30d AS FLOAT) / ABS(CAST(avg_30d AS FLOAT)) AS DECIMAL(18,4)) ELSE 0 END
  AS coeff_of_variation_30d
    FROM RawStats;


    -- MIGRATION SCRIPT FOR AGG_CAGR
    WITH Periods AS (
      SELECT 1 AS period_years UNION ALL
      SELECT 3 UNION ALL
      SELECT 5
    )
    INSERT INTO AGG_CAGR (as_of_date_id, metric_group_id, branch_id, period_years, beginning_value, ending_value, cagr_pct)
    SELECT
      m.date_id, m.metric_group_id, m.branch_id, p.period_years, hist.metric_value AS beginning_value, m.metric_value AS
  ending_value,
      CASE WHEN hist.metric_value > 0 AND m.metric_value > 0
           THEN TRY_CAST((POWER(CAST(m.metric_value AS FLOAT) / CAST(hist.metric_value AS FLOAT), 1.0 / p.period_years) - 1.0) *
  100.0 AS DECIMAL(18,4))
           ELSE NULL END AS cagr_pct
    FROM AGG_DAILY_METRICS m
    CROSS JOIN Periods p
    OUTER APPLY (
        SELECT TOP 1 metric_value FROM AGG_DAILY_METRICS h
        WHERE h.metric_group_id = m.metric_group_id AND h.branch_id = m.branch_id
          AND h.date_id BETWEEN m.date_id - (p.period_years * 10000) - 100 AND m.date_id - (p.period_years * 10000) + 100
        ORDER BY ABS(h.date_id - (m.date_id - (p.period_years * 10000))) ASC
    ) hist;
