"""In-app chat with GeoAgent + result auto-pickup.

A floating button on the Home tab opens a chat panel talking to the real GeoAgent
(served by a local ``langgraph dev`` server). When the agent computes a reservoir
model it writes a result artifact following the GeoView contract (see
``GeoAgent/src/GeoAgent/tools/geoview_bridge.py``). A background watcher notices new
results and routes them to a display handler; ``field_states`` results are applied to
the loaded model so the 3D view updates automatically.
"""
import asyncio
import json
import logging
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from trame.app import asynchronous
from trame.widgets import html
from trame.widgets import vuetify3 as vuetify

try:
    from langgraph_sdk import get_client
except ModuleNotFoundError:
    # Only the chat needs it; a plain GeoView launch must still start without it.
    get_client = None

from .agent_results import (
    InvalidAgentResultError,
    SourceModelMismatchError,
    TransientAgentResultError,
    apply_staged_field_states,
    build_model_snapshot,
    load_field_states,
    read_latest_run_id,
    read_run_manifest,
    source_model_id,
    to_spatial_states,
)
from .agent_text import TEXT
from .config import (
    CHAT_LANG,
    AGENT_DIR_NAME,
    AGENT_PROFILE,
    AGENT_RESULT_DIR,
    FIELD,
    agent_enabled,
    ctrl,
    state,
)

logger = logging.getLogger(__name__)

# GeoAgent langgraph server (started by app.py with --agent).
AGENT_URL = "http://127.0.0.1:2024"
# connect, read, write and pool timeouts; a cold Jutul run can exceed five minutes.
_AGENT_TIMEOUT = (5.0, 1800.0, 300.0, 5.0)

_INJECTION_CONTROL_COLUMNS = {
    "RATE": ("SURFACE_RATE", "surface"),
    "RESV": ("RESERVOIR_RATE", "reservoir"),
    "BHP": ("BHP", "pressure"),
    "THP": ("THP", "pressure"),
}
_PRODUCTION_CONTROL_COLUMNS = {
    "ORAT": ("OIL_RATE", "liquid"),
    "WRAT": ("WATER_RATE", "liquid"),
    "GRAT": ("GAS_RATE", "gas"),
    "LRAT": ("SURFACE_LIQUID_RATE", "liquid"),
    "RESV": ("RESERVOIR_LIQUID_RATE", "reservoir"),
    "BHP": ("BHP", "pressure"),
    "THP": ("THP", "pressure"),
}
_METRIC_UNITS = {
    "pressure": "bar", "liquid": "sm3/day", "gas": "sm3/day", "reservoir": "m3/day",
}
# FIELD to METRIC (psia, stb/day, Mscf/day, rb/day); other unit systems pass as is.
_FIELD_TO_METRIC = {
    "pressure": 0.0689475729, "liquid": 0.158987295, "gas": 28.316846592,
    "reservoir": 0.158987295,
}

(AGENT_RESULT_DIR / "results").mkdir(parents=True, exist_ok=True)

state.agentMode = bool(agent_enabled)
state.showChat = False
state.chat_messages = []
state.chat_input = ""
state.chat_busy = False
state.chat_run_id = ""
state.chat_stopping = False
state.chat_recovering = False
state.chat_approach = "vs" if AGENT_PROFILE == "pro" else "workflow"
state.agent_result_dir = str(AGENT_RESULT_DIR)

# Pending tool approval (a LangGraph interrupt), or None. Rendered as a card in
# the panel; the run stays paused server-side until it is answered.
state.pending_approval = None

# LangGraph conversation thread (kept across messages for dialogue context).
_thread_id = None

APPROACHES = {
    "workflow": ("Workflow", "GeoAgentWorkflows"),
    "solo": ("Solo", "GeoAgentSolo"),
    "v": ("Team · V", "GeoAgentTeamV"),
    "vs": ("Team · VS", "GeoAgentTeamVS"),
    "vsc": ("Team · VSC", "GeoAgentTeamVSC"),
}
state.chat_approach_items = [
    {"title": label, "value": key} for key, (label, _) in APPROACHES.items()
]


def _assistant_id():
    if AGENT_PROFILE == "pro":
        return APPROACHES[state.chat_approach][1]
    return "GeoAgent"


def change_approach(value):
    global _thread_id
    if (
        AGENT_PROFILE != "pro" or not isinstance(value, str) or value not in APPROACHES
        or state.chat_busy or state.pending_approval
        or state.simulating or state.loading
        or state.chat_stopping
    ):
        return
    if value == state.chat_approach:
        return
    with state:
        state.chat_approach = value
        _thread_id = None
        state.chat_run_id = ""
        state.chat_recovering = False
        _announced_tool_call_ids.clear()
        _forecast_notice_state.update(running=False, result_pending=False)
        if state.chat_messages:
            _append_message("system", TEXT["new_dialogue"].format(mode=APPROACHES[value][0]))


ctrl.change_approach = change_approach


def _running_jobs(thread_id, run_id):
    root = Path(__file__).resolve().parents[3] / AGENT_DIR_NAME / "output" / "runs"
    for path in root.glob(f"{thread_id}*/*/jobs/*.json"):
        record = json.loads(path.read_text(encoding="utf-8"))
        if (
            record.get("thread_id") == thread_id
            and record.get("run_id") == run_id
            and record.get("status") in {"starting", "running"}
        ):
            return True
    return False


