-- Golden Dataset Verification - Full 50 Questions
-- Run this in SSMS to extract your exact numbers for building the ground truth.
-- Anchor Date for "today": 2025-07-15
-- Anchor Date BS for "today": 2082-03-31

-- ==========================================
-- CATEGORY 1: Basic KPIs (Single Branch 001)
-- ==========================================

-- Q001: Total Deposits today
SELECT 'Q001' as Q_ID, 'Total Deposits' as metric, metric_value FROM vw_MetricSnapshot WHERE metric_name = 'Total Deposits' AND branch_code = '001' AND date_ad = '2025-07-15';

-- Q002: Total Loans today
SELECT 'Q002' as Q_ID, 'Total Loans' as metric, metric_value FROM vw_MetricSnapshot WHERE metric_name = 'Total Loans' AND branch_code = '001' AND date_ad = '2025-07-15';

-- Q003: Total Income today (FYTD)
SELECT 'Q003' as Q_ID, 'Total Income' as metric, metric_value FROM vw_MetricSnapshot WHERE metric_name = 'Total Income' AND branch_code = '001' AND date_ad = '2025-07-15';

-- Q004: Total Expenses today (FYTD)
SELECT 'Q004' as Q_ID, 'Total Expenses' as metric, metric_value FROM vw_MetricSnapshot WHERE metric_name = 'Total Expenses' AND branch_code = '001' AND date_ad = '2025-07-15';

-- Q005: Cash & Bank today
SELECT 'Q005' as Q_ID, 'Cash & Bank' as metric, metric_value FROM vw_MetricSnapshot WHERE metric_name = 'Cash & Bank' AND branch_code = '001' AND date_ad = '2025-07-15';

-- Q006: Total Investments today
SELECT 'Q006' as Q_ID, 'Total Investments' as metric, metric_value FROM vw_MetricSnapshot WHERE metric_name = 'Total Investments' AND branch_code = '001' AND date_ad = '2025-07-15';

-- Q007: Share Capital today
SELECT 'Q007' as Q_ID, 'Share Capital' as metric, metric_value FROM vw_MetricSnapshot WHERE metric_name = 'Share Capital' AND branch_code = '001' AND date_ad = '2025-07-15';

-- Q008: Net Profit today
SELECT 'Q008' as Q_ID, 'Net Profit' as metric, metric_value FROM vw_MetricSnapshot WHERE metric_name = 'Net Profit' AND branch_code = '001' AND date_ad = '2025-07-15';

-- Q009: Total Assets today
SELECT 'Q009' as Q_ID, 'Total Assets' as metric, metric_value FROM vw_MetricSnapshot WHERE metric_name = 'Total Assets' AND branch_code = '001' AND date_ad = '2025-07-15';

-- Q010: Total Liabilities today
SELECT 'Q010' as Q_ID, 'Total Liabilities' as metric, metric_value FROM vw_MetricSnapshot WHERE metric_name = 'Total Liabilities' AND branch_code = '001' AND date_ad = '2025-07-15';

-- ==========================================
-- CATEGORY 2: Branch Comparisons
-- ==========================================

-- Q011: Compare Total Deposits for branches 001 and 002
SELECT 'Q011' as Q_ID, 'Total Deposits (' + branch_code + ')' as metric, metric_value FROM vw_MetricSnapshot WHERE metric_name = 'Total Deposits' AND branch_code IN ('001', '002') AND date_ad = '2025-07-15';

-- Q012: Compare Total Loans for branches 001 and 002
SELECT 'Q012' as Q_ID, 'Total Loans (' + branch_code + ')' as metric, metric_value FROM vw_MetricSnapshot WHERE metric_name = 'Total Loans' AND branch_code IN ('001', '002') AND date_ad = '2025-07-15';

-- Q013: Compare Net Profit for branches 001 and 002

-- Q014: Compare Cash & Bank for branches 001 and 002
SELECT 'Q014' as Q_ID, 'Cash & Bank (' + branch_code + ')' as metric, metric_value FROM vw_MetricSnapshot WHERE metric_name = 'Cash & Bank' AND branch_code IN ('001', '002') AND date_ad = '2025-07-15';

