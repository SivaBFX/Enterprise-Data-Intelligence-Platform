"""Property Intelligence Data Pipeline status helpers.

Reads Lakeflow Job run history for the daily medallion pipeline that
refreshes the Gold tables. Status is fetched with the app's service
principal (not OBO): job run state is platform metadata, not
user-scoped data, so every viewer sees the same pipeline status.
"""

import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import streamlit as st

try:  # zoneinfo is stdlib on Python 3.9+; guard for odd runtimes
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment]

_PIPELINE_JOB_ID_ENV = "PIPELINE_JOB_ID"
_DEFAULT_JOB_ID = "826479512311400"
_DISPLAY_TZ = "Asia/Calcutta"
_MAX_RECENT_RUNS = 8

_RESULT_LABELS = {
    "SUCCESS": "✅",
    "ERROR": "❌",
    "FAILED": "❌",
    "TIMEDOUT": "⏱️",
    "CANCELED": "🚫",
    "BLOCKED": "⛔",
    "UPSTREAM_FAILED": "⬆️",
}


def _resolve_job_id() -> int:
    raw = (os.getenv(_PIPELINE_JOB_ID_ENV) or _DEFAULT_JOB_ID).strip()
    try:
        return int(raw)
    except ValueError:
        return int(_DEFAULT_JOB_ID)


