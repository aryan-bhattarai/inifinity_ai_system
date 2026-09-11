CREATE OR ALTER PROCEDURE sp_RefreshDailyRatios @target_date DATE
AS 
BEGIN
    DECLARE @date_id INT = CONVERT(INT, FORMAT(@target_date, 'yyyyMMdd'));

    -- Delete any existing records for this date to allow re-runs
    DELETE FROM AGG_RATIO_DAILY WHERE date_id = @date_id;

    -- Calculate the ratios using PIVOT-like CTE
    WITH DailyMetrics AS (
        SELECT 
            m.branch_id,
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
        WHERE m.date_id = @date_id
        GROUP BY m.branch_id
    )
    INSERT INTO AGG_RATIO_DAILY (
        date_id, branch_id, 
        loan_to_deposit, liquid_assets_to_deposit, borrowing_to_deposit, 
        loan_to_assets, investment_to_assets, borrowing_to_assets, 
        expense_to_income, cash_to_deposit, net_interest_income
    )
    SELECT 
        @date_id,
        branch_id,
        -- Protect against Divide-By-Zero errors
        CASE WHEN TotalDeposits > 0 THEN (TotalLoans / TotalDeposits) * 100 ELSE NULL END,
        CASE WHEN TotalDeposits > 0 THEN (LiquidAssets / TotalDeposits) * 100 ELSE NULL END,
        CASE WHEN TotalDeposits > 0 THEN (TotalBorrowings / TotalDeposits) * 100 ELSE NULL END,
        CASE WHEN TotalAssets > 0 THEN (TotalLoans / TotalAssets) * 100 ELSE NULL END,
        CASE WHEN TotalAssets > 0 THEN (TotalInvestments / TotalAssets) * 100 ELSE NULL END,
        CASE WHEN TotalAssets > 0 THEN (TotalBorrowings / TotalAssets) * 100 ELSE NULL END,
        CASE WHEN TotalIncome > 0 THEN (TotalExpenses / TotalIncome) * 100 ELSE NULL END,
        CASE WHEN TotalDeposits > 0 THEN (CashAndBank / TotalDeposits) * 100 ELSE NULL END,
        NetInterestIncome
    FROM DailyMetrics;
END;