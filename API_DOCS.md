# COPOMIS AI - Backend API Documentation

This document outlines how to start the FastAPI backend and consume the AI endpoints from any frontend application.

## 🚀 Starting the Server

To start the backend server, run the following command from the root of the project:

```bash
python -m uvicorn app.api.main:app --port 8000 --host 0.0.0.0 --reload
```

The server will be accessible at: `http://localhost:8000` (or your machine's IP address on the local network).
An interactive Swagger UI is automatically generated and available at: `http://localhost:8000/docs`.

---

## 🔐 1. Authentication
All endpoints (except login) require a JWT Bearer Token. You must authenticate first to securely load your branch permissions.

### `POST /api/auth/login`

**Request:**
```http
POST /api/auth/login
Content-Type: application/json

{
  "user_id": "0104",
  "password": "any"
}
```

**Response (200 OK):**
```json
{
  "access_token": "eyJhbGciOiJIUzI1...",
  "token_type": "bearer",
  "user_id": "0104",
  "full_name": "ANISHA KHADKA",
  "allowed_branches": ["001"]
}
```
*Action:* The frontend should save the `access_token` (e.g., in `localStorage`) and attach it as a Header: `Authorization: Bearer <access_token>` to all subsequent API calls.

---

## ⚡ 2. Instant Quick Questions (UI Bubbles)
These endpoints handle the pre-populated questions in the UI. They bypass the AI and hit pre-optimized SQL queries directly for instant, 100% accurate responses.

### A. Fetch the Questions List
### `GET /api/chat/quick-questions`

**Request:**
```http
GET /api/chat/quick-questions
Authorization: Bearer <your_jwt_token>
```

**Response (200 OK):**
```json
[
  { "id": "q1", "question": "What is our total deposit today?" },
  { "id": "q2", "question": "What are our total loans today?" },
  { "id": "q3", "question": "What is our CD Ratio today?" },
  { "id": "q4", "question": "Compare the total deposits between branch 001 and 002." }
]
```

### B. Get an Instant Answer
### `POST /api/chat/quick`

When the user clicks a bubble, send its ID here to instantly get the Markdown-formatted answer.

**Request:**
```http
POST /api/chat/quick
Content-Type: application/json
Authorization: Bearer <your_jwt_token>

{
  "question_id": "q1"
}
```

**Response (200 OK):**
```json
{
  "response": "### Total Deposits\n\nAs of 2025-07-15, the total accumulated deposits for your authorized branches stand at **Rs. 325,842,591.30**."
}
```

---

## 🤖 3. The Main AI Chat Stream
Handles free-form conversational queries using the LangGraph AI pipeline.

### `POST /api/chat/stream`
*Note: Because AI generation takes time, this endpoint uses **Server-Sent Events (SSE)**. You cannot use a standard HTTP fetch; you must use an SSE client (like the browser's native `EventSource` or `@microsoft/fetch-event-source` in React).*

**Request:**
```http
POST /api/chat/stream
Content-Type: application/json
Authorization: Bearer <your_jwt_token>

{
  "message": "What is our CD ratio today?",
  "conversation_id": "8d4d8f55-6a27-4f0e-9a0b-4a3d3f6c9a11"
}
```
`conversation_id` is optional (UUID). Omit it to start a new conversation; send the value returned in the `done` event to continue one. Each turn is logged per user (message, response, tokens, cost in USD, models used) in `dbo.conversation_turns`.

**Response Stream (Text/Event-Stream):**
The server will leave the connection open and push events sequentially.

```text
event: tool_start
data: {"tool": "get_metric_snapshot"}

event: token
data: {"text": "### Current CD Ratio Analysis\n\nAs of July 15, the CD ratio is 102.55%."}

event: done
data: {"conversation_id": "8d4d8f55-6a27-4f0e-9a0b-4a3d3f6c9a11"}
```

### Stream Event Types:
1. `tool_start`: Emitted when the AI decides to query the database. (Useful for showing a "Thinking..." or "Querying database..." spinner in the UI).
2. `token`: Emitted when the AI outputs text. Contains the Markdown chunk in `{"text": "..."}`.
3. `chart`: Emitted if the AI successfully generates a data visualization. Contains raw SVG code in `{"svg": "<svg>...</svg>", "title": "..."}`.
4. `done`: Emitted when the AI has completely finished answering the prompt. Contains the `conversation_id` to send with the next message. Close the connection.
