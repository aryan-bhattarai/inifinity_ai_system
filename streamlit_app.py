"""Streamlit demo page: a small frontend that talks to the INFINITY API like any real client.

Entry-point script run by Streamlit (re-executed top to bottom on every interaction). The sidebar has
a sign-in form (client id, username, password); after sign-in the page offers the ready-made
questions, a chat box that streams the answer from ``POST /api/chat/stream`` and the user's previous
chats. It never touches the database, the LLM or the Guard itself: everything goes through the API,
so login, tokens, tenant and branch isolation behave exactly as for the real frontend. It is demo
tooling that will be replaced.

Needs the API to be running (``run_api.bat``); the address comes from ``INFINITY_API_URL`` (default
``http://localhost:8090``). Chat questions also need the LLM Guard (see ``/readyz``); until it is
reachable the API refuses every chat question, and the page says so.

Depends on:
    - ``scripts.demo_api_client``: ``DemoApiClient`` (login, renewal, calls, stream parsing).
    - ``streamlit``: UI.

Used by:
    - ``run_streamlit.bat`` and ``scripts/run_streamlit.sh`` start it with ``streamlit run``.
"""

import os
from uuid import uuid4

import streamlit as st

from scripts.demo_api_client import (
    DEFAULT_BASE_URL,
    ApiError,
    DemoApiClient,
    SessionExpiredError,
)

API_URL = os.environ.get("INFINITY_API_URL", DEFAULT_BASE_URL)
DEFAULT_CLIENT_ID = "demo"
HISTORY_PAGE_SIZE = 15
CHART_HEIGHT = 550

st.set_page_config(page_title="INFINITY demo", page_icon="💬", layout="wide")
st.title("INFINITY AI demo")

if "client" not in st.session_state:
    st.session_state.client = DemoApiClient(API_URL)
    st.session_state.messages = []
    st.session_state.conversation_id = str(uuid4())

client: DemoApiClient = st.session_state.client


def start_new_chat() -> None:
    """Begins a fresh conversation."""
    st.session_state.conversation_id = str(uuid4())
    st.session_state.messages = []


def open_past_chat(conversation_id: str) -> None:
    """Loads a stored conversation and continues it under the same id."""
    messages = []
    for turn in client.conversation_turns(conversation_id):
        messages.append({"role": "user", "content": turn["user_message"]})
        messages.append({"role": "assistant", "content": turn["assistant_response"]})
    st.session_state.messages = messages
    st.session_state.conversation_id = conversation_id


def sign_out() -> None:
    """Ends the session and clears the page."""
    client.logout()
    start_new_chat()


def render_message(message: dict) -> None:
    """Shows one stored chat message (text or chart)."""
    with st.chat_message(message["role"]):
        if message.get("svg"):
            st.components.v1.html(message["svg"], height=CHART_HEIGHT)
        else:
            st.write(message["content"])


def render_sign_in() -> None:
    """The sign-in form."""
    with st.form("login"):
        client_id = st.text_input("Client id", value=DEFAULT_CLIENT_ID)
        username = st.text_input("Username", placeholder="0001")
        password = st.text_input("Password", type="password")
        if st.form_submit_button("Sign in", use_container_width=True):
            try:
                client.login(client_id.strip(), username.strip(), password)
                start_new_chat()
                st.rerun()
            except ApiError as exc:
                st.error(f"Could not sign in: {exc.detail}")
            except Exception as exc:
                st.error(f"Cannot reach the API at {API_URL}: {exc}")


def render_status() -> None:
    """One line about the API and the Guard, so a refused chat is not a mystery."""
    report = client.readiness()
    if not report:
        st.error(f"API not reachable at {API_URL}. Start it with run_api.bat.")
    elif not report.get("chat_available"):
        st.warning(
            "Chat is unavailable: the LLM Guard is not reachable, so every chat question "
            "is refused (by design). Ready-made questions and history still work."
        )
    else:
        st.success("API and LLM Guard are up.")


