-- ============================================================================
-- 6_dim_date_month_names.sql
-- Sets DIM_DATE.month_name_bs from month_bs. Idempotent: safe to run twice.
--
-- WHY: the names were loaded from the source column COPOMIS_LLM.NEP_MONTH, which does not match
-- the Nepali date: every month number carried two wrong names (Baisakh rows said SHRAWAN or
-- BHADRA, Ashadh rows ASWIN or KARTIK). Answers that named a month and month lookups were wrong.
-- 1_master_etl.sql now derives the name from the month number too.
--
-- The names are the first spellings in app/models/nepali_calendar.py (keep in step).
-- Requires: a DBA / owner login.
-- ============================================================================

UPDATE dbo.DIM_DATE
SET month_name_bs = CASE month_bs
        WHEN 1 THEN 'BAISAKH'  WHEN 2 THEN 'JESTHA'   WHEN 3 THEN 'ASHADH'
        WHEN 4 THEN 'SHRAWAN'  WHEN 5 THEN 'BHADRA'   WHEN 6 THEN 'ASHWIN'
        WHEN 7 THEN 'KARTIK'   WHEN 8 THEN 'MANGSIR'  WHEN 9 THEN 'POUSH'
        WHEN 10 THEN 'MAGH'    WHEN 11 THEN 'FALGUN'  WHEN 12 THEN 'CHAITRA'
    END
WHERE month_bs BETWEEN 1 AND 12;
GO
