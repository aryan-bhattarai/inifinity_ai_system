-- V5: "What is the CAGR of Total Deposits?"
-- date_ad is the as-of (ending) day; beginning_date_ad is the day beginning_value comes from.
CREATE OR ALTER VIEW vw_CAGR AS
SELECT
    d.date_ad,
    mg.metric_name,
    br.branch_name,
    br.branch_code,
    c.period_years,
    bd.date_ad AS beginning_date_ad,
    c.beginning_value,
    c.ending_value,
    c.cagr_pct
FROM AGG_CAGR c
JOIN DIM_DATE d ON c.as_of_date_id = d.date_id
LEFT JOIN DIM_DATE bd ON c.beginning_date_id = bd.date_id
JOIN DIM_METRIC_GROUP mg ON c.metric_group_id = mg.metric_group_id
JOIN DIM_BRANCH br ON c.branch_id = br.branch_id;