def render_user_panel() -> None:
    """Who is signed in, the sign-out button and the previous chats."""
    profile = client.profile
    st.success(f"Signed in as {profile['full_name']}")
    scope = profile["scope"]
    branches = "every branch" if scope == "ALL" else ", ".join(profile["allowed_branches"])
    st.caption(f"Client {profile['client_id']} · user {profile['user_id']} · sees {branches}")
    st.button("Sign out", on_click=sign_out, use_container_width=True)
    st.markdown("---")
    st.header("💬 Your chats")
    st.button("➕ New chat", on_click=start_new_chat, use_container_width=True)
    try:
        items = client.conversations(HISTORY_PAGE_SIZE)
    except SessionExpiredError:
        return
    except ApiError as exc:
        st.warning(f"Could not load previous chats: {exc.detail}")
        return
    if not items:
        st.caption("No previous chats yet.")
    for item in items:
        is_current = item["conversation_id"] == st.session_state.conversation_id
        st.button(
            f"{'▶ ' if is_current else ''}{item['title']}",
            key=f"chat_{item['conversation_id']}",
            help=f"{item['turn_count']} message(s)",
            on_click=open_past_chat,
            args=(item["conversation_id"],),
            use_container_width=True,
        )


def render_quick_questions() -> None:
    """Buttons for the ready-made questions; the answer is added to the chat."""
    try:
        questions = client.quick_questions()
    except ApiError as exc:
        st.warning(f"Could not load the ready-made questions: {exc.detail}")
        return
    st.caption("Ready-made questions (no AI, no Guard needed)")
    columns = st.columns(len(questions) or 1)
    for column, question in zip(columns, questions):
        if column.button(question["question"], key=f"quick_{question['id']}"):
            try:
                answer = client.quick_answer(question["id"])
            except ApiError as exc:
                answer = f"Error: {exc.detail}"
            st.session_state.messages.append({"role": "user", "content": question["question"]})
            st.session_state.messages.append({"role": "assistant", "content": answer})
            st.rerun()


def stream_answer(prompt: str) -> None:
    """Sends a chat question and shows the answer as it arrives."""
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.write(prompt)
    text_parts: list[str] = []
    failed = False
    with st.chat_message("assistant"):
        placeholder = st.empty()
        try:
            for event in client.stream_chat(prompt, st.session_state.conversation_id):
                if event.name == "token":
                    text_parts.append(event.data.get("text", ""))
                    placeholder.write("\n\n".join(text_parts))
                elif event.name == "chart":
                    svg = event.data.get("svg", "")
                    st.components.v1.html(svg, height=CHART_HEIGHT)
                    st.session_state.messages.append(
                        {"role": "assistant", "content": "", "svg": svg}
                    )
                elif event.name == "tool_start":
                    st.caption(f"⚙️ Running {event.data.get('tool', 'query')} ...")
                elif event.name == "error":
                    failed = True
                    st.error(event.data.get("detail", "The request failed."))
        except SessionExpiredError:
            failed = True
            st.error("Your session ended. Please sign in again.")
        except ApiError as exc:
            failed = True
            st.error(f"{exc.status}: {exc.detail}")
        except Exception as exc:
            failed = True
            st.error(f"Cannot reach the API: {exc}")
    if text_parts:
        st.session_state.messages.append({"role": "assistant", "content": "\n\n".join(text_parts)})
    if not failed:
        st.rerun()  # refreshes the sidebar list of chats


with st.sidebar:
    st.header("🔑 Sign in")
    if client.is_logged_in:
        render_user_panel()
    else:
        render_sign_in()

render_status()

if not client.is_logged_in:
    st.info("Sign in on the left. Demo logins: see data/START_HERE.local.md.")
    st.stop()

render_quick_questions()
for message in st.session_state.messages:
    render_message(message)

if prompt := st.chat_input("Ask a question about the cooperative's finances..."):
    stream_answer(prompt)
