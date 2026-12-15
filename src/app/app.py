"""Executive Portfolio AI Studio dashboard."""

import html
from typing import Collection, Optional

import streamlit as st

from utils.authorization import (
    AuthorizationContext,
    render_access_denied_panel,
    resolve_authorization,
)
from utils.database import sanitize_sql_error
from utils.genie import (
    GenieResponse,
    ask_genie,
    get_suggested_questions_for_persona,
    render_genie_response,
)
from utils.persona_views import (
    _stash_persona_handoff,
    prepare_persona_decision_state,
    render_persona_dashboard,
)
from utils.ui import (
    apply_theme,
    render_header,
    render_page_header,
    render_section_header,
)

st.set_page_config(
    page_title="Executive Overview · Property Intelligence",
    page_icon=":material/dashboard:",
    layout="wide",
)

# Static (non-scrolling) data tables: size st.dataframe to its content instead
# of clipping it to a fixed preview height with an inner scrollbar. Wrapping
# st.dataframe here in the main script covers every call site — in classic
# multipage apps the main script runs before the selected page's script, and
# the patch is on the shared streamlit module.
_original_st_dataframe = st.dataframe


def _static_st_dataframe(data=None, *args, **kwargs):
    if kwargs.get("height") is None:
        try:
            # A pandas Styler has no __len__; its .data holds the DataFrame.
            n_rows = int(len(getattr(data, "data", data)))
        except TypeError:
            n_rows = 0
        # Glide-grid rows are 35px with a ~38px header; +2px so the last row
        # is never clipped (a clipped row would still scroll).
        kwargs["height"] = 38 + 35 * n_rows + 2
    return _original_st_dataframe(data, *args, **kwargs)


st.dataframe = _static_st_dataframe


# Static charts with tooltips: Streamlit calls Altair's .interactive() on every
# built-in chart, which adds a scale-bound interval selection — that is what
# makes charts zoom on wheel and pan on drag. Hover tooltips come from a
# separate mousemove point selection (plus Vega's tooltip), so making
# .interactive() a no-op removes only the zoom/pan, not the tooltips. Run in
# the main script: classic multipage apps run it before any page builds a
# chart, and the patch is on the shared altair classes.
import altair as alt

for _altair_cls in (
    getattr(alt, name, None)
    for name in (
        "Chart",
        "LayerChart",
        "FacetChart",
        "ConcatChart",
        "HConcatChart",
        "VConcatChart",
        "RepeatChart",
    )
):
    if _altair_cls is not None and "interactive" in _altair_cls.__dict__:
        _altair_cls.interactive = lambda self, *args, **kwargs: self


