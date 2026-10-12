-- Refresh Stored Procedure (runs daily after the COPOMIS dump):
CREATE OR ALTER PROCEDURE sp_RefreshDailyMetrics @target_date DATE
AS 
BEGIN
	DECLARE @date_id INT = CONVERT(INT, FORMAT(@target_date, 'yyyyMMdd'));
    DELETE FROM AGG_DAILY_METRICS WHERE date_id = @date_id;

	-- Calculate composite metrics
	INSERT INTO AGG_DAILY_METRICS (date_id, branch_id, metric_group_id, metric_value)
	SELECT
		@date_id,
		f.branch_id,
		mg.metric_group_id,
		SUM(f.bal_current * ma.sign_multiplier)
	FROM FACT_DAILY_BALANCE f
	JOIN MAP_METRIC_ACCOUNT ma on f.account_head_id = ma.account_head_id
	JOIN DIM_METRIC_GROUP mg on ma.metric_group_id = mg.metric_group_id
	WHERE f.date_id = @date_id
	GROUP BY f.branch_id, mg.metric_group_id;

	-- Backfill comparisons
	UPDATE m SET
		val_prev_day	= p1.metric_value,
		chg_day_abs		= m.metric_value - p1.metric_value,
		chg_day_pct		= CASE WHEN p1.metric_value <> 0
							THEN (m.metric_value - p1.metric_value) / p1.metric_value * 100
							END,
		val_prev_month_end	= pm.metric_value,
		chg_month_abs		= m.metric_value - pm.metric_value,
		chg_month_pct		= CASE WHEN pm.metric_value <> 0
								THEN (m.metric_value - pm.metric_value) / pm.metric_value * 100
								END,
		val_prev_year		= py.metric_value, 
		chg_yoy_abs			= m.metric_value - py.metric_value,
		chg_yoy_pct			= CASE WHEN py.metric_value <> 0
								THEN (m.metric_value - py.metric_value) / py.metric_value * 100
								END
	FROM AGG_DAILY_METRICS m
	
	-- Prior day
	OUTER APPLY (
		SELECT TOP 1 metric_value FROM AGG_DAILY_METRICS
		WHERE metric_group_id = m.metric_group_id
		AND branch_id = m.branch_id AND date_id < m.date_id
		ORDER BY date_id DESC
	) P1

	-- Prior month end
	OUTER APPLY (
		SELECT TOP 1 am2.metric_value
		FROM AGG_DAILY_METRICS am2
		JOIN DIM_DATE d2 ON am2.date_id = d2.date_id
		WHERE am2.metric_group_id = m.metric_group_id
		AND am2.branch_id = m.branch_id
		AND d2.is_month_end_bs = 1
		AND am2.date_id < m.date_id
		ORDER BY am2.date_id DESC
	) pm

	-- Same date prior year
	OUTER APPLY (
		SELECT TOP 1 metric_value FROM AGG_DAILY_METRICS
		WHERE metric_group_id = m.metric_group_id
		AND branch_id = m.branch_id
		AND date_id BETWEEN @date_id - 10100 AND @date_id - 9900 -- ~1 year ago
		ORDER BY ABS(date_id - (@date_id - 10000))
	) py
	WHERE m.date_id = @date_id
END;