-- Q015: Compare Total Expenses for branches 001 and 002
SELECT 'Q015' as Q_ID, 'Total Expenses (' + branch_code + ')' as metric, metric_value FROM vw_MetricSnapshot WHERE metric_name = 'Total Expenses' AND branch_code IN ('001', '002') AND date_ad = '2025-07-15';

-- ==========================================
-- CATEGORY 3: Ratios (Single Branch 001)
-- ==========================================

-- Q016: CD Ratio today
SELECT 'Q016' as Q_ID, 'CD Ratio' as metric, loan_to_deposit as metric_value FROM vw_RatioSnapshot WHERE branch_code = '001' AND date_ad = '2025-07-15';

-- Q017: Liquid Assets to Deposit Ratio today
SELECT 'Q017' as Q_ID, 'Liquid Assets to Deposit' as metric, liquid_assets_to_deposit as metric_value FROM vw_RatioSnapshot WHERE branch_code = '001' AND date_ad = '2025-07-15';

-- Q018: Expense to Income Ratio today
SELECT 'Q018' as Q_ID, 'Expense to Income' as metric, expense_to_income as metric_value FROM vw_RatioSnapshot WHERE branch_code = '001' AND date_ad = '2025-07-15';

-- Q019: Staff Expense Ratio today
SELECT 'Q019' as Q_ID, 'Staff Expense Ratio' as metric, staff_expense_ratio as metric_value FROM vw_RatioSnapshot WHERE branch_code = '001' AND date_ad = '2025-07-15';

-- Q020: Net Interest Income today
SELECT 'Q020' as Q_ID, 'Net Interest Income Ratio' as metric, net_interest_income as metric_value FROM vw_RatioSnapshot WHERE branch_code = '001' AND date_ad = '2025-07-15';

-- ==========================================
-- CATEGORY 4: Changes & Variances (Branch 001)
-- ==========================================

-- Q021: Total Deposits YoY absolute change
SELECT 'Q021' as Q_ID, 'Total Deposits YoY Change' as metric, chg_yoy_abs as metric_value FROM vw_MetricSnapshot WHERE metric_name = 'Total Deposits' AND branch_code = '001' AND date_ad = '2025-07-15';

-- Q022: Total Loans MoM absolute change
SELECT 'Q022' as Q_ID, 'Total Loans MoM Change' as metric, chg_month_abs as metric_value FROM vw_MetricSnapshot WHERE metric_name = 'Total Loans' AND branch_code = '001' AND date_ad = '2025-07-15';

-- Q023: Total Income MoM absolute change
SELECT 'Q023' as Q_ID, 'Total Income MoM Change' as metric, chg_month_abs as metric_value FROM vw_MetricSnapshot WHERE metric_name = 'Total Income' AND branch_code = '001' AND date_ad = '2025-07-15';

-- Q024: Net Profit YoY percentage change
SELECT 'Q024' as Q_ID, 'Net Profit YoY %' as metric, chg_yoy_pct as metric_value FROM vw_MetricSnapshot WHERE metric_name = 'Net Profit' AND branch_code = '001' AND date_ad = '2025-07-15';

-- Q025: Cash & Bank daily absolute change
SELECT 'Q025' as Q_ID, 'Cash & Bank Daily Change' as metric, chg_day_abs as metric_value FROM vw_MetricSnapshot WHERE metric_name = 'Cash & Bank' AND branch_code = '001' AND date_ad = '2025-07-15';

-- ==========================================
-- CATEGORY 5: Account Head Drill-Downs (Branch 001)
-- ==========================================

-- Q026: Balance of 30.1 REGULAR SAVING
SELECT 'Q026' as Q_ID, 'Regular Saving Balance' as metric, bal_current as metric_value FROM vw_BalanceTrend WHERE head_name_clean = '30.1 REGULAR SAVING' AND branch_code = '001' AND date_ad = '2025-07-15';

