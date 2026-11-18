USE [INFINITY_120_001];

CREATE TABLE DIM_ACCOUNT_HEAD (
	account_head_id		INT IDENTITY(1,1) PRIMARY KEY,
	head_code			VARCHAR(20) NOT NULL, -- '10', '10.1', '110.7'
	head_name			NVARCHAR(200) NOT NULL, -- 'PAID UP SHARE CAPITAL'
	head_name_clean		NVARCHAR(200) NOT NULL, --Trimmed, normalized
	cs_sort_key			VARCHAR(20) NOT NULL, -- '01', '03.01'

	-- Hierarchy
	parent_id			INT NULL REFERENCES DIM_ACCOUNT_HEAD(account_head_id),
	-- hierarchy_level		TINYINT NOT NULL, -- 0=root, 1=group, 2=leaf
	is_leaf				BIT NOT NULL DEFAULT 1, -- ITEM='YES' -> leaf
	is_group_total		BIT NOT NULL DEFAULT 0, -- SHOW_TOTAL='YES' -> group
	hierarchy_path		VARCHAR(200) NOT NULL, -- '/10/10.1' materialized path

	-- Financial classification
	financial_category		VARCHAR(30) NOT NULL, -- 'ASSET', 'LIABILITY', 'EQUITY', 'INCOME', 'EXPENSE'
	financial_subcategory	VARCHAR(50) NULL, -- 'Cash', 'Loan', 'Deposit', 'Investment', etc

	-- Semantic for the AI
	description				NVARCHAR(500) NULL, -- From the Excel definition
	-- normal_balance_side		CHAR(2) NOT NULL, -- 'DR', 'CR'
	is_cumulative_fy		BIT NOT NULL DEFAULT 0, -- 1 = income/expense (cumulative within FY)
	
	-- Metadata
	is_active			BIT NOT NULL DEFAULT 1,
	created_at			DATETIME2 DEFAULT GETDATE()
);


-- DIM_BRANCH : Branch Dimension
CREATE TABLE DIM_BRANCH (
	branch_id		INT IDENTITY(1,1) PRIMARY KEY,
	branch_code		VARCHAR(20) NOT NULL UNIQUE, -- '001', '002', etc
	branch_name		VARCHAR(100) NOT NULL, -- 'HEAD OFFICE'
	is_active		BIT NOT NULL DEFAULT 1
);


-- DIM_DATE : Date Dimension (with Nepal BS Calendar)
CREATE TABLE DIM_DATE (
	date_id			INT PRIMARY KEY, -- YYYYMMDD format : 20260716
	date_ad			DATE NOT NULL UNIQUE, -- Gregorian datw

	-- Gregorian fields
	year_ad			SMALLINT NOT NULL,
	month_ad		TINYINT NOT NULL,
	day_ad			TINYINT NOT NULL,
	day_of_week		TINYINT NOT NULL, -- 1=Sun, 7=Sat
	day_name		VARCHAR(10) NOT NULL,
	is_weekend		BIT NOT NULL,

	-- Nepal BS fields
	date_bs			VARCHAR(10) NULL, -- '2083-04-01'
	year_bs			SMALLINT NULL,
	month_bs		TINYINT NULL,
	day_bs			TINYINT NULL,
	month_name_bs	NVARCHAR(20) NULL, -- 'Shrawan', 'Bhadra', etc

	-- Fiscal year (Nepal: Shrawan 1 to Ashadh end)
	fiscal_year_bs			VARCHAR(9) NULL,
	fiscal_quarter			TINYINT NULL, -- 1-4
	is_fiscal_year_start	BIT NULL,
	is_fiscal_year_end		BIT NULL,
	is_month_end_bs			BIT NULL,

	-- Utility
	is_business_day			BIT NOT NULL DEFAULT 1,
	is_public_holiday		BIT NOT NULL DEFAULT 0
);



