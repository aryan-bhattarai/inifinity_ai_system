
SELECT 
    SUM(CASE WHEN metric_name = 'Total Loans' THEN metric_value ELSE 0 END) /
    NULLIF(SUM(CASE WHEN metric_name = 'Total Deposits' THEN metric_value ELSE 0 END), 0) * 100 as cd_ratio
FROM vw_MetricSnapshot
WHERE metric_name IN ('Total Loans', 'Total Deposits')
  AND branch_code IN :branch_codes
  AND date_ad = :date_ad;