def format_duration(duration_ms: Optional[int]) -> str:
    """Format a millisecond duration as a compact human string."""
    if not duration_ms or duration_ms <= 0:
        return "—"
    total_seconds = int(duration_ms // 1000)
    minutes, seconds = divmod(total_seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h {minutes}m {seconds}s"
    if minutes:
        return f"{minutes}m {seconds}s"
    return f"{seconds}s"


def format_run_time(epoch_ms: Optional[int]) -> str:
    """Format an epoch-millisecond timestamp in the pipeline's timezone."""
    if not epoch_ms:
        return "—"
    try:
        tz = ZoneInfo(_DISPLAY_TZ) if ZoneInfo else timezone.utc
        moment = datetime.fromtimestamp(epoch_ms / 1000, tz=tz)
        stamp = moment.strftime("%d %b %Y, %H:%M")
        suffix = " IST" if ZoneInfo else " UTC"
        return f"{stamp} {suffix}".strip()
    except Exception:
        return "—"


def _job_url(host: Optional[str], job_id: int) -> str:
    base = (host or "https://databricks.com").rstrip("/")
    return f"{base}#job/{job_id}"


def _trigger_label(trigger: Any) -> str:
    if trigger is None:
        return "—"
    name = getattr(trigger, "name", None)
    return str(name) if name else str(trigger)


def _enum_str(value: Any) -> str:
    """SDK enums stringify as 'RUNRESULTSTATE.SUCCESS'; unwrap to 'SUCCESS'."""
    if value is None:
        return ""
    raw = getattr(value, "value", None)
    return str(raw if raw is not None else value).upper()


def _duration_ms(obj: Any) -> Optional[int]:
    """Best-effort duration: run_duration, then execution_duration, then
    end_time - start_time (list payloads sometimes omit all of them)."""
    for attr in ("run_duration", "execution_duration"):
        value = getattr(obj, attr, None)
        if value and value > 0:
            return value
    end_ms = getattr(obj, "end_time", None) or 0
    start_ms = getattr(obj, "start_time", None) or 0
    if end_ms > start_ms > 0:
        return end_ms - start_ms
    return None


def _run_payload(run: Any) -> Dict[str, Any]:
    state = getattr(run, "state", None)
    result_state = getattr(state, "result_state", None) if state else None
    life_cycle = getattr(state, "life_cycle_state", None) if state else None
    result = _enum_str(result_state) or _enum_str(life_cycle) or "UNKNOWN"
    icon = _RESULT_LABELS.get(result, "•")
    run_id = getattr(run, "run_id", None)
    start_ms = getattr(run, "start_time", None) or 0
    return {
        "run_id": str(run_id) if run_id else "—",
        "run_page_url": getattr(run, "run_page_url", "") or "",
        "result": result,
        "icon": icon,
        "life_cycle": _enum_str(life_cycle),
        "start_ms": start_ms,
        "start_label": format_run_time(start_ms),
        "duration_label": format_duration(_duration_ms(run)),
        "trigger": _trigger_label(getattr(run, "trigger", None)),
    }


def _task_payload(run: Any) -> List[Dict[str, Any]]:
    """Per-task state of one run, ordered by task key."""
    tasks = getattr(run, "tasks", None) or []
    rows: List[Dict[str, Any]] = []
    for task in tasks:
        state = getattr(task, "state", None)
        result_state = getattr(state, "result_state", None) if state else None
        life_cycle = getattr(state, "life_cycle_state", None) if state else None
        label = _enum_str(result_state) or _enum_str(life_cycle) or "UNKNOWN"
        rows.append(
            {
                "task": getattr(task, "task_key", "—") or "—",
                "state": f"{_RESULT_LABELS.get(label, '•')} {label}",
                "duration": format_duration(_duration_ms(task)),
            }
        )
    rows.sort(key=lambda row: row["task"])
    return rows


@st.cache_data(ttl=300, show_spinner=False)
def _fetch_pipeline_status(cache_scope_key: str = "default") -> Dict[str, Any]:
    """Fetch pipeline job metadata, latest run, task breakdown, and recent runs.

    Uses the app's service principal credentials. Raises on failure — a cached
    function must never return an error payload, or the error would be pinned
    for the full TTL even after the underlying cause is fixed.
    """
    job_id = _resolve_job_id()
    try:
        from databricks.sdk import WorkspaceClient

        client = WorkspaceClient()
        job = client.jobs.get(job_id)
        settings = getattr(job, "settings", None)
        schedule = getattr(settings, "schedule", None) if settings else None
        pause_status = str(getattr(schedule, "pause_status", "") or "")
        cron = str(getattr(schedule, "quartz_cron_expression", "") or "") if schedule else ""
        if schedule and pause_status == "PAUSED":
            schedule_label = "Paused"
        elif cron == "0 0 9 * * ?":
            schedule_label = "Daily 09:00 IST"
        elif schedule:
            schedule_label = f"Cron: {cron}"
        else:
            schedule_label = "Manual (no schedule)"

        runs = list(client.jobs.list_runs(job_id=job_id, limit=25))
        runs.sort(key=lambda run: getattr(run, "start_time", 0) or 0, reverse=True)
        recent = [_run_payload(run) for run in runs[:_MAX_RECENT_RUNS]]

        last_run: Optional[Dict[str, Any]] = None
        tasks: List[Dict[str, Any]] = []
        if runs:
            last_run = _run_payload(runs[0])
            if getattr(runs[0], "tasks", None):
                tasks = _task_payload(runs[0])
            else:  # list payload lacked task detail; fetch the full run
                try:
                    tasks = _task_payload(client.jobs.get_run(run_id=runs[0].run_id))
                except Exception:
                    tasks = []

        return {
            "job_id": job_id,
            "job_name": (getattr(settings, "name", None) if settings else None) or f"Job {job_id}",
            "job_url": _job_url(getattr(client.config, "host", None), job_id),
            "schedule": schedule_label,
            "last_run": last_run,
            "tasks": tasks,
            "recent_runs": recent,
            "error": None,
        }
    except Exception:
        raise


def get_pipeline_status(cache_scope_key: str = "default") -> Dict[str, Any]:
    """Uncached wrapper: fetch status, degrading any failure to an ``error``
    payload so the page can render a warning instead of crashing. Failures
    are never cached, so fixes (e.g. a permission grant) show up on the next
    page refresh rather than after the cache TTL."""
    try:
        return _fetch_pipeline_status(cache_scope_key)
    except Exception as exc:
        job_id = _resolve_job_id()
        return {
            "job_id": job_id,
            "job_name": f"Job {job_id}",
            "job_url": _job_url(None, job_id),
            "schedule": "—",
            "last_run": None,
            "tasks": [],
            "recent_runs": [],
            "error": str(exc) or exc.__class__.__name__,
        }