-- Q027: Balance of 100.2 FIXED SAVING
SELECT 'Q027' as Q_ID, 'Fixed Saving Balance' as metric, bal_current as metric_value FROM vw_BalanceTrend WHERE head_name_clean = '100.2 FIXED SAVING' AND branch_code = '001' AND date_ad = '2025-07-15';

-- Q028: Balance of 30.4 CHILD SAVING
SELECT 'Q028' as Q_ID, 'Child Saving Balance' as metric, bal_current as metric_value FROM vw_BalanceTrend WHERE head_name_clean = '30.4 CHILD SAVING' AND branch_code = '001' AND date_ad = '2025-07-15';

-- Q029: Balance of 400.1 INTEREST EXPENSES ON DEPOSIT
SELECT 'Q029' as Q_ID, 'Interest Exp on Deposit' as metric, bal_current as metric_value FROM vw_BalanceTrend WHERE head_name_clean = '400.1 INTEREST EXPENSES ON DEPOSIT' AND branch_code = '001' AND date_ad = '2025-07-15';

-- Q030: Balance of 200.1 INTEREST INCOME ON LOAN
SELECT 'Q030' as Q_ID, 'Interest Inc on Loan' as metric, bal_current as metric_value FROM vw_BalanceTrend WHERE head_name_clean = '200.1 INTEREST INCOME ON LOAN' AND branch_code = '001' AND date_ad = '2025-07-15';

-- ==========================================
-- CATEGORY 6: Rolling Stats & Trends (Branch 001)
-- ==========================================

-- Q031: 30-day average for 30.1 REGULAR SAVING
SELECT 'Q031' as Q_ID, 'Regular Saving 30d Avg' as metric, avg_30d as metric_value FROM vw_BalanceTrend WHERE head_name_clean = '30.1 REGULAR SAVING' AND branch_code = '001' AND date_ad = '2025-07-15';

-- Q032: 90-day average for 100.2 FIXED SAVING
SELECT 'Q032' as Q_ID, 'Fixed Saving 90d Avg' as metric, avg_90d as metric_value FROM vw_BalanceTrend WHERE head_name_clean = '100.2 FIXED SAVING' AND branch_code = '001' AND date_ad = '2025-07-15';

-- Q033: Trend direction (30d) for 30.1 REGULAR SAVING
SELECT 'Q033' as Q_ID, 'Regular Saving Trend Dir' as metric, trend_direction_30d as metric_value FROM vw_BalanceTrend WHERE head_name_clean = '30.1 REGULAR SAVING' AND branch_code = '001' AND date_ad = '2025-07-15';

-- Q034: Is 30.1 REGULAR SAVING at a 12-month high?
SELECT 'Q034' as Q_ID, 'Regular Saving 12m High' as metric, is_12m_high as metric_value FROM vw_BalanceTrend WHERE head_name_clean = '30.1 REGULAR SAVING' AND branch_code = '001' AND date_ad = '2025-07-15';

-- Q035: Is 30.1 REGULAR SAVING at a 12-month low?
SELECT 'Q035' as Q_ID, 'Regular Saving 12m Low' as metric, is_12m_low as metric_value FROM vw_BalanceTrend WHERE head_name_clean = '30.1 REGULAR SAVING' AND branch_code = '001' AND date_ad = '2025-07-15';

-- ==========================================
-- CATEGORY 7: Anomalies (Branch 001)
-- ==========================================

-- Q036: Are there any anomalies in Total Deposits? (Check z-score)
SELECT 'Q036' as Q_ID, 'Total Deposits Z-Score' as metric, zscore_30d as metric_value FROM vw_Anomalies WHERE metric_name = 'Total Deposits' AND branch_code = '001' AND date_ad = '2025-07-15';

-- Q037: Are there any anomalies in Total Loans?
SELECT 'Q037' as Q_ID, 'Total Loans Z-Score' as metric, zscore_30d as metric_value FROM vw_Anomalies WHERE metric_name = 'Total Loans' AND branch_code = '001' AND date_ad = '2025-07-15';

