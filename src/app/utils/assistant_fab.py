"""Floating Assistant control: a fixed bottom-right pill button (with a
pending-decisions badge) that toggles an inline Genie chat drawer.

Rendered from ``ui.render_header`` so the control appears on the home page and
on every multipage screen. The drawer keeps its own conversation state
(``assistant_*`` session keys) separate from the full-page AI assistant.
"""

import html
from typing import List, Optional

import pandas as pd
import streamlit as st

from utils.genie import GenieResponse, ask_genie, get_suggested_questions_for_persona

_MAX_DF_ROWS = 8
_MAX_CHIPS = 4


def _pending_decision_count() -> int:
    """Count approval records still awaiting a decision (badge shows this)."""
    try:
        from utils.approval_store import load_requests

        records = load_requests()
        return sum(
            1
            for record in records
            if str(record.get("status") or "").strip().lower() == "pending"
        )
    except Exception:
        return 0


def _append_message(role: str, text: str, dataframe=None, chips: Optional[List[str]] = None) -> None:
    st.session_state.assistant_messages.append(
        {"role": role, "text": text, "df": dataframe, "chips": chips or []}
    )


def _response_to_message(response: GenieResponse) -> None:
    """Convert a GenieResponse into a compact drawer message."""
    if not response.success:
        _append_message(
            "assistant",
            f"⚠️ {response.error_message or 'Genie could not complete this request.'}",
        )
        return

    parts: List[str] = []
    if response.text_answers:
        parts.extend(response.text_answers)
    elif response.sql_description:
        parts.append(response.sql_description)
    if not parts:
        parts.append("Genie returned no textual answer for that question.")
    _append_message(
        "assistant",
        "\n\n".join(parts),
        dataframe=response.dataframe if response.dataframe is not None and not response.dataframe.empty else None,
        chips=response.suggested_questions[:_MAX_CHIPS],
    )


def _ask(question: str, persona_key: Optional[str]) -> None:
    question = (question or "").strip()
    if not question:
        return
    _append_message("user", question)
    with st.spinner("Consulting Databricks Genie..."):
        response = ask_genie(
            question=question,
            conversation_id=st.session_state.get("assistant_conversation_id"),
        )
    if response.success and response.conversation_id:
        st.session_state.assistant_conversation_id = response.conversation_id
    _response_to_message(response)
    st.rerun()


def _ensure_welcome(persona_key: Optional[str]) -> None:
    if st.session_state.assistant_messages:
        return
    suggestions = get_suggested_questions_for_persona(persona_key)[:_MAX_CHIPS]
    _append_message(
        "assistant",
        "Hi! I'm the Property Intelligence assistant, powered by Databricks Genie. "
        "Ask me anything about the portfolio, or start with a suggestion below.",
        chips=suggestions,
    )


def _render_message(message: dict, index: int) -> None:
    with st.chat_message(message["role"]):
        if message.get("text"):
            st.markdown(message["text"])
        dataframe = message.get("df")
        if isinstance(dataframe, pd.DataFrame) and not dataframe.empty:
            st.dataframe(dataframe.head(_MAX_DF_ROWS), hide_index=True)
        chips = message.get("chips") or []
        if chips:
            for chip_index, chip in enumerate(chips):
                if st.button(
                    chip,
                    key=f"assistant_chip_{index}_{chip_index}",
                    width="stretch",
                ):
                    st.session_state.assistant_pending_question = chip
                    st.rerun()


def _render_drawer(persona_key: Optional[str]) -> None:
    """Render the chat popup. The container's ``assistant_drawer`` key gives it
    an ``st-key-assistant_drawer`` class that the theme CSS pins to the
    bottom-right corner as a floating panel (header and input stay sticky)."""
    _ensure_welcome(persona_key)

    pending_question = st.session_state.pop("assistant_pending_question", None)
    if pending_question:
        _ask(pending_question, persona_key)

    with st.container(key="assistant_drawer"):
        title_col, new_col, close_col = st.columns([4.2, 1.15, 0.8])
        with title_col:
            st.markdown("**✦ Property Intelligence Assistant**")
        with new_col:
            if st.button("New topic", key="assistant_drawer_new_topic", width="stretch"):
                st.session_state.assistant_conversation_id = None
                st.session_state.assistant_messages = []
                st.rerun()
        with close_col:
            if st.button("✕", key="assistant_drawer_close", width="stretch"):
                st.session_state.assistant_open = False
                st.rerun()

        for message_index, message in enumerate(st.session_state.assistant_messages):
            _render_message(message, message_index)

        question = st.chat_input("Ask about the portfolio…", key="assistant_chat_input")
        if question:
            _ask(question, persona_key)


def render_assistant_fab(persona_key: Optional[str] = None) -> None:
    """Render the floating Assistant pill, its badge, and (when open) the chat drawer."""
    st.session_state.setdefault("assistant_open", False)
    st.session_state.setdefault("assistant_messages", [])
    st.session_state.setdefault("assistant_conversation_id", None)
    st.session_state.setdefault("assistant_pending_question", None)

    if st.session_state.assistant_open:
        _render_drawer(persona_key)

    if st.button(
        "Assistant",
        icon=":material/close:" if st.session_state.assistant_open else ":material/chat_bubble:",
        key="assistant_fab",
    ):
        st.session_state.assistant_open = not st.session_state.assistant_open
        st.rerun()

    pending = _pending_decision_count()
    if pending > 0:
        badge_label = "99+" if pending > 99 else str(pending)
        st.markdown(
            f'<span class="edip-assist-badge">{html.escape(badge_label)}</span>',
            unsafe_allow_html=True,
        )
