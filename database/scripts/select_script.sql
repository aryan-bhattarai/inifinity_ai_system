-- tables
select * from AGG_DAILY_METRICS
select * from AGG_ROLLING_STATS
select * from AGG_CAGR
select * from AGG_RATIO_DAILY
select * from DIM_BRANCH
select * from DIM_DATE
select * from DIM_ACCOUNT_HEAD
select * from DIM_METRIC_GROUP
select * from MAP_METRIC_ACCOUNT

select * from FACT_DAILY_BALANCE
select * from COPOMIS_LLM

-- views
select * from vw_RatioSnapshot
select * from vw_MetricSnapshot
select * from vw_CAGR
select * from vw_BalanceTrend
select * from vw_Anomalies


select head_name_clean, MAX(cs_sort_key) as cs
from DIM_ACCOUNT_HEAD
group by head_name_clean
order by cs


SELECT U.USER_ID, U.FULL_NAME, UG.USER_GROUP_CODE, UG.USER_GROUP_NAME, UM.EFFECT_DATE  
FROM USER_RIGHTS_ASSIGN_MAST UM
    INNER JOIN USERS U 
        ON U.USER_ID =UM.USER_ID
    INNER JOIN USER_RIGHTS_ASSIGN_BRANCH UB 
        ON UB.USER_RIGHTS_ASSIGN_MAST_ID =UM.TRAN_ID
    INNER JOIN USER_RIGHTS_ASSIGN_ROLE UR 
        ON UR.USER_RIGHTS_ASSIGN_MAST_ID =UM.TRAN_ID
    INNER JOIN USER_GROUP UG 
        ON UG.USER_GROUP_CODE =UR.USER_GROUP_CODE
WHERE UM.STATUS=1


SELECT  J.name AS Running_Jobs,
        JA.start_execution_date AS Start_Time,
        DATEDIFF(SS, JA.start_execution_date, GETDATE()) AS Elapsed_Secs
FROM msdb.dbo.sysjobactivity JA
JOIN msdb.dbo.sysjobs J ON J.job_id = JA.job_id
WHERE JA.start_execution_date IS NOT NULL
  AND JA.stop_execution_date IS NULL
ORDER BY JA.start_execution_date;


select dmg.metric_name, dmg.calculation_rule, dah.financial_category, dah.financial_subcategory, dah.head_name_clean
from MAP_METRIC_ACCOUNT as mma
inner join DIM_METRIC_GROUP as dmg 
    on mma.metric_group_id = dmg.metric_group_id
inner join DIM_ACCOUNT_HEAD as dah
    on mma.account_head_id = dah.account_head_id

select 
    dmg.metric_group_id, 
    dmg.metric_name, 
    dmg.calculation_rule, 
    dah.account_head_id, 
    dah.head_name_clean, 
    dah.financial_category, 
    dah.financial_subcategory
from DIM_METRIC_GROUP as dmg
inner join MAP_METRIC_ACCOUNT as mma
on dmg.metric_group_id = mma.metric_group_id
inner join DIM_ACCOUNT_HEAD as dah
on dah.account_head_id = mma.account_head_id


    SELECT ENG_DATE, BR_CODE, HEAD_NAME, COUNT(*)
    FROM COPOMIS_LLM
    GROUP BY ENG_DATE, BR_CODE, HEAD_NAME
    HAVING COUNT(*) > 1;




with BaseData as (
    SELECT
        ENG_DATE,
        -- Extract the parent prefix for ANY CS code
        CASE WHEN CHARINDEX('.', CS) > 0 THEN SUBSTRING(CS, 1, CHARINDEX('.', CS) - 1) ELSE CS END AS Parent_CS,
        CS,
        HEAD_NAME,
        BR_CODE,
        SHOW_TOTAL,
        BAL_CURRENT
    FROM COPOMIS_LLM
),
WindowedData AS (
    SELECT
        ENG_DATE,
        Parent_CS,
        CS AS Actual_CS,
        HEAD_NAME,
        BR_CODE,
        SHOW_TOTAL AS Is_Parent_Row,
        BAL_CURRENT AS Row_Balance,

        -- WINDOW FUNCTION 1: Sum up all CHILDREN (SHOW_TOTAL='NO') across all branches
        SUM(CASE WHEN SHOW_TOTAL = 'NO' THEN BAL_CURRENT ELSE 0 END)
            OVER (PARTITION BY ENG_DATE, Parent_CS) AS Org_Wide_Children_Sum,

        -- WINDOW FUNCTION 2: Grab the PARENT value (SHOW_TOTAL='YES')
        MAX(CASE WHEN SHOW_TOTAL = 'YES' THEN BAL_CURRENT ELSE 0 END)
            OVER (PARTITION BY ENG_DATE, Parent_CS) AS Declared_Parent_Value
    FROM BaseData
)
SELECT
    *,
    -- If the pattern holds, this Variance column will be 0.00 everywhere!
    (Declared_Parent_Value - Org_Wide_Children_Sum) AS Variance
FROM WindowedData
ORDER BY
    ENG_DATE DESC,
    Parent_CS,
    Actual_CS,
    BR_CODE


select MAX(ENG_DATE) from COPOMIS_LLM 
select * from vw_CAGR where metric_name='Total Deposits' and branch_name='HATTI GAUDA SERVICE CENTER' order by date_ad;

-- 2025-07-15

select * from vw_CAGR where metric_name='Total Income' and date_ad='2025-07-15';