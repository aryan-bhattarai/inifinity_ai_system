-- ============================================================================
-- manage_users.sql
-- Add and change users directly in the control database (SQL Server Management Studio, Azure Data
-- Studio, sqlcmd). The API reads these tables live, so a new user can log in immediately.
--
-- Easier alternative that needs no hash: python -m scripts.manage_control_db add-user ...
--
-- HOW TO USE
--   1. Make the password hash (the database must never contain a plain password):
--        python -m scripts.hash_password        (type the password at the hidden prompt, copy the output)
--   2. SECTION A below: edit the values in the "EDIT HERE" block, paste the hash, run the whole section.
--      It refuses (and changes nothing) if the client is unknown, the hash is not a real hash, the user
--      already exists, or a branch is missing. Run it as the ADMIN login: the application logins are
--      read-only on purpose.
--   3. SECTIONS B-H are single statements: remove the leading "-- " of the one you need, edit it, run it.
--      Anything you do not uncomment does nothing.
-- Rights apply to new logins immediately and to people already signed in at their next token renewal
-- (within 15 minutes).
-- ============================================================================
SET NOCOUNT ON;

-- ============================ SECTION A: ADD A USER ============================
-- ---- EDIT HERE ----
DECLARE @client_id     VARCHAR(64)   = 'demo';                 -- must already exist in control.client
DECLARE @user_id       NVARCHAR(100) = '0300';                 -- the id used in logs and chat history
DECLARE @username      NVARCHAR(100) = 'new.user';             -- what the person types to log in
DECLARE @full_name     NVARCHAR(200) = 'New User';
DECLARE @role          VARCHAR(30)   = 'BRANCH_MANAGER';       -- or HEAD_OFFICE (informational)
DECLARE @all_branches  BIT           = 0;                      -- 1 = every branch (head office style)
DECLARE @branches      VARCHAR(200)  = '001,002';              -- comma separated; ignored when @all_branches = 1
DECLARE @password_hash VARCHAR(255)  = 'PASTE_HASH_HERE';      -- from: python -m scripts.hash_password
-- ---- END EDIT ----

IF NOT EXISTS (SELECT 1 FROM control.client WHERE client_id = @client_id)
    THROW 50001, 'Unknown client: add it to control.client first (see section G).', 1;
IF @password_hash NOT LIKE 'scrypt$%'
    THROW 50002, 'Paste a password hash made with: python -m scripts.hash_password', 1;
IF EXISTS (SELECT 1 FROM control.app_user WHERE client_id = @client_id AND (user_id = @user_id OR username = @username))
    THROW 50003, 'That user id or username already exists for this client.', 1;
IF @all_branches = 0 AND NOT EXISTS (SELECT 1 FROM STRING_SPLIT(@branches, ',') WHERE LTRIM(RTRIM(value)) <> '')
    THROW 50004, 'Give at least one branch, or set @all_branches = 1.', 1;
IF @all_branches = 0 AND EXISTS (
        SELECT 1 FROM STRING_SPLIT(@branches, ',') s
        WHERE LTRIM(RTRIM(s.value)) <> ''
          AND NOT EXISTS (SELECT 1 FROM dbo.DIM_BRANCH b WHERE b.branch_code = LTRIM(RTRIM(s.value)) AND b.is_active = 1))
    THROW 50005, 'One of the branches does not exist or is inactive (see dbo.DIM_BRANCH).', 1;

BEGIN TRANSACTION;
    INSERT INTO control.app_user (client_id, user_id, username, full_name, role, password_hash, all_branches)
    VALUES (@client_id, @user_id, @username, @full_name, @role, @password_hash, @all_branches);

    INSERT INTO control.user_branch_right (client_id, user_id, branch_code)
    SELECT DISTINCT @client_id, @user_id, LTRIM(RTRIM(value))
    FROM STRING_SPLIT(@branches, ',')
    WHERE LTRIM(RTRIM(value)) <> '' AND @all_branches = 0;
COMMIT;

SELECT 'user added' AS result, u.client_id, u.user_id, u.username, u.full_name, u.role, u.all_branches,
       (SELECT STRING_AGG(r.branch_code, ',') FROM control.user_branch_right r
        WHERE r.client_id = u.client_id AND r.user_id = u.user_id) AS branches
FROM control.app_user u WHERE u.client_id = @client_id AND u.user_id = @user_id;
GO

-- ============================ SECTIONS B-H: ONE STATEMENT EACH ============================

-- B. Change a password (new hash from scripts.hash_password)
-- UPDATE control.app_user SET password_hash = 'PASTE_NEW_HASH' WHERE client_id = 'demo' AND username = 'new.user';

-- C. Deactivate / reactivate a user (cannot log in or renew; reversible)
-- UPDATE control.app_user SET is_active = 0 WHERE client_id = 'demo' AND username = 'new.user';
-- UPDATE control.app_user SET is_active = 1 WHERE client_id = 'demo' AND username = 'new.user';

-- D. Give or take away a branch
-- INSERT INTO control.user_branch_right (client_id, user_id, branch_code) VALUES ('demo', '0300', '002');
-- DELETE FROM control.user_branch_right WHERE client_id = 'demo' AND user_id = '0300' AND branch_code = '002';

-- E. Turn the "every branch" (head office) right on or off
-- UPDATE control.app_user SET all_branches = 1 WHERE client_id = 'demo' AND username = 'new.user';

-- F. Delete a user for good (rights first). Prefer C (deactivate): history keeps referring to the user id.
-- DELETE FROM control.user_branch_right WHERE client_id = 'demo' AND user_id = '0300';
-- DELETE FROM control.app_user          WHERE client_id = 'demo' AND user_id = '0300';

-- G. Add a client (company). Its users then use this client id at login.
-- INSERT INTO control.client (client_id, display_name) VALUES ('himal-bank', 'Himal Bank');
-- Note: a client's data must be reachable too: add its id to DATA_SOURCE_CLIENT_IDS in the API's .env.

-- H. Deactivate a whole client (nobody of that client can log in or renew)
-- UPDATE control.client SET is_active = 0 WHERE client_id = 'himal-bank';
