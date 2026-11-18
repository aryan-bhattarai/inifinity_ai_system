-- ============================================================================
-- 5_cagr_beginning_date.sql
-- Stores the date each CAGR's beginning value was taken from. Idempotent: safe to run twice.
--
-- WHY: AGG_CAGR held only the as-of (ending) date. The beginning value is the nearest stored
-- day about period_years earlier, which is not always that day a year back (the data starts on
-- 2024-07-16), so an answer could not say which two dates it compared and the model guessed.
--
-- RUN ORDER: this file, then database/stored_procedure/sp_RefreshCAGR.sql and
-- database/views/vw_CAGR.sql, then recompute CAGR for every date. Rows written before the
-- recompute have no beginning date.
--
-- Requires: a DBA / owner login (the application logins only read the views).
-- ============================================================================

IF COL_LENGTH(N'dbo.AGG_CAGR', N'beginning_date_id') IS NULL
BEGIN
    ALTER TABLE dbo.AGG_CAGR ADD beginning_date_id INT NULL;
END
GO