@asynchronous.task
async def chat_stop(**kwargs):
    """Cancel supported team runs; unlock only after their Julia jobs finish."""
    global _thread_id
    if (
        AGENT_PROFILE != "pro" or state.chat_approach == "workflow"
        or not _thread_id or not state.chat_run_id
    ):
        return
    thread_id, run_id = _thread_id, state.chat_run_id
    state.chat_stopping = True
    try:
        control = AGENT_RESULT_DIR / "control"
        control.mkdir(parents=True, exist_ok=True)
        (control / f"cancel_{thread_id}.flag").write_text(run_id, encoding="utf-8")
        await _agent_client().runs.cancel(thread_id, run_id, wait=True)
        for _ in range(80):
            if not _running_jobs(thread_id, run_id):
                break
            await asyncio.sleep(0.25)
        else:
            raise TimeoutError(TEXT["stop_pending"])
    except Exception as err:  # noqa: BLE001 - keep the chat locked until a stop is confirmed
        if thread_id == _thread_id:
            _append_message("system", TEXT["stop_failed"].format(error=_error_detail(err)))
        return
    if thread_id != _thread_id:
        return
    with state:
        _thread_id = None
        state.chat_stopping = False
        state.chat_recovering = False
        state.chat_busy = False
        state.chat_run_id = ""
        state.pending_approval = None
        _append_message("system", TEXT["stopped"])


ctrl.chat_stop = chat_stop
_announced_tool_call_ids = set()
_forecast_notice_state = {"running": False, "result_pending": False}


# ── Tool approvals (LangGraph interrupts) ─────────────────────────────────
#
# GeoAgent pauses the graph with ``interrupt([HumanInterrupt])`` before anything
# irreversible: a shell command, Julia code, overwriting a file. The pause lives
# in the checkpointed thread, so closing the panel does not cancel or approve it
# — only an explicit answer resumes the run.
#
# The audience here is reservoir engineers, not developers, so the card leads
# with a plain sentence and shows the raw argument underneath.




def _extract_interrupt(part):
    """Return the HumanInterrupt dict of an ``__interrupt__`` event, else None."""
    data = getattr(part, "data", None)
    if not isinstance(data, dict):
        return None
    items = data.get("__interrupt__")
    if not items:
        return None
    first = items[0] if isinstance(items, (list, tuple)) else items
    value = first.get("value") if isinstance(first, dict) else None
    # GeoAgent calls interrupt([request]), so the value is a one-item list.
    if isinstance(value, (list, tuple)) and value:
        value = value[0]
    return value if isinstance(value, dict) else None


def _build_approval(request):
    """Turn a HumanInterrupt into the card model the panel renders."""
    action_request = request.get("action_request") or {}
    raw_args = action_request.get("args") or {}
    config = request.get("config") or {}

    preview_id = request.get("preview_id")
    model_id = request.get("source_model_id")
    optimization = isinstance(preview_id, str) and isinstance(model_id, str)
    headline = (
        TEXT["opt_headline"] if optimization else TEXT["approval_headline"]
    )
    fields = []
    for key, value in raw_args.items():
        summary, label, code_block = TEXT["approval_args"].get(key, (None, key, False))
        if optimization:
            label = TEXT["opt_labels"].get(key, key)
            value = TEXT["opt_values"].get(str(value), value)
            if key == "economics" and isinstance(value, dict):
                value = "\n".join(f"{TEXT["npv_labels"].get(name, name)}: {number}" for name, number in value.items())
        if summary and len(fields) == 0:
            headline = summary
        fields.append(
            {"key": key, "label": label, "value": str(value), "code": code_block}
        )

    # A single scalar argument can be corrected in the text box. Anything with
    # more fields would need a form we deliberately do not build into a 420px
    # panel; there the user rejects and says what to change instead.
    allow_edit = bool(config.get("allow_edit")) and len(fields) == 1
    return {
        "headline": headline,
        "action": action_request.get("action", ""),
        "fields": fields,
        "allow_accept": bool(config.get("allow_accept", True)),
        "allow_ignore": bool(config.get("allow_ignore", True)),
        "allow_respond": bool(config.get("allow_respond")),
        "allow_edit": allow_edit,
        "edit_key": fields[0]["key"] if allow_edit else None,
        "edit_value": fields[0]["value"] if allow_edit else "",
        **({"preview_id": preview_id, "source_model_id": model_id} if optimization else {}),
    }


# ── Talking to the agent ──────────────────────────────────────────────────


def _extract_agent_text(part):
    """Return only the final user-facing message from an agent update."""
    event = getattr(part, "event", "") or ""
    data = getattr(part, "data", None)
    if not event.startswith("updates") or not isinstance(data, dict):
        return ""

    for update in reversed(tuple(data.values())):
        if not isinstance(update, dict):
            continue
        messages = update.get("messages") or []
        if not messages or not isinstance(messages[-1], dict):
            continue
        message = messages[-1]
        if message.get("type") not in ("ai", "AIMessage"):
            continue
        if message.get("tool_calls"):
            continue
        content = message.get("content", "")
        if isinstance(content, str):
            return content
    return ""


def _extract_workflow_status(part):
    event = getattr(part, "event", "") or ""
    data = getattr(part, "data", None)
    if not event.startswith("custom") or not isinstance(data, dict):
        return ""
    if data.get("type") != "workflow_started":
        return ""
    title = data.get("title")
    return TEXT["workflow_started"].format(title=title) if isinstance(title, str) else ""


