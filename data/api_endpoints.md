# INFINITY API: what each endpoint does

Base address: `http://localhost:8090` (your laptop). Live, clickable version: `http://localhost:8090/docs`.

## The flow in one minute

1. `POST /api/auth/login` with client id, username and password. You get an **access token** (valid 15 minutes) and a **refresh token**.
2. Send the access token on every other call: header `Authorization: Bearer <access_token>`.
3. After about 15 minutes the access token expires. Call `POST /api/auth/refresh` to get a new pair without asking for the password again.
4. `POST /api/auth/logout` when finished.

The client (bank) and the user's branches come **from the token**, never from what the caller types. That is what keeps one bank's data away from another's, and one branch's data away from users who have no right to it.

## Without login

| Endpoint | What it does |
|---|---|
| `GET /healthz` | "Is the program running?" Answers `{"status":"ok"}`. Used by monitoring. |
| `GET /readyz` | "Can it actually work?" Checks Redis, the control database and the data database, and reports whether the LLM Guard (needed for chat) is up. Answers 503 when something essential is down. |
| `POST /api/auth/login` | Checks client id + username + password against the control database. Returns the tokens plus who you are: `user_id`, `full_name`, `scope` (`ALL` or `BRANCHES`) and `allowed_branches`. Wrong credentials, an inactive user and an unknown client all give the same 401, and repeated failures lock the account for a while. Optional `branch_id` narrows the session to one of your own branches. |
| `POST /api/auth/refresh` | Trades a refresh token for a new access token **and a new refresh token**. The old refresh token stops working. Presenting an old one again is treated as theft and ends the whole session. Rights are re-read from the database here, so a changed branch right applies within 15 minutes. A session ends after 1 hour idle or 12 hours in total. |
| `POST /api/auth/logout` | Ends the session: the refresh token can no longer be used. Always answers 204. |

## With login (send `Authorization: Bearer <access_token>`)

| Endpoint | What it does |
|---|---|
| `GET /api/chat/quick-questions` | The list of ready-made questions for buttons in the UI: `q1` total deposits today, `q2` total loans today, `q3` CD ratio today, `q4` compare deposits of branches 001 and 002. |
| `POST /api/chat/quick` | Body `{"question_id": "q1"}`. Runs the pre-written, pre-checked SQL for that question and answers immediately. No AI model and no LLM Guard involved. Totals cover only the branches the user may see (all of them for head-office users). |
| `POST /api/chat/stream` | The real chat. Body `{"message": "...", "conversation_id": "optional"}`. The question passes the LLM Guard, the AI writes SQL, the SQL is validated, then run read-only, and the answer is streamed back word by word (Server-Sent Events). Pass the `conversation_id` of an earlier answer to continue that conversation. Limited to 20 requests a minute per user. Needs the LLM Guard to be reachable. |
| `GET /api/conversations` | The logged-in user's previous chats, newest first, with title, start time, last activity and number of turns. Optional `limit` and `before` for paging. Only the user's own chats are ever listed. |
| `GET /api/conversations/{conversation_id}` | Every question and answer of one of your chats, oldest first. Someone else's chat answers "not found". |

## Common answers

| Code | Meaning |
|---|---|
| 200 / 204 | Worked. |
| 401 | Not logged in, wrong password, expired token or refresh token. |
| 403 | The `X-Client-Id` header does not match the client in the token. |
| 404 | Conversation not found (or not yours). |
| 422 | The request body is missing a field or has the wrong shape. |
| 429 | Too many requests or login attempts; wait and retry. |
| 503 | A dependency (database, Redis, LLM Guard) is unavailable. The system stops rather than guess. |

## Try it in 3 steps

1. Open `http://localhost:8090/docs`.
2. `POST /api/auth/login` > Try it out > `{"client_id": "demo", "username": "0001", "password": "<demo password>"}`.
3. Copy `access_token`, click **Authorize** at the top, paste it, then try `GET /api/chat/quick-questions` and `POST /api/chat/quick`.
