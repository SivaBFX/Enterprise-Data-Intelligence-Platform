"""AI Business Assistant enterprise conversational intelligence page.

Provides interactive natural-language question answering via Databricks AI/BI Genie
and deterministic specialist decision-support agents with traceable SQL.
"""

import html
from typing import Optional

import streamlit as st

from utils.agents import (
    AGENT_SPEC_MAP,
    AgentResult,
    get_authorized_agents,
    run_agent_analysis,
)
from utils.authorization import AuthorizationContext, require_authorized_page
from utils.genie import (
    GenieResponse,
    ask_genie,
    get_genie_space_info,
    get_question_groups_for_personas,
    is_genie_configured,
    render_genie_response,
)
from utils.ui import (
    apply_theme,
    chart_card,
    render_empty_state,
    render_header,
    render_insight_card,
    render_page_header,
    render_section_header,
    status_badge_html,
)

st.set_page_config(
    page_title="AI Business Assistant · Enterprise SaaS",
    page_icon=":material/auto_awesome:",
    layout="wide",
)


def _render_genie_chat_tab(auth_ctx: AuthorizationContext) -> None:
    """Render Databricks AI/BI Genie interactive chat workspace."""
    space_info = get_genie_space_info()
    status_tone = "success" if space_info.get("configured") else "warning"

    render_section_header(
        title="Conversational Business Intelligence",
        subtitle="Ask complex property, financial, and operational questions in plain English.",
        badge="Databricks AI/BI Genie",
        badge_tone=status_tone,
    )

    persona_keys = [p.key for p in auth_ctx.authorized_personas]
    question_groups = get_question_groups_for_personas(persona_keys)

    with st.container(border=True):
        st.markdown(
            '<div style="font-size:0.88rem;color:#202B38;font-weight:650;margin-bottom:6px;">'
            'Suggested Role-Tailored Questions</div>',
            unsafe_allow_html=True,
        )
        tabs = st.tabs(list(question_groups.keys()))
        for tab, (group_name, questions) in zip(tabs, question_groups.items()):
            with tab:
                cols = st.columns(len(questions))
                for col, q in zip(cols, questions):
                    with col:
                        if st.button(q, key=f"genie_btn_{abs(hash(q))}", use_container_width=True):
                            st.session_state["genie_ws_active_q"] = q

        active_q = st.session_state.pop("genie_ws_active_q", None)

        input_col, ask_col, clear_col = st.columns([4.8, 1.2, 1.0])
        with input_col:
            user_question = st.text_input(
                "Ask a question about your portfolio",
                value=active_q or "",
                placeholder='e.g., "Which 10 properties have the lowest NOI and highest expense ratio?"',
                label_visibility="collapsed",
            )
        with ask_col:
            ask_pressed = st.button("Ask Genie", type="primary", use_container_width=True)
        with clear_col:
            if st.button("New Topic", key="assistant_clear_topic_btn", use_container_width=True):
                st.session_state["genie_ws_conversation_id"] = None
                st.session_state["genie_ws_history"] = []
                st.session_state["genie_ws_active_q"] = None
                st.rerun()

        st.caption(
            "Suggested prompts are filtered to your authorized persona(s). "
            "Databricks Genie conversations query the shared Genie Space under workspace Genie Space permissions."
        )

    query_to_run = user_question if ask_pressed and user_question.strip() else active_q

    if query_to_run:
        with st.spinner("Consulting Databricks Genie and generating verifiable SQL..."):
            response = ask_genie(
                question=query_to_run,
                conversation_id=st.session_state.get("genie_ws_conversation_id"),
            )
        history = st.session_state.setdefault("genie_ws_history", [])
        history.append(response)
        if response.success and response.conversation_id:
            st.session_state["genie_ws_conversation_id"] = response.conversation_id

    history = st.session_state.get("genie_ws_history", [])
    if history:
        for idx, resp in enumerate(reversed(history)):
            with st.container(border=True):
                st.markdown(
                    f'<div style="display:flex;align-items:center;gap:10px;margin-bottom:12px;padding-bottom:10px;border-bottom:1px solid #E2E8F0;">'
                    f'<div style="width:28px;height:28px;border-radius:999px;background:#172B4D;color:#ffffff;display:flex;align-items:center;justify-content:center;font-size:0.75rem;font-weight:700;flex-shrink:0;">Q</div>'
                    f'<div style="font-size:0.95rem;font-weight:700;color:#172B4D;line-height:1.35;">{html.escape(resp.question)}</div>'
                    f'</div>',
                    unsafe_allow_html=True,
                )
                render_genie_response(resp, key_prefix=f"ws_genie_{idx}")
    else:
        render_empty_state(
            "Conversational Workspace Ready",
            "Ask any question above or select a suggested prompt to query the Unity Catalog Gold layer with Genie.",
            tone="neutral",
        )


