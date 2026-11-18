CREATE OR ALTER PROCEDURE sp_RefreshCAGR @target_date DATE
AS 
BEGIN
    DECLARE @date_id INT = CONVERT(INT, FORMAT(@target_date, 'yyyyMMdd'));

    DELETE FROM AGG_CAGR WHERE as_of_date_id = @date_id;

    -- Define the periods we want to calculate (1, 3, and 5 years)
    DECLARE @Periods TABLE (period_years TINYINT);
    INSERT INTO @Periods VALUES (1), (3), (5);

    INSERT INTO AGG_CAGR (as_of_date_id, metric_group_id, branch_id, period_years, beginning_date_id, beginning_value, ending_value, cagr_pct)
    SELECT
        m.date_id,
        m.metric_group_id,
        m.branch_id,
        p.period_years,
        hist.date_id AS beginning_date_id,
        hist.metric_value AS beginning_value,
        m.metric_value AS ending_value,
        -- CAGR Formula: ((Ending / Beginning) ^ (1/Years)) - 1
        CASE 
            WHEN hist.metric_value > 0 AND m.metric_value > 0 
            THEN (POWER(CAST(m.metric_value / hist.metric_value AS FLOAT), 1.0 / p.period_years) - 1.0) * 100 
            ELSE NULL 
        END AS cagr_pct
    FROM AGG_DAILY_METRICS m
    CROSS JOIN @Periods p
    OUTER APPLY (
        -- Fetch the value from exactly 'X' years ago
        SELECT TOP 1 h.date_id, h.metric_value
        FROM AGG_DAILY_METRICS h
        WHERE h.metric_group_id = m.metric_group_id
          AND h.branch_id = m.branch_id
          -- Look for a date near 'period_years' ago (e.g., 30000 means 3 years ago in YYYYMMDD math)
          AND h.date_id BETWEEN m.date_id - (p.period_years * 10000) - 100 AND m.date_id - (p.period_years * 10000) + 100
        ORDER BY ABS(h.date_id - (m.date_id - (p.period_years * 10000))) ASC
    ) hist
    WHERE m.date_id = @date_id;
END;