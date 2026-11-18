-- Refresh Stored Procedure (runs daily after the COPOMIS dump):
CREATE OR ALTER PROCEDURE sp_RefreshDailyMetrics @target_date DATE
AS 
BEGIN
	DECLARE @date_id INT = CONVERT(INT, FORMAT(@target_date, 'yyyyMMdd'));
	-- Year-on-year matching (see "Same point of the previous fiscal year" below).
	-- INT, not TINYINT: day_bs - @max_days_back goes below zero early in a month.
	DECLARE @shortest_bs_month INT = 29; -- BS months have 29 to 32 days
	DECLARE @max_days_back INT = 3;      -- largest data gap bridged for last year's day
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

	-- Backfill comparisons. Each % is of the size of the earlier value (ABS), so its sign is
	-- the direction: a loss growing from -1M to -40M is -3900%, not +3900%.
	-- A running total (k.is_flow = 1) restarts at zero on Shrawan 1, so its previous day and
	-- previous month end are looked for inside the same fiscal year only, and without one the
	-- start is zero: the day and month changes are then what was earned that day / that month
	-- (in Shrawan, the whole value), never "this year's total minus last year's".
	UPDATE m SET
		val_prev_day	= p1.metric_value,
		chg_day_abs		= m.metric_value - COALESCE(p1.metric_value, CASE WHEN k.is_flow = 1 THEN 0 END),
		chg_day_pct		= CASE WHEN p1.metric_value <> 0
							THEN (m.metric_value - p1.metric_value) / ABS(p1.metric_value) * 100
							END,
		val_prev_month_end	= pm.metric_value,
		chg_month_abs		= m.metric_value - COALESCE(pm.metric_value, CASE WHEN k.is_flow = 1 THEN 0 END),
		chg_month_pct		= CASE WHEN pm.metric_value <> 0
								THEN (m.metric_value - pm.metric_value) / ABS(pm.metric_value) * 100
								END,
		val_prev_year		= py.metric_value, 
		chg_yoy_abs			= m.metric_value - py.metric_value,
		chg_yoy_pct			= CASE WHEN py.metric_value <> 0
								THEN (m.metric_value - py.metric_value) / ABS(py.metric_value) * 100
								END,
		val_fy_opening		= fo.metric_value,
		chg_fytd_abs		= m.metric_value - fo.metric_value,
		chg_fytd_pct		= CASE WHEN fo.metric_value <> 0
								THEN (m.metric_value - fo.metric_value) / ABS(fo.metric_value) * 100
								END
	FROM AGG_DAILY_METRICS m
	JOIN DIM_DATE cur_day ON cur_day.date_id = m.date_id

	-- Kind of metric: a running total when every account head it uses is cumulative within the
	-- fiscal year (income, expenses and what is built from them), else a balance.
	CROSS APPLY (
		SELECT CASE WHEN EXISTS (
			SELECT 1 FROM MAP_METRIC_ACCOUNT ma
			JOIN DIM_ACCOUNT_HEAD ah ON ah.account_head_id = ma.account_head_id
			WHERE ma.metric_group_id = m.metric_group_id AND ah.is_cumulative_fy = 0
		) THEN 0 ELSE 1 END AS is_flow
	) k

	-- Prior day (a running total: within the same fiscal year)
	OUTER APPLY (
		SELECT TOP 1 am1.metric_value
		FROM AGG_DAILY_METRICS am1
		JOIN DIM_DATE d1 ON am1.date_id = d1.date_id
		WHERE am1.metric_group_id = m.metric_group_id
		AND am1.branch_id = m.branch_id AND am1.date_id < m.date_id
		AND (k.is_flow = 0 OR d1.fiscal_year_bs = cur_day.fiscal_year_bs)
		ORDER BY am1.date_id DESC
	) p1

	-- Prior BS month end (a running total: within the same fiscal year)
	OUTER APPLY (
		SELECT TOP 1 am2.metric_value
		FROM AGG_DAILY_METRICS am2
		JOIN DIM_DATE d2 ON am2.date_id = d2.date_id
		WHERE am2.metric_group_id = m.metric_group_id
		AND am2.branch_id = m.branch_id
		AND d2.is_month_end_bs = 1
		AND am2.date_id < m.date_id
		AND (k.is_flow = 0 OR d2.fiscal_year_bs = cur_day.fiscal_year_bs)
		ORDER BY am2.date_id DESC
	) pm

	-- Same point of the previous fiscal year, matched on the Nepali (BS) calendar: the same BS
	-- month and day one BS year earlier (Poush 15, 2082 -> Poush 15, 2081). Matching AD dates
	-- instead can land on the wrong side of Shrawan 1, where income and expenses restart at zero.
	-- The rule suits both kinds of metric: a balance on the same day, or the fiscal year to date
	-- up to the same day (on the last day of Ashadh: the whole fiscal year against the whole
	-- previous one).
	--   * A month end (day 29 or later, the shortest BS month) is matched to the previous year's
	--     last day of that month, whether it had more or fewer days.
	--   * Otherwise the latest earlier day of the same BS month is used, at most
	--     @max_days_back days back (a gap in the data); further back there is no comparison.
	OUTER APPLY (
		SELECT TOP 1 am.metric_value
		FROM DIM_DATE cur
		JOIN DIM_DATE prev
			ON prev.year_bs = cur.year_bs - 1
			AND prev.month_bs = cur.month_bs
			AND prev.day_bs >= cur.day_bs - @max_days_back
			AND (prev.day_bs <= cur.day_bs
				OR (cur.is_month_end_bs = 1 AND cur.day_bs >= @shortest_bs_month))
		JOIN AGG_DAILY_METRICS am
			ON am.date_id = prev.date_id
			AND am.metric_group_id = m.metric_group_id
			AND am.branch_id = m.branch_id
		WHERE cur.date_id = m.date_id
		ORDER BY prev.day_bs DESC
	) py

	-- Fiscal year opening: the first stored day of the current fiscal year (Shrawan 1 when it
	-- has data). Balances only: a running total already is the fiscal year to date, and its
	-- first day is one day's income, so a change against it means nothing.
	OUTER APPLY (
		SELECT TOP 1 am.metric_value
		FROM DIM_DATE fy_day
		JOIN AGG_DAILY_METRICS am
			ON am.date_id = fy_day.date_id
			AND am.metric_group_id = m.metric_group_id
			AND am.branch_id = m.branch_id
		WHERE fy_day.fiscal_year_bs = cur_day.fiscal_year_bs
			AND k.is_flow = 0
		ORDER BY fy_day.date_id
	) fo
	WHERE m.date_id = @date_id
END;