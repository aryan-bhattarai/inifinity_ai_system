-- ============================================================================
-- 4_conversation_log_client.sql
-- Makes the conversation log tenant-aware: adds client_id to dbo.conversation_turns and
-- re-indexes so every lookup is (client_id, user_id, ...). Idempotent: safe to run twice.
--
-- WHY: users are identified by (client_id, user_id). The same user id can exist at two clients,
-- so reading history by user_id alone would show one client's chats to another client's user.
--
-- RUN ORDER: run this BEFORE deploying the application version that reads and writes client_id.
-- Until it has run, the new INSERT fails (the turn is logged as an error, the user still gets
-- an answer) and the history endpoints answer 503.
--
-- Requires: 3_conversation_log.sql already applied. Needs ALTER on dbo.conversation_turns
-- (a DBA / owner login; the application logins only INSERT and SELECT).
-- ============================================================================

-- 1. The column. '' means "no client": rows written before this migration, and sessions that
--    have no client id (the legacy Streamlit demo). Token-based sessions always carry a client id.
IF COL_LENGTH(N'dbo.conversation_turns', N'client_id') IS NULL
BEGIN
    ALTER TABLE dbo.conversation_turns
        ADD client_id VARCHAR(64) NOT NULL
            CONSTRAINT DF_conversation_turns_client_id DEFAULT '';
END
GO

-- 2. Indexes led by (client_id, user_id): list-my-chats and open-one-chat.
IF NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE name = N'IX_conversation_turns_client_user_created'
      AND object_id = OBJECT_ID(N'dbo.conversation_turns')
)
BEGIN
    CREATE INDEX IX_conversation_turns_client_user_created
        ON dbo.conversation_turns (client_id, user_id, created_at DESC)
        INCLUDE (conversation_id, route);
END
GO

IF NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE name = N'IX_conversation_turns_client_user_conversation'
      AND object_id = OBJECT_ID(N'dbo.conversation_turns')
)
BEGIN
    CREATE INDEX IX_conversation_turns_client_user_conversation
        ON dbo.conversation_turns (client_id, user_id, conversation_id, created_at);
END
GO

-- 3. The two indexes from 3_conversation_log.sql are superseded (they lead with user_id or
--    conversation_id alone, which is exactly the lookup this migration removes).
IF EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE name = N'IX_conversation_turns_user_created'
      AND object_id = OBJECT_ID(N'dbo.conversation_turns')
)
    DROP INDEX IX_conversation_turns_user_created ON dbo.conversation_turns;
GO

IF EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE name = N'IX_conversation_turns_conversation_created'
      AND object_id = OBJECT_ID(N'dbo.conversation_turns')
)
    DROP INDEX IX_conversation_turns_conversation_created ON dbo.conversation_turns;
GO

-- 4. OPTIONAL BACKFILL (run by hand, once, after checking). Rows written before this migration
--    have client_id = '' and are therefore visible only to sessions without a client id. If all
--    of them belong to ONE client, assign them to it so that client's users see their old chats:
--
--      UPDATE dbo.conversation_turns
--      SET    client_id = '<the client id used in control.client>'
--      WHERE  client_id = '';
--
--    Do NOT run it if the old rows came from more than one organisation.