def _render_authorized_hero_and_personas(
    auth_ctx: AuthorizationContext,
    decision_count: Optional[int] = None,
) -> str:
    """Render the decision-first persona workspace header and authorized perspective switcher."""
    active_persona = auth_ctx.active_persona
    authorized = auth_ctx.authorized_personas
    active_role = active_persona.display_name if active_persona else "Restricted"

    if active_persona is None:
        headline = "Access Restricted"
    elif decision_count is not None:
        headline = (
            f"{decision_count} decision{'s' if decision_count != 1 else ''} need you today"
            if decision_count > 0
            else f"{active_persona.full_title} metrics within baseline"
        )
    else:
        headline = f"{active_persona.full_title} Command Center"

    render_page_header(
        title=headline,
        description=(
            active_persona.description
            if active_persona
            else "No authorized persona groups resolved."
        ),
        domain_label=(
            f"Persona · {active_persona.full_title}"
            if active_persona
            else "Portfolio · Restricted"
        ),
        status_text=(
            f"Signed in as {auth_ctx.identity.display_name}" if active_persona else None
        ),
        status_tone="success",
    )
    if auth_ctx.tamper_detected:
        st.caption("Notice: Requested persona is not in your authorized Databricks groups; restored an authorized view.")

    if len(authorized) > 1:
        render_section_header(
            title="Switch Perspective",
            subtitle="Views bound to your authorized Databricks groups",
            compact=True,
        )
        p_cols = st.columns(len(authorized))
        for col, persona in zip(p_cols, authorized):
            with col:
                is_selected = active_persona is not None and active_persona.key == persona.key
                role_slug = persona.display_name.lower().replace(" ", "_").replace("&", "and")
                if st.button(
                    persona.display_name,
                    icon=persona.icon,
                    key=f"persona_btn_{role_slug}",
                    type="primary" if is_selected else "secondary",
                    width="stretch",
                ):
                    if active_persona is None or active_persona.key != persona.key:
                        st.session_state.pop("genie_last_response", None)
                        st.session_state.pop("genie_conversation_id", None)
                        st.session_state.pop("genie_home_pending", None)
                        st.session_state.pop("genie_question_input", None)
                    st.session_state["ai_active_persona"] = persona.display_name
                    st.rerun()
    elif len(authorized) == 1:
        st.caption("Authorized perspective · bound to your Databricks group")
        single = authorized[0]
        st.markdown(
            f'<div class="ai-persona-mint-token" style="margin-top:4px;">'
            f'<span>{single.icon}</span><span>{html.escape(single.full_title)}</span>'
            f'<span style="opacity:0.75;font-weight:500;">({html.escape(single.group_name)})</span>'
            f'</div>',
            unsafe_allow_html=True,
        )

    return active_role


def render_genie_bar(
    persona_key: Optional[str] = None,
    persona_title: Optional[str] = None,
    allowed_pages: Optional[Collection[str]] = None,
) -> None:
    """Render the sleek AI Studio Genie search bar and persona-tailored suggested questions."""
    st.session_state.setdefault("genie_question_input", "")
    st.session_state.setdefault("genie_last_response", None)
    st.session_state.setdefault("genie_conversation_id", None)
    st.session_state.setdefault("genie_home_pending", None)

    triggered_question: Optional[str] = st.session_state.pop("genie_home_pending", None)
    suggested = get_suggested_questions_for_persona(persona_key)
    scope_subject = persona_title or "Portfolio"

    with st.container(border=True):
        input_col, ask_col, clear_col, full_col = st.columns([4.4, 1.25, 1.05, 1.3])
        with input_col:
            question_text = st.text_input(
                "Ask a business question",
                key="genie_question_input",
                placeholder=f'✦ Ask Genie ({scope_subject}), e.g. "{suggested[0]}"',
                label_visibility="collapsed",
            )
        with ask_col:
            if st.button("✦ Ask Genie", type="primary", width="stretch"):
                triggered_question = question_text
        with clear_col:
            if st.button("↻ New Topic", key="home_clear_topic_btn", width="stretch"):
                st.session_state["genie_conversation_id"] = None
                st.session_state["genie_last_response"] = None
                st.session_state["genie_question_input"] = ""
                st.rerun()
        with full_col:
            assistant_path = "pages/07_AI_Business_Assistant.py"
            if allowed_pages and assistant_path in allowed_pages:
                # Raw anchor styled as a secondary button so it aligns exactly
                # with the st.button controls in this row (page_link CSS is not
                # reliable across Streamlit versions).
                st.markdown(
                    '<a class="ai-action-link" href="AI_Business_Assistant" target="_self">'
                    "Full AI Assistant →</a>",
                    unsafe_allow_html=True,
                )

        sq_label_col, sq_1, sq_2, sq_3, sq_4 = st.columns([1.3, 1.85, 1.85, 1.95, 1.95])
        with sq_label_col:
            st.markdown(
                '<div class="ai-micro-label" style="line-height:26px;">Suggested Questions</div>',
                unsafe_allow_html=True,
            )
        with sq_1:
            if st.button(suggested[0], key="genie_suggest_0", width="stretch"):
                triggered_question = suggested[0]
        with sq_2:
            if st.button(suggested[1], key="genie_suggest_1", width="stretch"):
                triggered_question = suggested[1]
        with sq_3:
            if st.button(suggested[2], key="genie_suggest_2", width="stretch"):
                triggered_question = suggested[2]
        with sq_4:
            if st.button(suggested[3], key="genie_suggest_3", width="stretch"):
                triggered_question = suggested[3]

        st.caption(
            "Suggested prompts are tailored to your active persona; Genie conversations query the shared Intelligence Space according to workspace Genie Space permissions."
        )

        if triggered_question is not None:
            with st.spinner("Consulting Databricks Genie..."):
                response = ask_genie(
                    question=triggered_question,
                    conversation_id=st.session_state.get("genie_conversation_id"),
                )
            st.session_state["genie_last_response"] = response
            if response.success and response.conversation_id:
                st.session_state["genie_conversation_id"] = response.conversation_id

        last_resp: Optional[GenieResponse] = st.session_state.get("genie_last_response")
        if last_resp is not None:
            st.divider()
            clicked_followup = render_genie_response(
                last_resp,
                key_prefix="home_genie",
                show_followups=True,
            )
            if clicked_followup:
                st.session_state["genie_home_pending"] = clicked_followup
                st.rerun()


