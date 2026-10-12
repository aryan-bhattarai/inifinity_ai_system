-- VIEW 1: "What is X today?" / "what was X on date Y?"
CREATE OR ALTER VIEW vw_MetricSnapshot AS
SELECT
	d.date_ad, d.date_bs, d.fiscal_year_bs, d.month_name_bs,
	mg.metric_name,
	br.branch_name,
	br.branch_code,
	m.metric_value,
	m.chg_day_abs, m.chg_day_pct,
	m.chg_month_abs, m.chg_month_pct,
	m.chg_yoy_abs, m.chg_yoy_pct,
	m.chg_fytd_abs, m.chg_fytd_pct
FROM AGG_DAILY_METRICS m
JOIN DIM_DATE d ON m.date_id = d.date_id
JOIN DIM_METRIC_GROUP mg ON M.metric_group_id = mg.metric_group_id
JOIN DIM_BRANCH br ON m.branch_id = br.branch_id;