# Tool call -> the line shown in the chat while it runs. Anything not listed here
# passes silently; the agent narrates it in its own reply.
_TOOL_NOTICES = TEXT["tool_notices"]




def _tool_notice(part):
    data = getattr(part, "data", None)
    if not isinstance(data, (list, tuple)) or not data:
        return None, None, ""
    msg = data[0]
    if not isinstance(msg, dict):
        return None, None, ""
    for call in msg.get("tool_calls") or []:
        # Streamed chunks after the first carry the arguments without a name.
        if isinstance(call, dict) and call.get("name") and (
            call.get("name") in _TOOL_NOTICES
            or (AGENT_PROFILE == "pro" and state.chat_approach != "workflow")
        ):
            call_id = call.get("id")
            name = call["name"]
            return (
                call_id if isinstance(call_id, str) else None,
                name,
                _TOOL_NOTICES.get(name, f"🔧 {name}…"),
            )
    return None, None, ""


def _append_message(role, text):
    "Append a chat message (reassign list so trame reacts)."
    state.chat_messages = state.chat_messages + [{"role": role, "text": text}]


def _append_result_applied_notice(workflow_id):
    """Keep the forecast completion notice behind its delayed start notice."""
    if workflow_id != "reservoir_forecast":
        _append_message("system", TEXT["states_applied"])
        return
    if not _forecast_notice_state["running"]:
        _forecast_notice_state["result_pending"] = True
        return
    _append_message("system", TEXT["states_applied"])
    _forecast_notice_state.update(running=False, result_pending=False)


# ── Request context ───────────────────────────────────────────────────────
#
# The agent has no way to query GeoView, so every message carries a snapshot of
# what is on screen. It is rebuilt each time, which is why "what is loaded?" needs
# no tool call at all.


def _model_summary():
    "Describe the loaded model from the values the Info tab already computes."
    snapshot = _structured_model_snapshot()
    if snapshot is None:
        return TEXT["no_model"]

    lines = [TEXT["loaded_model"].format(path=snapshot["model_name"])]
    if snapshot["grid_dimensions"]:
        nx, ny, nz = snapshot["grid_dimensions"]
        lines.append(
            TEXT["grid"].format(
                nx=nx, ny=ny, nz=nz,
                total=snapshot["total_cells"], active=snapshot["active_cells"],
            )
        )
    if snapshot["phases"]:
        lines.append(TEXT["phases"].format(phases=", ".join(snapshot["phases"])))
    if snapshot["start_date"] and snapshot["end_date"]:
        lines.append(
            TEXT["dates"].format(
                start=snapshot["start_date"], last=snapshot["end_date"],
                steps=snapshot["time_steps"],
            )
        )
    names = snapshot["well_names"]
    if names:
        shown = ", ".join(names[:12]) + (" …" if len(names) > 12 else "")
        lines.append(TEXT["wells_named"].format(count=len(names), names=shown))
    elif state.num_wells:
        lines.append(TEXT["wells_count"].format(count=state.num_wells))
    attributes = snapshot["state_attributes"]
    lines.append(
        TEXT["results_present"].format(attributes=", ".join(attributes)) if attributes
        else TEXT["results_absent"]
    )
    return "\n".join(lines)


def _structured_model_snapshot():
    """Return compact model facts without exposing the trusted deck path."""
    field = FIELD.get("model")
    if field is None or not state.loadedModelPath:
        return None
    try:
        well_names = list(field.wells.names)
    except (AttributeError, TypeError):
        well_names = []
    try:
        state_attributes = list(field.states.attributes)
    except (AttributeError, TypeError):
        state_attributes = []
    return build_model_snapshot(
        loaded_model_path=state.loadedModelPath,
        grid_dimensions=state.dimens if state.dimens and any(state.dimens) else None,
        total_cells=state.total_cells,
        active_cells=state.active_cells,
        phases=state.fluids or (),
        start_date=state.startDate,
        end_date=state.lastDate,
        schedule_end_date=_schedule_end_date(field),
        time_steps=state.max_timestep,
        well_names=well_names,
        well_controls=_last_well_controls(
            field.wells,
            field_units=any(k == "FIELD" for k, _ in field._data.get("RUNSPEC", ())),
        ),
        available_properties=state.field_attrs or (),
        state_attributes=state_attributes,
    )


def _schedule_end_date(field):
    runspec = field._data.get("RUNSPEC", ())
    start = next((value for keyword, value in runspec if keyword == "START"), None)
    if start is None:
        return None

    current = start
    for keyword, value in field._data.get("SCHEDULE", ()):
        if keyword == "DATES" and len(value):
            current = value[-1]
        elif keyword == "TSTEP":
            steps = np.asarray(value, dtype=float)
            if not np.isfinite(steps).all() or (steps < 0).any():
                raise ValueError(
                    "Schedule TSTEP values must be finite and non-negative"
                )
            current += timedelta(days=float(steps.sum()))
    return current.strftime("%Y-%m-%d")


