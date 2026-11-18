-- =============================================================================
-- Master ETL Migration Script
-- =============================================================================
USE [INFINITY_120_001];

BEGIN TRY
    BEGIN TRANSACTION;

    -- ==========================================
    -- 1. Populate DIM_DATE
    -- ==========================================
    PRINT 'Populating DIM_DATE...';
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
        -- From the month number: the source's NEP_MONTH does not match NEP_DATE (see 6_...).
        CASE MONTH(c.NEP_DATE)
            WHEN 1 THEN 'BAISAKH'  WHEN 2 THEN 'JESTHA'   WHEN 3 THEN 'ASHADH'
            WHEN 4 THEN 'SHRAWAN'  WHEN 5 THEN 'BHADRA'   WHEN 6 THEN 'ASHWIN'
            WHEN 7 THEN 'KARTIK'   WHEN 8 THEN 'MANGSIR'  WHEN 9 THEN 'POUSH'
            WHEN 10 THEN 'MAGH'    WHEN 11 THEN 'FALGUN'  WHEN 12 THEN 'CHAITRA'
        END,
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

    -- ==========================================
    -- 2. Populate DIM_BRANCH
    -- ==========================================
    PRINT 'Populating DIM_BRANCH...';
    INSERT INTO DIM_BRANCH (branch_code, branch_name)
    SELECT DISTINCT BR_CODE, BR_NAME 
    FROM COPOMIS_LLM
    WHERE BR_CODE IS NOT NULL
      AND NOT EXISTS (SELECT 1 FROM DIM_BRANCH b WHERE b.branch_code = COPOMIS_LLM.BR_CODE);

    -- ==========================================
    -- 3. Populate DIM_ACCOUNT_HEAD
    -- ==========================================
    PRINT 'Populating DIM_ACCOUNT_HEAD...';
    INSERT INTO DIM_ACCOUNT_HEAD (
        head_code, head_name, head_name_clean, cs_sort_key,
        is_leaf, is_group_total, hierarchy_path,
        financial_category, financial_subcategory, is_cumulative_fy
    )
    SELECT DISTINCT
        LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) AS head_code,
        HEAD_NAME,
        LTRIM(RTRIM(HEAD_NAME)) AS head_name_clean,
        CS AS cs_sort_key,
        CASE WHEN ITEM = 'YES' THEN 1 ELSE 0 END AS is_leaf,
        CASE WHEN SHOW_TOTAL = 'YES' THEN 1 ELSE 0 END AS is_group_total,
        '/' + LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))),
        
        -- Corrected Financial Category based on head_code (Migration 3 logic)
        CASE 
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '10%' THEN 'EQUITY'
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '20%' THEN 'EQUITY'
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '30%' THEN 'LIABILITY'
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '40%' THEN 'LIABILITY'
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '50%' THEN 'LIABILITY'
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '60%' THEN 'LIABILITY'
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '70%' THEN 'LIABILITY'
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '80%' THEN 'ASSET'
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '90%' THEN 'ASSET'
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '100%' THEN 'ASSET'
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '110%' THEN 'ASSET'
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '120%' THEN 'ASSET'
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '130%' THEN 'ASSET'
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '140%' THEN 'ASSET'
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '150%' THEN 'EXPENSE'
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '160%' THEN 'INCOME'
            ELSE 'OTHER'
        END AS financial_category,
        
        -- Corrected Financial Subcategory
        CASE 
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '10%' THEN 'Share Capital'
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '20%' THEN 'Reserves & Funds'
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '30%' THEN 'Deposits'
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '40%' THEN 'Borrowings'
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '80%' THEN 'Cash'
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '90%' THEN 'Bank Balance'
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '100%' THEN 'Investments'
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '110%' THEN 'Loans'
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '140%' THEN 'Other Assets'
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '160%' AND HEAD_NAME LIKE '%INTEREST%' THEN 'Interest Income'
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '160%' THEN 'Other Income'
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '150%' AND CS LIKE '22%' THEN 'Interest Expense'
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '150%' AND CS LIKE '20%' THEN 'Staff Expense'
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '150%' THEN 'Operating Expense'
            ELSE 'Unclassified'
        END AS financial_subcategory,
        
        -- Corrected is_cumulative_fy (Stock vs Flow)
        CASE 
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '150%' THEN 1 
            WHEN LTRIM(RTRIM(LEFT(LTRIM(HEAD_NAME), CHARINDEX(' ', LTRIM(HEAD_NAME) + ' ') - 1))) LIKE '160%' THEN 1 
            ELSE 0 
        END AS is_cumulative_fy
    FROM COPOMIS_LLM
    WHERE NOT EXISTS (
        SELECT 1 FROM DIM_ACCOUNT_HEAD d 
        WHERE d.head_name_clean = LTRIM(RTRIM(COPOMIS_LLM.HEAD_NAME))
    );

    -- ==========================================
    -- 4. Hierarchy Linking
    -- ==========================================
    PRINT 'Linking Hierarchies...';
    UPDATE DIM_ACCOUNT_HEAD SET parent_id = NULL;

    ;WITH ParentLookup AS (
        SELECT
            child.account_head_id,
            child.head_code,
            CASE WHEN CHARINDEX('.', child.head_code) > 0
                 THEN LEFT(child.head_code, LEN(child.head_code) - CHARINDEX('.', REVERSE(child.head_code)))
            END AS parent_l1
        FROM DIM_ACCOUNT_HEAD child
        WHERE CHARINDEX('.', child.head_code) > 0
    ),
    ParentL2 AS (
        SELECT *,
            CASE WHEN CHARINDEX('.', parent_l1) > 0
                 THEN LEFT(parent_l1, LEN(parent_l1) - CHARINDEX('.', REVERSE(parent_l1)))
            END AS parent_l2
        FROM ParentLookup
    ),
    ParentL3 AS (
        SELECT *,
            CASE WHEN parent_l2 IS NOT NULL AND CHARINDEX('.', parent_l2) > 0
                 THEN LEFT(parent_l2, LEN(parent_l2) - CHARINDEX('.', REVERSE(parent_l2)))
            END AS parent_l3
        FROM ParentL2
    )
    UPDATE ah SET
        parent_id = COALESCE(p1.account_head_id, p2.account_head_id, p3.account_head_id)
    FROM DIM_ACCOUNT_HEAD ah
    JOIN ParentL3 pl ON ah.account_head_id = pl.account_head_id
    LEFT JOIN DIM_ACCOUNT_HEAD p1 ON p1.head_code = pl.parent_l1
    LEFT JOIN DIM_ACCOUNT_HEAD p2 ON p2.head_code = pl.parent_l2
    LEFT JOIN DIM_ACCOUNT_HEAD p3 ON p3.head_code = pl.parent_l3;

    -- ==========================================
    -- 5. Seed DIM_METRIC_GROUP
    -- ==========================================
    PRINT 'Seeding DIM_METRIC_GROUP...';
    IF NOT EXISTS (SELECT 1 FROM DIM_METRIC_GROUP)
    BEGIN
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
    END

    -- ==========================================
    -- 6. Seed MAP_METRIC_ACCOUNT
    -- ==========================================
    -- The metric formulas live in config/metrics.yaml. This seed only fills an EMPTY table (a
    -- fresh database) and never overwrites formulas applied from that file. After the ETL, run:
    --     python -m scripts.apply_metrics --apply --recompute
    PRINT 'Seeding MAP_METRIC_ACCOUNT (only if empty)...';
    IF NOT EXISTS (SELECT 1 FROM MAP_METRIC_ACCOUNT)
    BEGIN

    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Total Deposits' AND ah.is_leaf = 1 AND ah.financial_subcategory = 'Deposits';

    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Total Loans' AND ah.is_leaf = 1 AND ah.financial_subcategory = 'Loans';

    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Cash & Bank' AND ah.is_leaf = 1 AND ah.financial_subcategory IN ('Cash', 'Bank Balance');

    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Total Investments' AND ah.is_leaf = 1 AND ah.financial_subcategory = 'Investments';

    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Total Borrowings' AND ah.is_leaf = 1 AND ah.financial_subcategory = 'Borrowings';

    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Total Income' AND ah.is_leaf = 1 AND ah.financial_category = 'INCOME';

    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Total Expenses' AND ah.is_leaf = 1 AND ah.financial_category = 'EXPENSE';

    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Share Capital' AND ah.is_leaf = 1 AND ah.financial_subcategory = 'Share Capital';

    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Reserves & Funds' AND ah.is_leaf = 1 AND ah.financial_subcategory = 'Reserves & Funds';

    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Liquid Assets' AND ah.is_leaf = 1 AND ah.financial_subcategory IN ('Cash', 'Bank Balance', 'Investments');

    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Total Liabilities' AND ah.is_leaf = 1 AND ah.financial_category = 'LIABILITY';

    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Total Assets' AND ah.is_leaf = 1 AND ah.financial_category = 'ASSET';

    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Total Equity' AND ah.is_leaf = 1 AND ah.financial_category = 'EQUITY';

    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Net Interest Income' AND ah.is_leaf = 1 AND ah.financial_subcategory = 'Interest Income';

    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, -1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Net Interest Income' AND ah.is_leaf = 1 AND ah.financial_subcategory = 'Interest Expense';

    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, 1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Net Profit' AND ah.is_leaf = 1 AND ah.financial_category = 'INCOME';

    INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier)
    SELECT mg.metric_group_id, ah.account_head_id, -1
    FROM DIM_METRIC_GROUP mg CROSS JOIN DIM_ACCOUNT_HEAD ah
    WHERE mg.metric_name = 'Net Profit' AND ah.is_leaf = 1 AND ah.financial_category = 'EXPENSE';
    END

    -- ==========================================
    -- 7. Load FACT_DAILY_BALANCE
    -- ==========================================
    PRINT 'Loading FACT_DAILY_BALANCE...';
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
    JOIN DIM_BRANCH br ON c.BR_CODE = br.branch_code
    WHERE NOT EXISTS (
          SELECT 1 FROM FACT_DAILY_BALANCE f
          WHERE f.date_id = CONVERT(INT, FORMAT(c.ENG_DATE, 'yyyyMMdd'))
            AND f.account_head_id = ah.account_head_id
            AND f.branch_id = br.branch_id
      );

    COMMIT TRANSACTION;
    PRINT 'Migration completed successfully!';

END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0
        ROLLBACK TRANSACTION;
    
    DECLARE @ErrorMessage NVARCHAR(4000) = ERROR_MESSAGE();
    DECLARE @ErrorSeverity INT = ERROR_SEVERITY();
    DECLARE @ErrorState INT = ERROR_STATE();
    
    RAISERROR (@ErrorMessage, @ErrorSeverity, @ErrorState);
END CATCH;
