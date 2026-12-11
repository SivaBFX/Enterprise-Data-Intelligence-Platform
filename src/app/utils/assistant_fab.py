"""Floating Assistant control: a fixed bottom-right pill button that toggles
an inline Genie chat popup.

Rendered from ``ui.render_header`` so the control appears on the home page and
on every multipage screen. The popup keeps its own conversation state
(``assistant_*`` session keys) separate from the full-page AI assistant.
"""

from typing import List, Optional

import pandas as pd
import streamlit as st

from utils.genie import GenieResponse, ask_genie, get_suggested_questions_for_persona

_MAX_DF_ROWS = 8
_MAX_CHIPS = 4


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


def _queue_question(question: str) -> None:
    """Record the user's question and rerun so the loading state renders as a
    typing bubble inside the chat popup (never as a spinner on the main page)."""
    question = (question or "").strip()
    if not question:
        return
    _append_message("user", question)
    st.session_state.assistant_pending_question = question
    st.rerun()


def _render_typing_bubble() -> None:
    """Three bouncing dots, styled by the theme's ``.edip-assist-typing`` rules."""
    with st.chat_message("assistant"):
        st.markdown(
            '<div class="edip-assist-typing" aria-label="Assistant is thinking">'
            "<span></span><span></span><span></span></div>",
            unsafe_allow_html=True,
        )


def _process_pending() -> None:
    """Answer the queued question. The typing bubble renders inside the drawer
    before the blocking Genie call, so the loading state stays in the chat."""
    question = st.session_state.get("assistant_pending_question")
    if not question:
        return
    _render_typing_bubble()
    try:
        response = ask_genie(
            question=question,
            conversation_id=st.session_state.get("assistant_conversation_id"),
        )
        if response.success and response.conversation_id:
            st.session_state.assistant_conversation_id = response.conversation_id
        _response_to_message(response)
    except Exception as exc:  # keep the popup usable if the call blows up
        _append_message("assistant", f"⚠️ Something went wrong: {exc}")
    st.session_state.assistant_pending_question = None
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
                    _queue_question(chip)


def _render_drawer(persona_key: Optional[str]) -> None:
    """Render the chat popup. The container's ``assistant_drawer`` key gives it
    an ``st-key-assistant_drawer`` class that the theme CSS pins to the
    bottom-right corner as a floating panel (header and input stay sticky)."""
    _ensure_welcome(persona_key)

    with st.container(key="assistant_drawer"):
        title_col, new_col, close_col = st.columns([4.2, 1.15, 0.8])
        with title_col:
            st.markdown("**✦ Property Intelligence Assistant**")
        with new_col:
            if st.button("New topic", key="assistant_drawer_new_topic", width="stretch"):
                st.session_state.assistant_conversation_id = None
                st.session_state.assistant_messages = []
                st.session_state.assistant_pending_question = None
                st.rerun()
        with close_col:
            if st.button("✕", key="assistant_drawer_close", width="stretch"):
                st.session_state.assistant_open = False
                st.rerun()

        for message_index, message in enumerate(st.session_state.assistant_messages):
            _render_message(message, message_index)

        # In-chat loading state: renders the typing bubble inside the popup and
        # runs the blocking Genie call there (replaces the old st.spinner that
        # appeared on the main page).
        _process_pending()

        question = st.chat_input("Ask about the portfolio…", key="assistant_chat_input")
        if question:
            _queue_question(question)


def render_assistant_fab(persona_key: Optional[str] = None) -> None:
    """Render the floating Assistant pill, its badge, and (when open) the chat drawer."""
    st.session_state.setdefault("assistant_open", False)
    st.session_state.setdefault("assistant_messages", [])
    st.session_state.setdefault("assistant_conversation_id", None)
    st.session_state.setdefault("assistant_pending_question", None)

    if st.session_state.assistant_open:
        _render_drawer(persona_key)

    if st.button(
        "AI Assistant",
        icon=":material/close:" if st.session_state.assistant_open else ":material/auto_awesome:",
        key="assistant_fab",
        type="primary",
        width="content",
    ):
        st.session_state.assistant_open = not st.session_state.assistant_open
        st.rerun()
