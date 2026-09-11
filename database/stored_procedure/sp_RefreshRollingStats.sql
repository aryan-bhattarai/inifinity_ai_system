CREATE OR ALTER PROCEDURE sp_RefreshRollingStats @target_date DATE
AS 
BEGIN
    DECLARE @date_id INT = CONVERT(INT, FORMAT(@target_date, 'yyyyMMdd'));
    
    DELETE FROM AGG_ROLLING_STATS WHERE date_id = @date_id;

    -- Calculate stats using Window Functions over the last 365 days of Fact data
    WITH RawStats AS (
        SELECT 
            date_id, account_head_id, branch_id, bal_current,
            AVG(bal_current) OVER (PARTITION BY account_head_id, branch_id ORDER BY date_id ROWS BETWEEN 6 PRECEDING AND CURRENT ROW) as avg_7d,
            AVG(bal_current) OVER (PARTITION BY account_head_id, branch_id ORDER BY date_id ROWS BETWEEN 29 PRECEDING AND CURRENT ROW) as avg_30d,
            AVG(bal_current) OVER (PARTITION BY account_head_id, branch_id ORDER BY date_id ROWS BETWEEN 89 PRECEDING AND CURRENT ROW) as avg_90d,
            AVG(bal_current) OVER (PARTITION BY account_head_id, branch_id ORDER BY date_id ROWS BETWEEN 364 PRECEDING AND CURRENT ROW) as avg_365d,
            STDEV(bal_current) OVER (PARTITION BY account_head_id, branch_id ORDER BY date_id ROWS BETWEEN 29 PRECEDING AND CURRENT ROW) as stddev_30d,
            STDEV(bal_current) OVER (PARTITION BY account_head_id, branch_id ORDER BY date_id ROWS BETWEEN 89 PRECEDING AND CURRENT ROW) as stddev_90d,
            MIN(bal_current) OVER (PARTITION BY account_head_id, branch_id ORDER BY date_id ROWS BETWEEN 364 PRECEDING AND CURRENT ROW) as min_365d,
            MAX(bal_current) OVER (PARTITION BY account_head_id, branch_id ORDER BY date_id ROWS BETWEEN 364 PRECEDING AND CURRENT ROW) as max_365d
        FROM FACT_DAILY_BALANCE
        WHERE date_id BETWEEN (@date_id - 10000) AND @date_id -- Only look at the last year to save memory
    )
    INSERT INTO AGG_ROLLING_STATS (
        date_id, account_head_id, branch_id, 
        avg_7d, avg_30d, avg_90d, avg_365d, 
        stddev_30d, stddev_90d, 
        zscore_30d, zscore_90d, 
        min_365d, max_365d, 
        is_12m_high, is_12m_low, coeff_of_variation_30d
    )
    SELECT 
        date_id, account_head_id, branch_id,
        avg_7d, avg_30d, avg_90d, avg_365d,
        stddev_30d, stddev_90d,
        -- Z-Score: (Current - Mean) / StdDev
        CASE WHEN stddev_30d > 0 THEN (bal_current - avg_30d) / stddev_30d ELSE 0 END AS zscore_30d,
        CASE WHEN stddev_90d > 0 THEN (bal_current - avg_90d) / stddev_90d ELSE 0 END AS zscore_90d,
        min_365d, max_365d,
        -- High/Low flags
        CASE WHEN bal_current = max_365d THEN 1 ELSE 0 END AS is_12m_high,
        CASE WHEN bal_current = min_365d THEN 1 ELSE 0 END AS is_12m_low,
        -- Volatility (CV)
        CASE WHEN avg_30d <> 0 THEN stddev_30d / ABS(avg_30d) ELSE 0 END AS coeff_of_variation_30d
    FROM RawStats
    WHERE date_id = @date_id; -- Only insert today's row
END;