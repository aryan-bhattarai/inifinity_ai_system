-- ============================================================================
-- 001_control_schema.sql
-- Control database: which clients exist, who may log in to each, and their branch rights.
-- NOT EXECUTED BY THE APPLICATION. Run once by a DBA against the control database.
-- Matches app/auth/sqlserver_directory.py.
--
-- Users are identified by (client_id, user_id): the same user id or username may exist
-- at several clients. Passwords are stored only as hashes (scheme: app/auth/password.py).
-- ============================================================================

IF SCHEMA_ID(N'control') IS NULL EXEC (N'CREATE SCHEMA control');
GO

IF OBJECT_ID(N'control.client', N'U') IS NULL
BEGIN
    CREATE TABLE control.client (
        client_id     VARCHAR(64)   NOT NULL CONSTRAINT PK_control_client PRIMARY KEY,
        display_name  NVARCHAR(200) NOT NULL,
        is_active     BIT           NOT NULL CONSTRAINT DF_control_client_active DEFAULT 1,
        created_at    DATETIME2(3)  NOT NULL CONSTRAINT DF_control_client_created DEFAULT SYSUTCDATETIME()
    );
END
GO

IF OBJECT_ID(N'control.app_user', N'U') IS NULL
BEGIN
    CREATE TABLE control.app_user (
        client_id      VARCHAR(64)   NOT NULL,
        user_id        NVARCHAR(100) NOT NULL,   -- id used in logs, memory and conversation history
        username       NVARCHAR(100) NOT NULL,   -- what the person types at login
        full_name      NVARCHAR(200) NOT NULL,
        role           VARCHAR(30)   NOT NULL,   -- informational, carried in the token
        password_hash  VARCHAR(255)  NOT NULL,   -- scrypt$N$r$p$salt$key
        is_active      BIT           NOT NULL CONSTRAINT DF_control_user_active DEFAULT 1,
        all_branches   BIT           NOT NULL CONSTRAINT DF_control_user_all DEFAULT 0,  -- e.g. head office
        created_at     DATETIME2(3)  NOT NULL CONSTRAINT DF_control_user_created DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_control_app_user PRIMARY KEY (client_id, user_id),
        CONSTRAINT UQ_control_app_user_username UNIQUE (client_id, username),
        CONSTRAINT FK_control_app_user_client FOREIGN KEY (client_id) REFERENCES control.client (client_id)
    );
END
GO

IF OBJECT_ID(N'control.user_branch_right', N'U') IS NULL
BEGIN
    CREATE TABLE control.user_branch_right (
        client_id    VARCHAR(64)   NOT NULL,
        user_id      NVARCHAR(100) NOT NULL,
        branch_code  VARCHAR(20)   NOT NULL,
        CONSTRAINT PK_control_user_branch_right PRIMARY KEY (client_id, user_id, branch_code),
        CONSTRAINT FK_control_user_branch_right_user FOREIGN KEY (client_id, user_id)
            REFERENCES control.app_user (client_id, user_id)
    );
END
GO

-- ----------------------------------------------------------------------------
-- Least-privilege login for the application (run once by a DBA; adjust names).
-- The API only reads this database.
--
--   CREATE LOGIN [infinity_control_reader] WITH PASSWORD = '<set-securely>';
--   CREATE USER  [infinity_control_reader] FOR LOGIN [infinity_control_reader];
--   GRANT SELECT ON SCHEMA::control TO [infinity_control_reader];
--
-- Then set CONTROL_SQL_SERVER, CONTROL_SQL_DB, CONTROL_SQL_USER, CONTROL_SQL_PASSWORD.
-- ----------------------------------------------------------------------------
