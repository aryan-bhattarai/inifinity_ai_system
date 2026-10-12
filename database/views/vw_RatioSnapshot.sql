-- V3: "What are today's ratios?"
CREATE OR ALTER VIEW vw_RatioSnapshot AS
SELECT 
    d.date_ad, d.date_bs, d.fiscal_year_bs,
    br.branch_name, br.branch_code,
    r.loan_to_deposit,
    r.liquid_assets_to_deposit,
    r.borrowing_to_deposit,
    r.loan_to_assets,
    r.investment_to_assets,
    r.borrowing_to_assets,
    r.expense_to_income,
    r.staff_expense_ratio,
    r.interest_income_ratio,
    r.cash_to_deposit,
    r.net_interest_income,
    r.loan_to_deposit_chg_30d,
    r.expense_to_income_chg_30d
FROM AGG_RATIO_DAILY r
JOIN DIM_DATE d ON r.date_id = d.date_id
JOIN DIM_BRANCH br ON r.branch_id = br.branch_id;
