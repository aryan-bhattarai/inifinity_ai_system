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

select head_name_clean, MAX(cs_sort_key) as cs
from DIM_ACCOUNT_HEAD
group by head_name_clean
order by cs


SELECT  J.name AS Running_Jobs,
        JA.start_execution_date AS Start_Time,
        DATEDIFF(SS, JA.start_execution_date, GETDATE()) AS Elapsed_Secs
FROM msdb.dbo.sysjobactivity JA
JOIN msdb.dbo.sysjobs J ON J.job_id = JA.job_id
WHERE JA.start_execution_date IS NOT NULL
  AND JA.stop_execution_date IS NULL
ORDER BY JA.start_execution_date;

select distinct financial_category
from DIM_ACCOUNT_HEAD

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