-- VIEW 2: "Show me the trend of X over last N days"
CREATE OR ALTER VIEW vw_BalanceTrend AS
SELECT
	d.date_ad, d.date_bs, d.fiscal_year_bs,
    ah.head_code, ah.head_name_clean, ah.financial_category,
    br.branch_name, br.branch_code,
    f.bal_current,
    rs.avg_30d, rs.avg_90d,
    rs.zscore_30d, rs.trend_direction_30d, rs.trend_slope_30d,
    rs.is_12m_high, rs.is_12m_low
FROM FACT_DAILY_BALANCE f
JOIN DIM_ACCOUNT_HEAD ah ON f.account_head_id = ah.account_head_id
JOIN DIM_BRANCH br ON f.branch_id = br.branch_id
JOIN DIM_DATE d ON f.date_id = d.date_id
LEFT JOIN AGG_ROLLING_STATS rs 
    ON f.date_id = rs.date_id 
    AND f.account_head_id = rs.account_head_id 
    AND f.branch_id = rs.branch_id;