-- DIM_METRIC_GROUP + MAP_METRIC_ACCOUNT - Semantic Metric Layer

-- Defines composite metric like 'Total Deposits', 'Total Loans'
CREATE TABLE DIM_METRIC_GROUP (
	metric_group_id			INT IDENTITY(1,1) PRIMARY KEY,
	metric_name				VARCHAR(50) NOT NULL UNIQUE, -- 'Total Deposits'
	metric_description		VARCHAR(MAX) NOT NULL, 
	calculation_rule		VARCHAR(10) NOT NULL DEFAULT 'SUM', -- SUM, NET
	guardrail_note			NVARCHAR(500) NULL -- 'Use governed hierarchy'
);

-- Maps which accuont heads belong to which metric
CREATE TABLE MAP_METRIC_ACCOUNT (
	metric_group_id		INT NOT NULL REFERENCES DIM_METRIC_GROUP,
	account_head_id		INT NOT NULL REFERENCES DIM_ACCOUNT_HEAD,
	sign_multiplier		SMALLINT NOT NULL DEFAULT 1, -- +1 OR -1 for net calcs

	PRIMARY KEY (metric_group_id, account_head_id)
);

-- Fact table
-- FACT_DAILY_BALANCE
CREATE TABLE FACT_DAILY_BALANCE (
	balance_id		BIGINT IDENTITY(1,1) PRIMARY KEY,
	date_id			INT NOT NULL REFERENCES DIM_DATE(date_id),
	account_head_id INT NOT NULL REFERENCES DIM_ACCOUNT_HEAD(account_head_id),
	branch_id		INT NOT NULL REFERENCES DIM_BRANCH(branch_id),

	-- Balance
	bal_current		DECIMAL(18,4) NOT NULL, -- Current balance (snapshot)
	bal_current_dr	DECIMAL(18,4) NOT NULL DEFAULT 0,
	bal_current_cr	DECIMAL(18,4) NOT NULL DEFAULT 0,
	bal_prev_month	DECIMAL(18,4) NULL, -- Balance at prior month end
	bal_prev_year	DECIMAL(18,4) NULL, -- Balance at prior FY end
	bal_this_month	DECIMAL(18,4) NULL, -- Movement within current month
	incr_decr_bal	DECIMAL(18,4) NULL, -- Day-on-day change

	-- ETL metadata
	loaded_at		DATETIME2 NOT NULL DEFAULT GETDATE(),

	-- Unique constraints: one balance per head per branch per date
	CONSTRAINT UQ_DAILY_BALANCE UNIQUE (date_id, account_head_id, branch_id)
);

-- Critical covering index for the most common queries
CREATE NONCLUSTERED INDEX IX_FACT_DATE_HEAD
	ON FACT_DAILY_BALANCE (date_id, account_head_id)
	INCLUDE (bal_current, branch_id);

CREATE NONCLUSTERED INDEX IX_FACT_HEAD_DATE
	ON FACT_DAILY_BALANCE (account_head_id, date_id)
	INCLUDE (bal_current, branch_id);


-- Precomputed analytics layer

-- AGG_DAILY_METRICS
CREATE TABLE AGG_DAILY_METRICS (
	date_id				INT NOT NULL,
	branch_id			INT NOT NULL,
	metric_group_id		INT NOT NULL REFERENCES DIM_METRIC_GROUP,

	-- Today's computer value
	metric_value		DECIMAL(18,4) NOT NULL,

	-- Pre-computer comparisons (so the AI never calculates these)
	val_prev_day		DECIMAL(18,4) NULL,
	chg_day_abs			DECIMAL(18,4) NULL, -- metric_value - val_prev_day
	chg_day_pct			DECIMAL(18,4) NULL, -- % change

	val_prev_month_end	DECIMAL(18,4) NULL,
	chg_month_abs		DECIMAL(18,4) NULL,
	chg_month_pct		DECIMAL(18,4) NULL,

	val_prev_year		DECIMAL(18,4) NULL, -- Same date, 1 year ago
	chg_yoy_abs			DECIMAL(18,4) NULL,
	chg_yoy_pct			DECIMAL(18,4) NULL,
		
	val_fy_opening		DECIMAL(18,4) NULL, -- FY start value
	chg_fytd_abs		DECIMAL(18,4) NULL,
	chg_fytd_pct		DECIMAL(18,4) NULL

	PRIMARY KEY (date_id, branch_id, metric_group_id)

);


