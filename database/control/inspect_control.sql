-- ============================================================================
-- inspect_control.sql
-- READ-ONLY queries to look at the control database and the conversation log for yourself.
-- Safe to run in SQL Server Management Studio / Azure Data Studio against the database that holds
-- the `control` schema (INFINITY_120_001 in development). It changes nothing.
-- Password hashes are shown only as their first characters.
-- ============================================================================

-- 1. What exists in the control schema
SELECT TABLE_SCHEMA, TABLE_NAME
FROM INFORMATION_SCHEMA.TABLES
WHERE TABLE_SCHEMA = 'control'
ORDER BY TABLE_NAME;

-- 2. Clients (tenants) and how many users each has
SELECT c.client_id, c.display_name, c.is_active, c.created_at,
       (SELECT COUNT(*) FROM control.app_user u WHERE u.client_id = c.client_id) AS users
FROM control.client AS c
ORDER BY c.client_id;

-- 3. Users, their scope and branches. all_branches = 1 means "every branch" (head-office style).
SELECT u.client_id, u.user_id, u.username, u.full_name, u.role, u.is_active, u.all_branches,
       LEFT(u.password_hash, 14) + '...' AS password_hash_start,
       (SELECT STRING_AGG(r.branch_code, ',') WITHIN GROUP (ORDER BY r.branch_code)
        FROM control.user_branch_right r
        WHERE r.client_id = u.client_id AND r.user_id = u.user_id) AS branches
FROM control.app_user AS u
ORDER BY u.client_id, u.all_branches DESC, u.username;

-- 4. Head-office style users versus branch users
SELECT client_id,
       SUM(CASE WHEN all_branches = 1 THEN 1 ELSE 0 END) AS head_office_users,
       SUM(CASE WHEN all_branches = 0 THEN 1 ELSE 0 END) AS branch_users,
       SUM(CASE WHEN is_active = 0 THEN 1 ELSE 0 END)    AS inactive_users
FROM control.app_user
GROUP BY client_id;

-- 5. Branch rights (one row per user and branch)
SELECT client_id, user_id, branch_code
FROM control.user_branch_right
ORDER BY client_id, user_id, branch_code;

-- 6. Users that have no way to see any branch (these cannot log in)
SELECT u.client_id, u.username
FROM control.app_user u
WHERE u.all_branches = 0
  AND NOT EXISTS (SELECT 1 FROM control.user_branch_right r
                  WHERE r.client_id = u.client_id AND r.user_id = u.user_id);

-- 7. Conversation log: rows per client ('' = written before clients existed / by the Streamlit demo)
SELECT CASE WHEN client_id = '' THEN '(none)' ELSE client_id END AS client_id,
       COUNT(*) AS turns, COUNT(DISTINCT user_id) AS users, MAX(created_at) AS last_turn
FROM dbo.conversation_turns
GROUP BY client_id;

-- 8. The latest logged turns with their client (messages shortened)
SELECT TOP 20 turn_id, client_id, user_id, route, status, created_at,
       LEFT(user_message, 60) AS user_message_start
FROM dbo.conversation_turns
ORDER BY turn_id DESC;

-- 9. Who may do what: the application logins and their rights on the key objects
SELECT dp.name AS db_user, dp.type_desc,
       OBJECT_NAME(p.major_id) AS object_name, p.permission_name, p.state_desc
FROM sys.database_principals dp
JOIN sys.database_permissions p ON p.grantee_principal_id = dp.principal_id
WHERE dp.name IN ('infinity_control_reader', 'infinity_app_reader')
ORDER BY dp.name, object_name, p.permission_name;