def _last_well_controls(wells, field_units=False):
    controls = {}
    schedules = (
        ("wconinje", "injection", _INJECTION_CONTROL_COLUMNS),
        ("wconprod", "production", _PRODUCTION_CONTROL_COLUMNS),
    )
    for attribute, role, columns in schedules:
        table = getattr(wells, attribute, None)
        if table is None or table.empty:
            continue
        if "DATE" in table.columns:
            table = table.sort_values("DATE", kind="stable", na_position="first")
        for _, row in table.iterrows():
            well = str(row.get("WELL", "")).strip()
            if not well:
                continue
            status = str(row.get("MODE", "OPEN")).strip().upper() or "OPEN"
            control = str(row.get("CONTROL", "")).strip().upper()
            value_column, quantity = columns.get(control, (None, None))
            if quantity == "surface":
                quantity = "gas" if str(row.get("FLUID", "")).upper() == "GAS" else "liquid"
            value = row.get(value_column) if value_column else None
            try:
                value = float(value) if np.isfinite(value) else None
            except (TypeError, ValueError):
                value = None
            if value is not None and field_units:
                value *= _FIELD_TO_METRIC[quantity]
            unit = _METRIC_UNITS.get(quantity)
            controls[well] = {
                "well": well,
                "role": role,
                "status": status,
                "control": control or None,
                "value": value,
                "unit": unit,
            }
    return [controls[well] for well in sorted(controls)]


def _public_preamble():
    """State of the app, as facts.

    No instructions on which tool to call — the public agent's own prompt covers
    that — and nothing telling it to skip questions: it is supposed to ask for the
    optimization parameters it cannot know.
    """
    return TEXT["context_header"] + "\n" + _model_summary()


def _graph_input(text):
    if AGENT_PROFILE == "pro" and state.chat_approach != "workflow":
        summary = _model_summary()
        simulation_result_dir = str(getattr(state, "simulationResultDir", None) or "")
        return {
            "messages": [{"role": "user", "content": (
                f"[GeoView context]\nLoaded model: {state.loadedModelPath or '(none)'}\n"
                f"Agent exchange directory: {state.agent_result_dir}\n"
                f"Saved simulation results: {simulation_result_dir or '(none)'}\n{summary}\n"
                f"Answer language: {'Russian' if CHAT_LANG == 'ru' else 'English'}.\n\n"
                f"User message: {text}"
            )}],
            "app_context": {
                "loaded_model_path": state.loadedModelPath or "",
                "results_dir": state.agent_result_dir,
                "simulation_result_dir": simulation_result_dir,
                "language": CHAT_LANG,
                "user_text": text,
                "model_summary": summary[:600],
                "recent_models": list(state.recentFiles or [])[-5:],
            },
        }
    if AGENT_PROFILE != "pro":
        text = _public_preamble() + "\n\n" + TEXT["user_message"].format(text=text)
        return {"messages": [{"role": "user", "content": text}]}

    trusted_inputs = {}
    if state.loadedModelPath:
        trusted_inputs["deck_path"] = state.loadedModelPath
    return {
        "messages": [{"role": "user", "content": text}],
        "runtime_context": {
            "trusted_inputs": trusted_inputs,
            "model_snapshot": _structured_model_snapshot(),
        },
    }


