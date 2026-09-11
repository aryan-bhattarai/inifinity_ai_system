-- V4: "Find anomalies / exceptions"
CREATE OR ALTER VIEW vw_Anomalies AS
SELECT 
    d.date_ad,
    ah.head_code, ah.head_name_clean, ah.financial_category,
    br.branch_name, br.branch_code,
    f.bal_current,
    rs.avg_30d,
    rs.zscore_30d,
    rs.is_12m_high,
    rs.is_12m_low,
    rs.coeff_of_variation_30d,
    CASE 
        WHEN ABS(rs.zscore_30d) > 2 THEN 'STATISTICAL_OUTLIER'
        WHEN rs.is_12m_high = 1 THEN '12M_HIGH'
        WHEN rs.is_12m_low = 1 THEN '12M_LOW'
    END AS anomaly_type
FROM FACT_DAILY_BALANCE f
JOIN DIM_ACCOUNT_HEAD ah ON f.account_head_id = ah.account_head_id
JOIN DIM_BRANCH br ON f.branch_id = br.branch_id
JOIN DIM_DATE d ON f.date_id = d.date_id
JOIN AGG_ROLLING_STATS rs 
    ON f.date_id = rs.date_id 
    AND f.account_head_id = rs.account_head_id 
    AND f.branch_id = rs.branch_id
WHERE ABS(rs.zscore_30d) > 2 
   OR rs.is_12m_high = 1 
   OR rs.is_12m_low = 1;
