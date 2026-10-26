-- ============================================================================
-- 3_conversation_log.sql
-- Durable per-user log of every conversation turn: content, tokens, cost, model.
-- Append-only. Written by the application with an INSERT-only login.
-- ============================================================================

IF OBJECT_ID(N'dbo.conversation_turns', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.conversation_turns (
        turn_id            BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT PK_conversation_turns PRIMARY KEY,
        conversation_id    UNIQUEIDENTIFIER     NOT NULL,
        user_id            NVARCHAR(100)        NOT NULL,
        user_full_name     NVARCHAR(200)        NOT NULL,
        user_message       NVARCHAR(MAX)        NOT NULL,   -- sanitized by the security gate
        assistant_response NVARCHAR(MAX)        NOT NULL,   -- sanitized final output
        route              NVARCHAR(100)        NOT NULL,
        status             VARCHAR(20)          NOT NULL
            CONSTRAINT CK_conversation_turns_status CHECK (status IN ('ok', 'security_blocked', 'error')),
        created_at         DATETIME2(3)         NOT NULL,   -- UTC, start of the turn
        latency_ms         INT                  NOT NULL,
        input_tokens       INT                  NOT NULL,
        output_tokens      INT                  NOT NULL,
        total_tokens       INT                  NOT NULL,
        cost_usd           DECIMAL(18,8)        NOT NULL,   -- sum over all LLM calls in the turn
        models_used        NVARCHAR(MAX)        NOT NULL CONSTRAINT CK_conversation_turns_models_json CHECK (ISJSON(models_used) = 1),
        llm_calls          NVARCHAR(MAX)        NOT NULL CONSTRAINT CK_conversation_turns_calls_json CHECK (ISJSON(llm_calls) = 1),
        pricing_version    NVARCHAR(100)        NOT NULL
    );

    CREATE INDEX IX_conversation_turns_user_created
        ON dbo.conversation_turns (user_id, created_at DESC);

    -- Not unique: conversation ids are scoped to a user (user_id is always part of the lookup).
    CREATE INDEX IX_conversation_turns_conversation_created
        ON dbo.conversation_turns (conversation_id, created_at);
END
GO

-- ----------------------------------------------------------------------------
-- Least-privilege login for the application (run once by a DBA; adjust names).
-- The app needs INSERT only: no SELECT, UPDATE or DELETE.
--
--   CREATE LOGIN [infinity_audit_writer] WITH PASSWORD = '<set-securely>';
--   CREATE USER  [infinity_audit_writer] FOR LOGIN [infinity_audit_writer];
--   GRANT INSERT ON dbo.conversation_turns TO [infinity_audit_writer];
--
-- Then set SQL_AUDIT_USER / SQL_AUDIT_PASSWORD in the application's environment.
-- ----------------------------------------------------------------------------
