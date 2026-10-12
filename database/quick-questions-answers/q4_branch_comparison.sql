
SELECT branch_code, metric_value
FROM vw_MetricSnapshot
WHERE metric_name = 'Total Deposits'
  AND branch_code IN ('001', '002')
  AND date_ad = :date_ad
ORDER BY branch_code;
