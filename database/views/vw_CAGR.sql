-- V5: "What is the CAGR of Total Deposits?"
CREATE OR ALTER VIEW vw_CAGR AS
SELECT
    d.date_ad,
    mg.metric_name,
    br.branch_name,
    br.branch_code,
    c.period_years,
    c.beginning_value,
    c.ending_value,
    c.cagr_pct
FROM AGG_CAGR c
JOIN DIM_DATE d ON c.as_of_date_id = d.date_id
JOIN DIM_METRIC_GROUP mg ON c.metric_group_id = mg.metric_group_id
JOIN DIM_BRANCH br ON c.branch_id = br.branch_id;
