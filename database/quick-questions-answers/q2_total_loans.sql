
SELECT SUM(metric_value) as total_loans
FROM vw_MetricSnapshot
WHERE metric_name = 'Total Loans'
  AND branch_code IN :branch_codes
  AND date_ad = :date_ad;
