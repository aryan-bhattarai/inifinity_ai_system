
SELECT SUM(metric_value) as total_deposits
FROM vw_MetricSnapshot
WHERE metric_name = 'Total Deposits'
  AND branch_code IN :branch_codes
  AND date_ad = :date_ad;