-- AGG_ROLLING_STATS
CREATE TABLE AGG_ROLLING_STATS (
	date_id				INT NOT NULL,
	account_head_id		INT NOT NULL,
	branch_id			INT NOT NULL,

	-- Rolling averages
	avg_7d				DECIMAL(18,4) NULL,
	avg_30d				DECIMAL(18,4) NULL,
	avg_90d				DECIMAL(18,4) NULL,
	avg_365d			DECIMAL(18,4) NULL,

	-- Rolling std deviation (for anamoly detection)
	stddev_30d			DECIMAL(18,4) NULL,
	stddev_90d			DECIMAL(18,4) NULL,

	-- Z-score (how many SDs from mean)
	zscore_30d			DECIMAL(18,4) NULL,
	ZSCORE_90D			DECIMAL(18,4) NULL,

	-- Extremes
	min_365d			DECIMAL(18,4) NULL,
	max_365d			DECIMAL(18,4) NULL,
	is_12m_high			BIT NOT NULL DEFAULT 0,
	is_12m_low			BIT NOT NULL DEFAULT 0,

	-- Volatility
	coeff_of_variation_30d	DECIMAL(18,4) NULL, -- stddev/mean

	-- Trend direction
	trend_direction_30d		VARCHAR(10) NULL, -- 'UP', 'DOWN', 'FLAT'
	trend_slope_30d			DECIMAL(18,4) NULL, -- Linear regression slope

	PRIMARY KEY (date_id, account_head_id, branch_id)
);


-- AGG_RATIO_DAILY
CREATE TABLE AGG_RATIO_DAILY (
	date_id		INT NOT NULL,
	branch_id	INT NOT NULL,

	-- Key ratios (all as percentages)
	loan_to_deposit				DECIMAL(18,4) NULL,
	liquid_assets_to_deposit	DECIMAL(18,4) NULL,
	borrowing_to_deposit		DECIMAL(18,4) NULL,
	loan_to_assets				DECIMAL(18,4) NULL,
	investment_to_assets		DECIMAL(18,4) NULL,
	borrowing_to_assets			DECIMAL(18,4) NULL,
	expense_to_income			DECIMAL(18,4) NULL,
	staff_expense_ratio			DECIMAL(18,4) NULL,
	interest_income_ratio		DECIMAL(18,4) NULL,
	cash_to_deposit				DECIMAL(18,4) NULL,
	net_interest_income			DECIMAL(18,4) NULL,

	-- Ratio changes
	loan_to_deposit_chg_30d		DECIMAL(18,4) NULL,
	expense_to_income_chg_30d	DECIMAL(18,4) NULL,
	-- other ratios can be added in the same pattern

	PRIMARY KEY (date_id, branch_id)
);


-- AGG_CAGR (Compound Annual Growth Rate)
CREATE TABLE AGG_CAGR (
	as_of_date_id		INT NOT NULL,
	metric_group_id		INT NOT NULL,
	branch_id			INT NOT NULL,
	period_years		TINYINT NOT NULL, -- 1, 3, 5, 10

	beginning_date_id	INT NULL, -- the day beginning_value was taken from
	beginning_value		DECIMAL(18,4) NULL,
	ending_value		DECIMAL(18,4) NULL,
	cagr_pct			DECIMAL(18,4) NULL,

	PRIMARY KEY (as_of_date_id, metric_group_id, branch_id, period_years)
);