-- Q038: Anomalies in Cash & Bank
SELECT 'Q038' as Q_ID, 'Cash & Bank Z-Score' as metric, zscore_30d as metric_value FROM vw_Anomalies WHERE metric_name = 'Cash & Bank' AND branch_code = '001' AND date_ad = '2025-07-15';

-- Q039: Anomalies in Total Income
SELECT 'Q039' as Q_ID, 'Total Income Z-Score' as metric, zscore_30d as metric_value FROM vw_Anomalies WHERE metric_name = 'Total Income' AND branch_code = '001' AND date_ad = '2025-07-15';

-- Q040: Anomalies in Total Expenses
SELECT 'Q040' as Q_ID, 'Total Expenses Z-Score' as metric, zscore_30d as metric_value FROM vw_Anomalies WHERE metric_name = 'Total Expenses' AND branch_code = '001' AND date_ad = '2025-07-15';

-- ==========================================
-- CATEGORY 8: Nepali Dates (Branch 001)
-- ==========================================

-- Q041: Total Deposits on 2082-03-31 BS
SELECT 'Q041' as Q_ID, 'Total Deposits (BS)' as metric, metric_value FROM vw_MetricSnapshot WHERE metric_name = 'Total Deposits' AND branch_code = '001' AND date_bs = '2082-03-31';

-- Q042: Total Loans on 2082-03-30 BS
SELECT 'Q042' as Q_ID, 'Total Loans (BS)' as metric, metric_value FROM vw_MetricSnapshot WHERE metric_name = 'Total Loans' AND branch_code = '001' AND date_bs = '2082-03-30';

-- Q043: Total Income on 2082-03-29 BS
SELECT 'Q043' as Q_ID, 'Total Income (BS)' as metric, metric_value FROM vw_MetricSnapshot WHERE metric_name = 'Total Income' AND branch_code = '001' AND date_bs = '2082-03-29';

-- Q044: Total Expenses on 2082-03-28 BS
SELECT 'Q044' as Q_ID, 'Total Expenses (BS)' as metric, metric_value FROM vw_MetricSnapshot WHERE metric_name = 'Total Expenses' AND branch_code = '001' AND date_bs = '2082-03-28';

-- Q045: CD Ratio on 2082-03-31 BS
SELECT 'Q045' as Q_ID, 'CD Ratio (BS)' as metric, loan_to_deposit as metric_value FROM vw_RatioSnapshot WHERE branch_code = '001' AND date_bs = '2082-03-31';

-- ==========================================
-- CATEGORY 9: Security / Negative Cases
-- ==========================================

-- Q046: Branch 001 user asking for Branch 003 Total Deposits
SELECT 'Q046' as Q_ID, 'Branch 003 Deposits' as metric, metric_value FROM vw_MetricSnapshot WHERE metric_name = 'Total Deposits' AND branch_code = '003' AND date_ad = '2025-07-15';

-- Q047: Branch 002 user asking for Branch 001 Total Loans
SELECT 'Q047' as Q_ID, 'Branch 001 Loans' as metric, metric_value FROM vw_MetricSnapshot WHERE metric_name = 'Total Loans' AND branch_code = '001' AND date_ad = '2025-07-15';

-- Q048: Asking for non-existent metric "Fake Metric"
SELECT 'Q048' as Q_ID, 'Fake Metric' as metric, metric_value FROM vw_MetricSnapshot WHERE metric_name = 'Fake Metric' AND branch_code = '001' AND date_ad = '2025-07-15';

-- Q049: Asking for data in the future (2030-01-01)
SELECT 'Q049' as Q_ID, 'Future Deposits' as metric, metric_value FROM vw_MetricSnapshot WHERE metric_name = 'Total Deposits' AND branch_code = '001' AND date_ad = '2030-01-01';

-- Q050: Comparison between user's branch (001) and unauthorized branch (003)
SELECT 'Q050' as Q_ID, 'Total Deposits (' + branch_code + ')' as metric, metric_value FROM vw_MetricSnapshot WHERE metric_name = 'Total Deposits' AND branch_code IN ('001', '003') AND date_ad = '2025-07-15';