def _extract_ai_text(part):
    """Text deltas for Solo/Team; Workflow uses final graph updates instead."""
    if not (getattr(part, "event", "") or "").startswith("messages"):
        return ""
    data = getattr(part, "data", None)
    if not isinstance(data, (list, tuple)) or not data or not isinstance(data[0], dict):
        return ""
    if len(data) > 1 and isinstance(data[1], dict) and "nostream" in data[1].get("tags", []):
        return ""
    message = data[0]
    if message.get("type") not in ("ai", "AIMessageChunk", "AIMessage"):
        return ""
    content = message.get("content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(b.get("text", "") for b in content if isinstance(b, dict))
    return ""


async def _consume(client, *, thread_id=None, assistant_id=None, **stream_kwargs):
    """Render one fixed conversation, holding team answers until their verdict."""
    thread_id = thread_id if thread_id is not None else _thread_id
    assistant_id = assistant_id or _assistant_id()
    team = AGENT_PROFILE == "pro" and state.chat_approach != "workflow"
    assistant_idx = None
    held_text = ""
    completed = False
    announced = set()

    def release(keep=True):
        nonlocal held_text
        if keep and held_text and not state.chat_stopping and thread_id == _thread_id:
            _append_message("assistant", held_text)
        held_text = ""

    try:
        async for part in client.runs.stream(
            thread_id,
            assistant_id,
            stream_mode=["messages-tuple", "updates", "custom"],
            on_disconnect="continue",
            config={"recursion_limit": 120},
            **stream_kwargs,
        ):
            if thread_id != _thread_id:
                return
            event = getattr(part, "event", "") or ""
            data = getattr(part, "data", None)
            if event == "metadata" and isinstance(data, dict):
                state.chat_run_id = str(data.get("run_id") or "")
                continue
            if event == "error":
                raise RuntimeError(data.get("message", "Agent run failed") if isinstance(data, dict) else str(data))
            if state.chat_stopping:
                continue
            request = _extract_interrupt(part)
            if request is not None:
                with state:
                    release()
                    state.pending_approval = {
                        **_build_approval(request),
                        "thread_id": thread_id,
                        "assistant_id": assistant_id,
                    }
                    _append_message("system", TEXT["approval_pending"])
                return
            if team and event.startswith("custom") and isinstance(data, dict) and "stage" in data:
                key = str(data["stage"])
                detail = str(data.get("detail", ""))
                text = TEXT["stage_notices"].get(key, "🔹 {key}: {detail}").format(
                    key=key, detail=detail
                )
                with state:
                    release(keep=key != "verify" or detail.lstrip().startswith("✅"))
                    _append_message("system", text)
                continue
            status = _extract_workflow_status(part)
            if status:
                with state:
                    _append_message("system", status)
                continue
            tool_call_id, tool_name, notice = _tool_notice(part)
            notice_key = tool_call_id or notice
            if notice and notice_key not in announced:
                announced.add(notice_key)
                if tool_call_id in _announced_tool_call_ids:
                    continue
                if tool_call_id is not None:
                    _announced_tool_call_ids.add(tool_call_id)
                with state:
                    release()
                    _append_message("system", notice)
                    if tool_name == "run_forecast":
                        _forecast_notice_state["running"] = True
                        if _forecast_notice_state["result_pending"]:
                            _append_message("system", TEXT["states_applied"])
                            _forecast_notice_state.update(running=False, result_pending=False)
                continue
            if team:
                held_text += _extract_ai_text(part)
                continue
            answer = _extract_agent_text(part)
            if answer:
                with state:
                    if assistant_idx is None:
                        _append_message("assistant", answer)
                        assistant_idx = len(state.chat_messages) - 1
                    else:
                        msgs = list(state.chat_messages)
                        msgs[assistant_idx] = {"role": "assistant", "text": answer}
                        state.chat_messages = msgs
        completed = True
    finally:
        with state:
            release(keep=completed)


def _agent_unavailable():
    "Report the missing SDK once, in the chat, instead of raising."
    if get_client is not None:
        return False
    with state:
        _append_message(
            "system",
            TEXT["no_sdk"],
        )
    return True


def _agent_client():
    return get_client(url=AGENT_URL, timeout=_AGENT_TIMEOUT)


def _error_detail(error):
    return str(error).strip() or type(error).__name__


async def _recover_run():
    """Keep a disconnected conversation locked until its server run settles."""
    global _thread_id
    if not state.chat_recovering or state.chat_stopping or not _thread_id:
        return
    thread_id, run_id = _thread_id, state.chat_run_id
    show_answer = bool(run_id)
    client = _agent_client()
    try:
        if not run_id:
            runs = await client.runs.list(thread_id, limit=1)
            if runs:
                run_id = runs[0]["run_id"]
                show_answer = runs[0]["status"] in {"pending", "running"}
                if show_answer and thread_id == _thread_id:
                    state.chat_run_id = run_id
            elif thread_id == _thread_id:
                with state:
                    state.chat_recovering = False
                    state.chat_busy = False
                    _append_message("system", TEXT["reconnected_check"])
                return
        run = await client.runs.get(thread_id, run_id)
        status = run["status"]
        if status not in {"success", "error", "timeout", "interrupted", "cancelled"}:
            return
        if _running_jobs(thread_id, run_id):
            return
        snapshot = await client.threads.get_state(thread_id)
    except Exception as err:  # noqa: BLE001 - transport failures must not unlock a live run
        if getattr(getattr(err, "response", None), "status_code", None) == 404 and thread_id == _thread_id:
            with state:
                _thread_id = None
                state.chat_run_id = ""
                state.chat_recovering = False
                state.chat_busy = False
                _append_message("system", TEXT["server_restarted"])
        return
    if thread_id != _thread_id or state.chat_stopping:
        return
    interrupts = snapshot.get("interrupts") or [
        item for task in snapshot.get("tasks", []) for item in task.get("interrupts", [])
    ]
    request = _extract_interrupt(SimpleNamespace(data={"__interrupt__": interrupts}))
    values = snapshot.get("values") or {}
    answer = _extract_agent_text(SimpleNamespace(
        event="updates", data={"recovered": values},
    )) if status == "success" and show_answer else ""
    with state:
        state.chat_recovering = False
        state.chat_busy = False
        state.chat_run_id = ""
        if request is not None:
            state.pending_approval = {
                **_build_approval(request), "thread_id": thread_id,
                "assistant_id": _assistant_id(),
            }
            _append_message("system", TEXT["reconnected_approval"])
        elif answer:
            message = {"role": "assistant", "text": answer}
            if state.chat_messages[-1:] != [message]:
                state.chat_messages = [*state.chat_messages, message]
        else:
            _append_message("system", TEXT["reconnected_status"].format(status=status))


@asynchronous.task
async def chat_send(**kwargs):
    "Send the current input to GeoAgent and stream the reply."
    global _thread_id
    _ = kwargs
    text = (state.chat_input or "").strip()
    if not text or state.chat_busy:
        return

    # While a run is paused the box answers the approval instead of starting a
    # second run against the same thread.
    if state.pending_approval:
        await _resume(
            "response" if state.pending_approval.get("allow_respond") else "edit", text
        )
        return

    if _agent_unavailable():
        return

    with state:
        _append_message("user", text)
        state.chat_input = ""
        state.chat_busy = True
        state.chat_run_id = ""

    thread_id = _thread_id
    try:
        client = _agent_client()
        if _thread_id is None:
            thread = await client.threads.create()
            _thread_id = thread["thread_id"]
            _announced_tool_call_ids.clear()
            _forecast_notice_state.update(running=False, result_pending=False)
        thread_id = _thread_id
        await _consume(
            client, thread_id=thread_id, assistant_id=_assistant_id(),
            input=_graph_input(text),
        )
    except Exception as err:  # noqa: BLE001 - surface any transport error in chat
        if thread_id != _thread_id or state.chat_stopping:
            return  # Stop cancels the stream on purpose; chat_stop reports it.
        logger.exception("GeoAgent request failed")
        if getattr(getattr(err, "response", None), "status_code", None) == 404:
            _thread_id = None
            state.chat_run_id = ""
        state.chat_recovering = bool(_thread_id)
        with state:
            _append_message(
                "system", TEXT["send_failed"].format(error=_error_detail(err))
            )
    finally:
        with state:
            if not state.chat_stopping and not state.chat_recovering and (thread_id == _thread_id or _thread_id is None):
                state.chat_busy = False


async def _resume(response_type, text=""):
    """Answer a pending approval and let the paused run continue.

    ``response_type`` is a HumanResponse literal: accept / ignore / response /
    edit. Only the answer resumes the graph — never a timeout and never the
    panel being closed.
    """
    global _thread_id
    approval = state.pending_approval
    if not approval or _agent_unavailable():
        return
    if (
        approval.get("thread_id", _thread_id) != _thread_id
        or approval.get("assistant_id", _assistant_id()) != _assistant_id()
    ):
        with state:
            state.pending_approval = None
            _append_message("system", TEXT["approval_other_thread"])
        return
    thread_id = _thread_id
    assistant_id = _assistant_id()

    preview_id = approval.get("preview_id")
    loaded_model = state.loadedModelPath if preview_id else None
    current_model_id = source_model_id(loaded_model) if loaded_model else None
    if (
        preview_id
        and response_type != "ignore"
        and current_model_id != approval["source_model_id"]
    ):
        response_type = "ignore"
        args = None
        note = TEXT["opt_model_changed"]
    elif response_type == "accept" and preview_id:
        args = {"preview_id": preview_id, "source_model_id": current_model_id}
        note = TEXT["opt_confirmed"]
    elif response_type == "edit":
        value = (text or "").strip()
        if not value:
            return
        args = {"action": approval["action"], "args": {approval["edit_key"]: value}}
        note = TEXT["approval_edited"].format(value=value)
    elif response_type == "response":
        value = (text or "").strip()
        if not value:
            return
        args = value
        note = TEXT["approval_answer"].format(value=value)
    else:
        args = None
        note = TEXT["approval_accepted"] if response_type == "accept" else TEXT["approval_rejected"]

    with state:
        state.pending_approval = None
        state.chat_input = ""
        state.chat_busy = True
        state.chat_run_id = ""
        _append_message("system", note)

    try:
        client = _agent_client()
        await _consume(
            client, thread_id=thread_id, assistant_id=assistant_id,
            command={"resume": [{"type": response_type, "args": args}]}
        )
    except Exception as err:  # noqa: BLE001 - surface any transport error in chat
        if thread_id != _thread_id or state.chat_stopping:
            return
        logger.exception("GeoAgent resume failed")
        if getattr(getattr(err, "response", None), "status_code", None) == 404:
            _thread_id = None
            state.chat_run_id = ""
        state.chat_recovering = bool(_thread_id)
        with state:
            _append_message(
                "system",
                TEXT["resume_failed"].format(error=_error_detail(err)),
            )
    finally:
        with state:
            if not state.chat_stopping and not state.chat_recovering and (thread_id == _thread_id or _thread_id is None):
                state.chat_busy = False


@asynchronous.task
async def approval_accept(**kwargs):
    "Approve the pending tool call as proposed."
    _ = kwargs
    await _resume("accept")


@asynchronous.task
async def approval_reject(**kwargs):
    "Refuse the pending tool call; the agent is told and can propose something else."
    _ = kwargs
    await _resume("ignore")


ctrl.chat_send = chat_send
ctrl.approval_accept = approval_accept
ctrl.approval_reject = approval_reject


# ── Result auto-pickup (artifact contract) ────────────────────────────────


def _apply_field_states(result):
    "Apply a field_states artifact to the loaded model; 3D view updates via modelID."
    from .home import update_dynamics

    if FIELD.get("model") is None or state.loadedModelPath is None:
        _append_message(
            "system",
            TEXT["states_no_model"],
        )
        return

    field = FIELD["model"]
    dimensions = tuple(
        int(value) for value in np.asarray(field.grid.dimens.values).reshape(-1)
    )
    try:
        current_well_names = list(field.wells.names)
    except (AttributeError, TypeError):
        current_well_names = []
    try:
        validated = load_field_states(
            AGENT_RESULT_DIR / "results",
            result,
            loaded_model_path=state.loadedModelPath,
            grid_dimensions=dimensions,
            actnum=field.grid.actnum,
            current_well_names=current_well_names,
        )
        staged = to_spatial_states(
            validated,
            grid_dimensions=dimensions,
            actnum=field.grid.actnum,
        )
    except SourceModelMismatchError:
        _append_message(
            "system",
            TEXT["states_other_model"],
        )
        return
    except InvalidAgentResultError as err:
        logger.warning("Rejected GeoAgent field states: %s", err)
        _append_message(
            "system",
            TEXT["states_invalid"],
        )
        return

    # Validation and spatial expansion are complete before the first mutation.
    apply_staged_field_states(field, staged, update_dynamics)

    state.modelID += 1
    _append_result_applied_notice(result.get("workflow_id"))


# ── Commands from the agent ───────────────────────────────────────────────
#
# The public GeoAgent computes nothing; it asks GeoView to do what the user could
# do by hand. A handler prepares state and may return a controller to run *after*
# the state lock is released — load_file_async and simulate_async open their own.


def _apply_load_model(result):
    "Open the model the agent picked."
    data_file = result.get("data_file")
    if not data_file:
        _append_message("system", TEXT["load_no_path"])
        return None
    if state.loading:
        _append_message("system", TEXT["load_busy"])
        return None

    state.user_request = data_file
    state.activeTab = "home"
    _append_message("system", TEXT["load_started"].format(path=data_file))
    return ctrl.load_file_async


def _apply_run_simulation(result):
    "Press Simulate for the agent."
    _ = result
    if FIELD.get("model") is None or state.loadedModelPath is None:
        _append_message(
            "system", TEXT["simulate_no_model"]
        )
        return None
    if state.simulating:
        _append_message("system", TEXT["simulate_busy"])
        return None

    _append_message(
        "system", TEXT["simulate_started"]
    )
    return ctrl.simulate_async


# Tool argument -> GeoView form field (state.opt_<key>), see optimization.OPT_FIELDS.
_OPT_PARAM_KEYS = (
    "oil_price", "gas_price", "water_price", "water_cost", "gas_cost",
    "discount_rate", "months", "max_iterations",
    "bhp_prod_min", "bhp_prod_max", "bhp_inj_min", "bhp_inj_max",
)


def _apply_optimization_setup(result):
    """Fill the optimization form and show it.

    Deliberately does not start the run: the form's own validator enables the
    Optimize button, and pressing it stays with the user.
    """
    params = result.get("params") or {}
    missing = [key for key in _OPT_PARAM_KEYS if params.get(key) is None]
    if missing:
        _append_message(
            "system", TEXT["opt_missing"].format(fields=", ".join(missing))
        )
        return None

    for key in _OPT_PARAM_KEYS:
        setattr(state, f"opt_{key}", params[key])
    state.activeTab = "opt"
    _append_message(
        "system",
        TEXT["opt_filled"],
    )
    return None


def apply_result(result):
    """Route a manifest to its handler based on `type`.

    Returns a callable to invoke once the state lock is released, or None.
    """
    if AGENT_PROFILE == "pro" and (
        not _thread_id or result.get("thread_id") != _thread_id or state.chat_stopping
    ):
        return None
    if result.get("status") != "ok":
        _append_message("system", "⚠ " + result.get("message", TEXT["result_failed"]))
        return None

    handlers = {
        # Computed by the pro agent and handed over.
        "field_states": _apply_field_states,
        # Asked of GeoView (GeoAgent).
        "load_model": _apply_load_model,
        "run_simulation": _apply_run_simulation,
        "optimization_setup": _apply_optimization_setup,
    }
    handler = handlers.get(result.get("type"))
    if handler is None:
        _append_message(
            "system", TEXT["result_unknown"].format(type=result.get("type"))
        )
        return None
    return handler(result)


@asynchronous.task
async def watch_agent_results(**kwargs):
    "Poll latest.json; apply new results as they appear."
    _ = kwargs
    results_root = AGENT_RESULT_DIR / "results"
    latest = results_root / "latest.json"
    # Ignore any result left over from a previous session.
    try:
        last_seen_run_id = read_latest_run_id(latest) if latest.exists() else None
    except (TransientAgentResultError, InvalidAgentResultError):
        last_seen_run_id = None
    invalid_pointer_reported = False

    while True:
        await _recover_run()
        run_id = None
        try:
            if latest.exists():
                run_id = read_latest_run_id(latest)
                invalid_pointer_reported = False
                if run_id != last_seen_run_id:
                    result = read_run_manifest(results_root, run_id)
                    with state:
                        followup = apply_result(result)
                    # Outside the lock: these controllers acquire state themselves.
                    if followup is not None:
                        followup()
                    last_seen_run_id = run_id
        except TransientAgentResultError:
            # Pointer/manifest/artifact may be temporarily unreadable. Do not
            # mark run_id as handled; the next poll retries the same run.
            pass
        except InvalidAgentResultError as err:
            if run_id is not None:
                last_seen_run_id = run_id
            if not invalid_pointer_reported:
                logger.warning("Rejected GeoAgent result pointer: %s", err)
                with state:
                    _append_message(
                        "system",
                        TEXT["pointer_invalid"],
                    )
            invalid_pointer_reported = run_id is None
        except Exception:  # noqa: BLE001 - never let the watcher die
            if run_id is not None:
                last_seen_run_id = run_id
            logger.exception("Could not apply GeoAgent result")
        await asyncio.sleep(1.0)


# ── UI ────────────────────────────────────────────────────────────────────


def render_chat_fab():
    "Floating action button in the bottom-right corner of the Home tab."
    with html.Div(
        v_if="agentMode",
        style="position: fixed; right: 24px; bottom: 24px; z-index: 2000;"
    ):
        with vuetify.VBtn(
            icon=True,
            color="primary",
            size="large",
            elevation=6,
            click="showChat = !showChat",
        ):
            vuetify.VIcon("mdi-robot-happy-outline", size="large")
            vuetify.VTooltip(
                text=TEXT["fab_tooltip"], activator="parent", location="left"
            )


def render_approval_card():
    """Pending-approval card: what the agent wants to do, and the answer buttons.

    Deliberately not a chat bubble — an irreversible action must not look like
    conversation. The reject button comes first so the safe answer is the easy one,
    and the raw argument is always shown, never only the headline.
    """
    with vuetify.VCard(
        v_if="pending_approval",
        variant="tonal",
        color="warning",
        classes="ma-2 pa-2",
        style="max-height: 260px; overflow-y: auto;",
    ):
        with html.Div(classes="d-flex align-center mb-1"):
            vuetify.VIcon("mdi-shield-alert-outline", size="small", classes="mr-2")
            html.Span(
                "{{ pending_approval.headline }}",
                style="font-weight: 600; font-size: 13px;",
            )

        with html.Div(v_for="f, i in pending_approval.fields", key="i", classes="mb-1"):
            html.Div(
                "{{ f.label }}",
                style="font-size: 11px; opacity: 0.75; text-transform: uppercase;",
            )
            html.Div(
                "{{ f.value }}",
                style=(
                    "f.code "
                    "? 'font-family: monospace; font-size: 12px; white-space: pre-wrap; "
                    "word-break: break-all; background: rgba(0,0,0,0.06); padding: 6px; "
                    "border-radius: 4px; max-height: 120px; overflow-y: auto;' "
                    ": 'font-size: 12px; word-break: break-all;'",
                ),
            )

        html.Div(
            TEXT["approval_hint"],
            v_if="!pending_approval.allow_edit",
            style="font-size: 11px; opacity: 0.7;",
            classes="mt-1",
        )

        with html.Div(classes="d-flex ga-2 mt-2"):
            vuetify.VBtn(
                TEXT["approval_reject"],
                v_if="pending_approval.allow_ignore",
                size="small",
                variant="flat",
                color="error",
                disabled=("chat_busy",),
                click=ctrl.approval_reject,
            )
            vuetify.VBtn(
                TEXT["approval_accept"],
                v_if="pending_approval.allow_accept",
                size="small",
                variant="outlined",
                disabled=("chat_busy",),
                click=ctrl.approval_accept,
            )


def render_chat_panel():
    "Chat window anchored to the bottom-right, toggled by the FAB."
    with html.Div(
        v_if="showChat",
        style=(
            "position: fixed; right: 24px; bottom: 96px; z-index: 2000; "
            "width: 420px; max-width: 90vw;"
        ),
    ):
        with vuetify.VCard(
            elevation=12,
            style="height: 600px; max-height: 70vh;",
            classes="d-flex flex-column",
        ):
            with vuetify.VToolbar(density="compact", color="primary"):
                vuetify.VToolbarTitle("GeoAgent")
                vuetify.VSpacer()
                with vuetify.VBtn(icon=True, click="showChat = false"):
                    vuetify.VIcon("mdi-close")

            if AGENT_PROFILE == "pro":
                vuetify.VSelect(
                    model_value=("chat_approach",),
                    items=("chat_approach_items",),
                    label=TEXT["mode_label"],
                    update_modelValue=(ctrl.change_approach, "[$event]"),
                    disabled=("chat_busy || pending_approval || loading || simulating || chat_stopping",),
                    density="compact", hide_details=True,
                    classes="mx-2 mt-2 flex-grow-0 flex-shrink-0",
                )
                vuetify.VBtn(
                    TEXT["stop"],
                    v_if="chat_busy && chat_approach !== 'workflow' && chat_run_id",
                    click=ctrl.chat_stop, size="small", color="warning", classes="mx-2 mt-1",
                )

            with vuetify.VCardText(
                classes="flex-grow-1 overflow-auto pa-3",
                style="background-color: rgba(0,0,0,0.02);",
            ):
                with html.Div(
                    v_if="chat_messages.length === 0",
                    classes="text-center text-medium-emphasis mt-4",
                ):
                    html.Div(TEXT["empty_state"])
                with html.Div(
                    v_for="msg, i in chat_messages",
                    key="i",
                    classes="mb-2 d-flex",
                    style=(
                        "msg.role === 'user' ? 'justify-content: flex-end' : "
                        "'justify-content: flex-start'",
                    ),
                ):
                    html.Div(
                        "{{ msg.text }}",
                        style=(
                            "msg.role === 'user' "
                            "? 'white-space: pre-wrap; max-width: 85%; padding: 8px 12px; "
                            "border-radius: 12px; background:#1976d2; color:white;' "
                            ": (msg.role === 'system' "
                            "? 'white-space: pre-wrap; max-width: 100%; font-size: 12px; "
                            "font-style: italic; color:#666; text-align:center; width:100%' "
                            ": 'white-space: pre-wrap; max-width: 85%; padding: 8px 12px; "
                            "border-radius: 12px; background:#eceff1; color:#111;')",
                        ),
                    )

            render_approval_card()

            vuetify.VProgressLinear(v_if="chat_busy", indeterminate=True, color="primary")

            with vuetify.VCardActions(classes="pa-2"):
                # While an approval is pending the box answers it rather than
                # starting a second run, so the placeholder has to say so —
                # a silently repurposed input is how people approve the wrong
                # thing.
                vuetify.VTextField(
                    v_model=("chat_input",),
                    placeholder=(
                        "pending_approval "
                        "? (pending_approval.allow_edit "
                        f"? '{TEXT['input_placeholder_edit']}' "
                        f": '{TEXT['input_placeholder_respond']}') "
                        f": '{TEXT['input_placeholder']}'",
                    ),
                    density="compact",
                    variant="outlined",
                    hide_details=True,
                    disabled=(
                        "chat_busy || (pending_approval && "
                        "!pending_approval.allow_edit && "
                        "!pending_approval.allow_respond)",
                    ),
                    bg_color=("pending_approval ? 'amber-lighten-5' : undefined",),
                    v_on_keyup_enter=ctrl.chat_send,
                )
                with vuetify.VBtn(
                    icon=True,
                    color="primary",
                    click=ctrl.chat_send,
                    disabled=("chat_busy",),
                ):
                    vuetify.VIcon("mdi-send")