def _render_specialist_agents_tab(auth_ctx: AuthorizationContext) -> None:
    """Render deterministic Gold-data decision support specialist agents for authorized roles."""
    authorized_specs = get_authorized_agents(auth_ctx.allowed_agents)
    render_section_header(
        title="Deterministic Decision-Support Specialists",
        subtitle="Auditable Gold-table analysis executed via your user OBO permissions.",
        badge=f"{len(authorized_specs)} Authorized Analyst{'s' if len(authorized_specs) != 1 else ''}",
        badge_tone="info",
    )

    if not authorized_specs:
        render_empty_state(
            "No Authorized Specialist Agents",
            "Your current Databricks group membership has no mapped specialist analysts.",
            tone="warning",
        )
        return

    allowed_keys = [s.key for s in authorized_specs]
    selected_key = st.session_state.get("selected_agent_key", allowed_keys[0])
    if selected_key not in allowed_keys:
        selected_key = allowed_keys[0]
        st.session_state["selected_agent_key"] = selected_key

    agent_cols = st.columns(len(authorized_specs))
    for col, spec in zip(agent_cols, authorized_specs):
        is_active = selected_key == spec.key
        with col:
            with st.container(border=True):
                st.markdown(
                    f'<div style="font-weight:700;font-size:0.92rem;color:#172B4D;margin-bottom:4px;">{html.escape(spec.name)}</div>'
                    f'<div style="margin-bottom:6px;">{status_badge_html("Authorized Specialist", tone="info")}</div>'
                    f'<div style="font-size:0.77rem;color:#64748B;min-height:48px;line-height:1.35;">{html.escape(spec.role)}</div>',
                    unsafe_allow_html=True,
                )
                if st.button(
                    "Selected" if is_active else f"Consult {spec.name.split()[0]}",
                    key=f"agent_sel_{spec.key}",
                    type="primary" if is_active else "secondary",
                    use_container_width=True,
                ):
                    st.session_state["selected_agent_key"] = spec.key
                    st.rerun()

    spec = AGENT_SPEC_MAP[selected_key]

    with st.container(border=True):
        st.markdown(
            f'<div style="font-size:1.1rem;font-weight:700;color:#172B4D;margin-bottom:4px;">'
            f'Diagnostic Workspace: {html.escape(spec.name)}</div>'
            f'<div style="font-size:0.8rem;color:#64748B;margin-bottom:12px;">{html.escape(spec.role)}</div>',
            unsafe_allow_html=True,
        )
        sample_q = st.selectbox("Select Diagnostic Question", spec.sample_questions)
        if st.button(f"Execute Analysis via {spec.name}", type="primary"):
            with st.spinner("Executing deterministic SQL against authorized Unity Catalog Gold views..."):
                res = run_agent_analysis(
                    spec.key,
                    sample_q,
                    access_token=auth_ctx.identity.access_token,
                    allowed_tables=auth_ctx.allowed_tables,
                )
            st.success(res.summary)
            if res.findings:
                for f in res.findings:
                    st.markdown(f"- {f}")
            if res.evidence_df is not None and not res.evidence_df.empty:
                st.dataframe(res.evidence_df, use_container_width=True, hide_index=True)
            if res.trace_sql:
                st.code(res.trace_sql, language="sql")


def main() -> None:
    """Render the AI Business Assistant enterprise page."""
    apply_theme()
    auth_ctx = require_authorized_page(
        "pages/07_AI_Business_Assistant.py", "AI Business Assistant"
    )
    render_header(
        "AI Business Assistant",
        user_name=auth_ctx.identity.display_name,
        user_role=auth_ctx.active_persona.full_title if auth_ctx.active_persona else None,
        user_initials=auth_ctx.identity.initials,
        allowed_pages=auth_ctx.allowed_pages,
    )

    render_page_header(
        title="AI Business Assistant",
        description="Conversational analytics and specialized decision support powered by Databricks Genie and Unity Catalog.",
        domain_label="Analytics & AI",
        reporting_period=auth_ctx.active_persona.full_title if auth_ctx.active_persona else "Enterprise Assistant",
        status_text="Genie Configured" if is_genie_configured() else "Check Configuration",
        status_tone="success" if is_genie_configured() else "warning",
    )

    t1, t2 = st.tabs(["Databricks Genie Assistant", "Specialist Decision Agents"])
    with t1:
        _render_genie_chat_tab(auth_ctx)
    with t2:
        _render_specialist_agents_tab(auth_ctx)


if __name__ == "__main__":
    main()