def main() -> None:
    """Render the role-authorized Property Intelligence AI Studio dashboard."""
    apply_theme()
    auth_ctx = resolve_authorization()
    active_persona = auth_ctx.active_persona
    render_header(
        active_page=(
            f"{active_persona.full_title}"
            if active_persona
            else "Executive Overview"
        ),
        active_section="Executive Overview",
        user_name=auth_ctx.identity.display_name,
        user_role=(active_persona.full_title if active_persona else "Access Restricted"),
        user_initials=auth_ctx.identity.initials,
        allowed_pages=auth_ctx.allowed_pages,
        auth_ctx=auth_ctx,
    )

    if not auth_ctx.is_authorized or active_persona is None:
        render_access_denied_panel(auth_ctx)
        st.stop()

    try:
        persona_state = prepare_persona_decision_state(auth_ctx)
        _render_authorized_hero_and_personas(
            auth_ctx,
            decision_count=persona_state.get("actionable_count"),
        )
        render_genie_bar(
            persona_key=active_persona.key,
            persona_title=active_persona.full_title,
            allowed_pages=auth_ctx.allowed_pages,
        )
        _stash_persona_handoff(auth_ctx, persona_state)
        try:
            render_persona_dashboard(auth_ctx)
        finally:
            st.session_state.pop("_persona_view_handoff", None)

    except Exception as exc:
        render_page_header(
            title="Executive Portfolio Overview",
            description="Residential property intelligence command center.",
            domain_label="Portfolio",
            status_text="Connection Issue",
            status_tone="danger",
        )
        st.error(sanitize_sql_error(exc))
        if "SQL Warehouse resource is not configured" in str(exc) or "DATABRICKS_WAREHOUSE_ID" in str(exc):
            st.info(
                "**Running on Localhost?**\n\n"
                "To connect this app to your Databricks workspace from localhost:\n\n"
                "1. Copy `src/app/.streamlit/secrets.toml.example` to `src/app/.streamlit/secrets.toml` (or `.streamlit/secrets.toml`).\n"
                "2. Add your Databricks workspace credentials:\n"
                "   - `DATABRICKS_HOST = \"https://<your-workspace>.cloud.databricks.com\"`\n"
                "   - `DATABRICKS_TOKEN = \"dapi...\"` (from User Settings → Developer → Access Tokens)\n"
                "   - `DATABRICKS_WAREHOUSE_ID = \"...\"` (from Compute → SQL Warehouses)\n"
                "3. Click **Refresh** in the top navigation bar."
            )


if __name__ == "__main__":
    main()
