"""GeoAgent conversations, scenario selection and workflow results."""
import asyncio
import json
import logging
import shutil
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import numpy as np
from trame.app import asynchronous
from trame.widgets import client, html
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
    canonical_model_path,
    load_field_states,
    read_latest_run_id,
    read_run_manifest,
    source_model_id,
    to_spatial_states,
)
from .agent_text import TEXT
from . import artifacts, scenarios
from .detach import tab_move
from .config import (
    CHAT_LANG,
    AGENT_RESULT_DIR,
    FIELD,
    agent_enabled,
    ctrl,
    server,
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

if agent_enabled:
    (AGENT_RESULT_DIR / "results").mkdir(parents=True, exist_ok=True)

state.agentMode = bool(agent_enabled)
state.chat_id = None
state.creatingChat = False
state.scenarios = []
state.scenario_id = "base"
state.scenario_name = ""
state.scenario_error = ""
state.scenario_form = False
state.scenario_label = ""
state.scenario_inputs = []
state.scenario_base = ""
RU = CHAT_LANG == "ru"
BASE_LABEL = "Базовый вариант" if RU else "Base case"
state.chat_list = []
state.chat_messages = []
# A submit event can arrive before a separate draft update. Send both together.
state.chat_input = ""
state.client_only("chat_input")
state.chat_busy = False
state.chat_run_id = ""
state.chat_stopping = False
state.chat_recovering = False
state.chat_status = ""
state.chat_retry = False
ASSISTANT_ID = "GeoAgent"

# Pending tool approval (a LangGraph interrupt), or None. Rendered as a card in
# the panel; the run stays paused server-side until it is answered.
state.pending_approval = None

# LangGraph conversation thread (kept across messages for dialogue context).
_thread_id = None
_history_path = AGENT_RESULT_DIR / "chats-public.json"
_chats = {}
_pending_chat_id = None
_chat_locked = "chat_busy || !!pending_approval || loading || simulating || optimizing || chat_stopping"

@asynchronous.task
async def chat_stop(**kwargs):
    """Cancel the active conversation run through LangGraph."""
    global _thread_id
    if not _thread_id or not state.chat_run_id or state.chat_stopping or not state.chat_busy:
        return
    thread_id, run_id = _thread_id, state.chat_run_id
    with state:
        state.chat_stopping = True
        state.chat_status = TEXT["stopping"]
    try:
        await asyncio.wait_for(_agent_client().runs.cancel(thread_id, run_id, wait=True), 10)
    except Exception as err:  # noqa: BLE001 - keep the chat locked until a stop is confirmed
        if thread_id == _thread_id:
            with state:
                state.chat_stopping = False
                state.chat_recovering = True
                state.chat_status = TEXT["recovering"]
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
        state.chat_retry = False
        _exclude_unfinished_turn()
        _append_message("system", TEXT["stopped"])


ctrl.chat_stop = chat_stop
_announced_tool_call_ids = set()
_forecast_notice_state = {"running": False, "result_pending": False}


def _can_switch_chat(*, from_sidebar=False):
    return not any((state.chat_busy, state.pending_approval, state.loading,
                    state.simulating, state.optimizing, state.editingModel and not from_sidebar, state.chat_stopping))


def _refresh_files(activate=False):
    if not state.loadedModelPath:
        return
    active = scenarios.current(_chats[state.chat_id])
    opt = active.get("optimization")
    folder = calculation_dir(opt["run_id"]) if opt else None
    run = active.get("simulation", {}).get("run_id")
    artifacts.refresh(activate=activate, optimization=folder,
                      simulation=calculation_dir(run) if run else None)


def _activate_thread(chat):
    global _thread_id
    state.chat_retry = False
    _thread_id = scenarios.current(chat).get("thread_id")
    _announced_tool_call_ids.clear()
    _forecast_notice_state.update(running=False, result_pending=False)
    _refresh_files()


def _activate_chat(chat_id):
    chat = _chats[chat_id]
    with state:
        state.chat_id = chat_id
        state.chat_messages = chat.get("messages", [])
        if server.protocol:
            server.force_state_push("chat_input")
        state.pending_approval = chat.get("approval")
        state.chat_run_id = ""
        state.chat_recovering = False
        _activate_thread(chat)
        if state.agentMode:
            state.activeTab = "home"


def _choose_model_for_chat():
    # Keep the current chat intact until the selected deck loads successfully.
    state.creatingChat = True
    state.editingModel = True
    state.loadFailed = state.showHistory = state.showDirList = False
    state.user_request = ""
    state.modelPrompt = "Выберите модель для нового чата." if RU else "Choose a model for the new chat."


def new_chat():
    if _can_switch_chat(from_sidebar=True):
        cancel_selection()
        _choose_model_for_chat()


def selecting_chat():
    return _pending_chat_id is not None


def cancel_selection():
    global _pending_chat_id
    _pending_chat_id = None
    state.creatingChat = False
    state.modelPrompt = ""


def select_chat(chat_id):
    global _pending_chat_id
    if (not isinstance(chat_id, str) or chat_id not in _chats
            or not _can_switch_chat(from_sidebar=True)):
        return
    if chat_id == state.chat_id:
        if state.editingModel:
            from .home import cancel_model_change
            cancel_model_change()
        return
    cancel_selection()
    _pending_chat_id = chat_id
    path = _chats[chat_id].get("model_path")
    state.user_request = path or ""
    state.scenario_error = ""
    state.editingModel = True
    state.loadFailed = False
    if path and Path(path).is_file():
        ctrl.load_file_async()
    elif path:
        state.modelPrompt = (f"Файл {Path(path).name} не найден. Укажите новый путь."
                             if CHAT_LANG == "ru" else f"Cannot find {Path(path).name}. Locate the model file.")
    else:
        state.modelPrompt = ("Выберите модель для этой переписки." if CHAT_LANG == "ru"
                             else "Choose the model for this conversation.")


def chat_for_model(path, digest):
    """Only resume a conversation on explicit selection or reopening its own deck."""
    if state.creatingChat:
        return None
    if _pending_chat_id:
        previous_digest = _chats[_pending_chat_id].get("model_digest")
        if previous_digest and previous_digest != digest:
            raise ValueError("Файл отличается от модели этого чата. Выберите исходный файл."
                             if CHAT_LANG == "ru" else "This file differs from the model used in this chat.")
        return _pending_chat_id
    chat = _chats[state.chat_id]
    previous = chat.get("model_path")
    if (previous and not Path(previous).is_file() and chat.get("model_digest") == digest):
        return state.chat_id
    if (previous and canonical_model_path(previous) == canonical_model_path(path)
            and chat.get("model_digest") in (None, digest)):
        return state.chat_id
    if not previous and not chat.get("messages") and not _thread_id:
        return state.chat_id
    return None


def bind_model(chat_id, path, *, restore_base=False):
    if chat_id is None:
        chat_id = uuid4().hex
        _chats[chat_id] = {}
    cancel_selection()
    chat = _chats[chat_id]
    if restore_base:
        chat["active_scenario"] = "base"
    chat.update(model_path=path, model_digest=FIELD["base_digest"])
    scenarios.current(chat)["digest"] = FIELD["inputs"].digest
    _activate_chat(chat_id)
    publish_scenarios()
    _save_chat()


def scenario_for_chat(chat_id, *, base=False):
    if not chat_id:
        return {}
    chat = _chats[chat_id]
    if base and not chat.get("approval"):
        return scenarios.variants(chat)["base"]
    return scenarios.current(chat)


def publish_scenarios():
    chat = _chats[state.chat_id]
    key = chat.get("active_scenario", "base")
    cases = scenarios.variants(chat)
    items = []
    for uid, case in cases.items():
        opt = case.get("optimization")
        items.append(dict(
            id=uid, name=case.get("name", BASE_LABEL),
            parent=cases[case["parent"]].get("name", BASE_LABEL) if case.get("parent") else "",
            simulated=bool(case.get("simulation")), optimized=bool(opt),
            gain=opt.get("gain") if opt else None,
        ))
    state.scenarios = items
    state.scenario_id = key
    state.scenario_base = Path(chat["model_path"]).name
    state.scenario_name = cases[key].get("name", BASE_LABEL)
    state.scenario_inputs = list(FIELD["inputs"].files)
    state.scenario_error = ""
    state.scenario_form = False
    state.scenario_label = ""
    artifacts.set_inputs(FIELD["inputs"])


def commit_scenario(uid, case):
    chat = _chats[state.chat_id]
    scenarios.variants(chat)[uid] = case
    chat["active_scenario"] = uid
    publish_scenarios()
    _activate_thread(chat)
    _save_chat()


@asynchronous.task
async def switch_scenario(uid):
    from .home import open_workspace

    if not isinstance(uid, str) or not _can_switch_chat() or uid == state.scenario_id:
        return
    chat = _chats[state.chat_id]
    if uid in scenarios.variants(chat):
        await open_workspace(chat["model_path"], uid, chat["scenarios"][uid])


@asynchronous.task
async def create_scenario(name):
    await _fork_scenario(name.strip())


@asynchronous.task
async def save_input(token, target, text):
    if (not _can_switch_chat() or token != state.scenario_download
            or target != state.input_name or not isinstance(text, str)):
        return
    case = scenarios.current(_chats[state.chat_id])
    if not case.get("path") or state.scenario_id == "base" or target not in FIELD["inputs"].files:
        return
    await _fork_scenario(case["name"], target, text, editing=True)


async def _fork_scenario(name, target="", source="", *, editing=False):
    from .home import _load_error, open_workspace

    if not _can_switch_chat():
        return
    chat = _chats[state.chat_id]
    try:
        with state:
            state.loading = True
            state.scenario_error = ""
        if not editing and (not name or len(name) > 80 or any(
                i["name"].casefold() == name.casefold() for i in state.scenarios)):
            raise ValueError("Укажите уникальное название" if RU else "Choose a unique name")
        inputs = FIELD["inputs"]
        if target and target not in inputs.files:
            raise ValueError("Неизвестный файл модели" if RU else "Unknown input file")
        replacement = None
        if (await asyncio.to_thread(scenarios.inspect_inputs, inputs.deck)).digest != inputs.digest:
            raise ValueError("Изменились исходные данные" if RU else "Input files have changed")
        if editing:
            replacement = scenarios.edited_bytes(inputs.files[target], source)
            if replacement is None:
                with state:
                    artifacts.close_input()
                    state.loading = False
                return
        path = await asyncio.to_thread(scenarios.fork, inputs, AGENT_RESULT_DIR / "scenarios", target, replacement)
        # Publish the new input set only after the model loaded. Old results
        # and agent runs belong to the previous inputs.
        uid = state.scenario_id if editing else path.parent.name
        parent = scenarios.current(chat)["parent"] if editing else state.scenario_id
        case = dict(name=name, path=str(path), parent=parent)
        await open_workspace(chat["model_path"], uid, case)
        if state.scenario_error:
            # Only discard the private copy allocated by this failed fork.
            if scenarios.variants(chat).get(uid, {}).get("path") != str(path):
                await asyncio.to_thread(shutil.rmtree, path.parent, ignore_errors=True)
            return
    except Exception as err:
        with state:
            state.scenario_error = _load_error(err)
            state.loading = False


ctrl.switch_scenario = switch_scenario
ctrl.create_scenario = create_scenario
ctrl.save_input = save_input


def calculation_dir(run_id=None):
    if not agent_enabled:
        return None
    run = UUID(run_id) if run_id else uuid4()
    return AGENT_RESULT_DIR / "calculations" / run.hex


def remember_result(kind, **result):
    if agent_enabled:
        scenarios.current(_chats[state.chat_id])[kind] = result
        if kind == "optimization":
            notice = "Результаты в «Артефактах»." if RU else "Results available in Artifacts."
            _append_message("system", f"{state.scenario_name} · NPV {result['gain']:+.1f}%. {notice}")
        publish_scenarios()
        _refresh_files()
        _save_chat()


def read_chat_simulation(field, path, case):
    from .simulation import read_simulation

    result = case.get("simulation")
    if not result:
        return None, None
    if "agent_run" in result:
        manifest = read_run_manifest(AGENT_RESULT_DIR / "results", result["agent_run"])
        if not manifest.get("thread_id") or manifest["thread_id"] not in case.get("threads", []):
            raise InvalidAgentResultError("Result belongs to another scenario")
        return None, prepare_field_states(manifest, field, path)
    directory = calculation_dir(result["run_id"])
    return str(directory), read_simulation(directory)


def _publish_chat_list():
    entries = []
    for chat_id, chat in reversed(_chats.items()):
        first_message = next(
            (msg["text"] for msg in chat.get("messages", []) if msg["role"] == "user"),
            "",
        )
        path = chat.get("model_path")
        if first_message or path:
            entries.append({
                "id": chat_id,
                "title": first_message.splitlines()[0] if first_message else TEXT["new_chat"],
                "model": Path(path).name if path else ("Указать модель" if CHAT_LANG == "ru" else "Choose model"),
                "path": path,
            })
    state.chat_list = entries


@state.change("chat_id", "chat_messages", "pending_approval")
def _save_chat(**_):
    if not agent_enabled or state.chat_id not in _chats:
        return
    chat = _chats[state.chat_id]
    case = scenarios.current(chat)
    case["thread_id"] = _thread_id
    if _thread_id and _thread_id not in case.setdefault("threads", []):
        case["threads"].append(_thread_id)
    chat.update(messages=state.chat_messages, approval=state.pending_approval)
    _publish_chat_list()
    try:
        temporary = _history_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(
            {"active": state.chat_id, "chats": _chats}, ensure_ascii=False,
        ), encoding="utf-8")
        temporary.replace(_history_path)
    except (OSError, ValueError):
        logger.exception("Could not save GeoAgent chat history")


def _restore_chats():
    try:
        history = json.loads(_history_path.read_text(encoding="utf-8"))
        chats = history["chats"]
        current = history["active"]
        if current not in chats or any(
            not isinstance(chat, dict) for chat in chats.values()
        ):
            raise ValueError("Invalid chat history")
        _chats.update(chats)
        state.recentFiles = list(dict.fromkeys(
            chat["model_path"] for chat in reversed(chats.values()) if chat.get("model_path")
        ))
        _activate_chat(current)
        if chats[current].get("model_path"):
            state.user_request = chats[current]["model_path"]
            if not Path(state.user_request).is_file():
                state.modelPrompt = ("Файл модели не найден. Укажите новый путь или откройте другую модель."
                                     if CHAT_LANG == "ru" else "Model file missing. Locate it or open another model.")
    except FileNotFoundError:
        pass
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        logger.exception("Could not read GeoAgent chat history")
        _chats.clear()
    if not _chats:
        chat_id = uuid4().hex
        _chats[chat_id] = {}
        _activate_chat(chat_id)
    _publish_chat_list()


if agent_enabled:
    _restore_chats()


# ── Tool approvals (LangGraph interrupts) ─────────────────────────────────
#
# An optimization preview stays paused on its original thread until the user responds.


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
        label = key
        if optimization:
            label = TEXT["opt_labels"].get(key, key)
            value = TEXT["opt_values"].get(str(value), value)
            if key == "economics" and isinstance(value, dict):
                value = "\n".join(f"{TEXT['npv_labels'].get(name, name)}: {number}" for name, number in value.items())
        fields.append(
            {"key": key, "label": label, "value": str(value)}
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
        if isinstance(call, dict) and call.get("name") in _TOOL_NOTICES:
            call_id = call.get("id")
            name = call["name"]
            return (
                call_id if isinstance(call_id, str) else None,
                name,
                _TOOL_NOTICES.get(name, f"{name}…"),
            )
    return None, None, ""


def _append_message(role, text):
    "Append a chat message (reassign list so trame reacts)."
    message = {"role": role, "text": text}
    if role == "user":
        message["scenario"] = state.scenario_id
    state.chat_messages = [*state.chat_messages, message]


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


def _graph_input(text):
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


async def _consume(client, *, thread_id=None, assistant_id=None, **stream_kwargs):
    """Render updates for the active GeoAgent thread."""
    thread_id = thread_id if thread_id is not None else _thread_id
    assistant_id = assistant_id or ASSISTANT_ID
    assistant_idx = None
    answered = False
    announced = set()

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
        if state.chat_stopping:
            continue
        event = getattr(part, "event", "") or ""
        data = getattr(part, "data", None)
        if event == "metadata" and isinstance(data, dict):
            with state:
                state.chat_run_id = str(data.get("run_id") or "")
                state.chat_status = TEXT["working"]
            continue
        if event == "error":
            # A terminal graph error is not a dropped connection to LangGraph.
            detail = data.get("message", "") if isinstance(data, dict) else str(data)
            kind = data.get("error", "") if isinstance(data, dict) else ""
            _fail_request(_failure_message(detail, kind), retry="input" in stream_kwargs,
                          tools=bool(announced))
            return
        if event.startswith("custom") and isinstance(data, dict) and data.get("type") == "model_wait":
            with state:
                state.chat_status = TEXT["waiting_model"]
            continue
        request = _extract_interrupt(part)
        if request is not None:
            with state:
                state.pending_approval = {
                    **_build_approval(request),
                    "thread_id": thread_id,
                    "assistant_id": assistant_id,
                }
                _append_message("system", TEXT["approval_pending"])
            return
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
                state.chat_status = TEXT["working"]
                answered = False
                _append_message("system", notice)
                if tool_name == "run_forecast":
                    _forecast_notice_state["running"] = True
                    if _forecast_notice_state["result_pending"]:
                        _append_message("system", TEXT["states_applied"])
                        _forecast_notice_state.update(running=False, result_pending=False)
            continue
        answer = _extract_agent_text(part)
        if answer:
            answered = True
            with state:
                if assistant_idx is None:
                    _append_message("assistant", answer)
                    assistant_idx = len(state.chat_messages) - 1
                else:
                    msgs = list(state.chat_messages)
                    msgs[assistant_idx] = {"role": "assistant", "text": answer}
                    state.chat_messages = msgs
    if thread_id != _thread_id or state.chat_stopping:
        return
    # Declining a proposal can finish the workflow without another assistant message.
    if not answered and "input" in stream_kwargs:
        _fail_request(TEXT["no_answer"], retry=True, tools=bool(announced))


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


def _agent_client(timeout=_AGENT_TIMEOUT):
    return get_client(url=AGENT_URL, timeout=timeout)


def _error_detail(error):
    return str(error).strip() or type(error).__name__


def _failure_message(detail, kind=""):
    info = f"{kind} {detail}".lower()
    if "504" in info or "timeout" in info or "timed out" in info:
        return TEXT["timeout"] + (" (HTTP 504)" if "504" in info else "")
    if "no message from model" in info:
        return TEXT["no_answer"]
    return TEXT["agent_error"].format(error=detail or kind)


def _last_question():
    return next((i for i in reversed(range(len(state.chat_messages)))
                 if state.chat_messages[i]["role"] == "user"), None)


def _exclude_unfinished_turn():
    # A tool announcement or partial reply must not make a stopped turn replayable.
    index = _last_question()
    if index is not None:
        messages = state.chat_messages.copy()
        messages[index] = {**messages[index], "interrupted": True}
        state.chat_messages = messages


def _fail_request(message, *, retry, tools=False):
    global _thread_id
    with state:
        # A failed checkpoint can still contain unanswered tool calls.
        _thread_id = None
        state.chat_run_id = ""
        state.chat_busy = False
        state.chat_recovering = False
        state.chat_retry = retry
        _exclude_unfinished_turn()
        _append_message("system", message + (" " + TEXT["check_tools"] if tools else ""))


def _completed_history(history):
    """Only replay completed turns from the active scenario."""
    messages = []
    user = None
    for msg in history:
        if msg["role"] == "user":
            same_case = msg.get("scenario", "base") == state.scenario_id
            user = msg["text"] if same_case and not msg.get("interrupted") else None
        elif msg["role"] == "assistant" and user:
            messages.extend(({"role": "user", "content": user},
                             {"role": "assistant", "content": msg["text"]}))
            user = None
    return messages[-12:]


async def _recover_run():
    """Recover a dropped stream without starting a second run."""
    if not state.chat_recovering or state.chat_stopping or not _thread_id:
        return
    thread_id, run_id = _thread_id, state.chat_run_id
    show_answer = bool(run_id)
    client = _agent_client(timeout=5)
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
        snapshot = await client.threads.get_state(thread_id)
    except Exception as err:
        if thread_id != _thread_id or state.chat_stopping:
            return
        if getattr(getattr(err, "response", None), "status_code", None) == 404:
            _fail_request(TEXT["server_restarted"], retry=state.chat_retry, tools=True)
        else:
            _fail_request(TEXT["disconnected"], retry=state.chat_retry, tools=True)
        return
    if thread_id != _thread_id or state.chat_stopping or not state.chat_recovering:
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
        retry = state.chat_retry
        state.chat_retry = False
        if request is not None:
            state.pending_approval = {
                **_build_approval(request), "thread_id": thread_id,
                "assistant_id": ASSISTANT_ID,
            }
            _append_message("system", TEXT["reconnected_approval"])
        elif status in {"error", "timeout", "cancelled"}:
            message = TEXT["timeout"] if status == "timeout" else TEXT["reconnected_status"].format(status=status)
            _fail_request(message, retry=retry, tools=True)
        elif answer:
            message = {"role": "assistant", "text": answer}
            if state.chat_messages[-1:] != [message]:
                state.chat_messages = [*state.chat_messages, message]
        else:
            _append_message("system", TEXT["reconnected_status"].format(status=status))


async def _send(text="", *, retry=False):
    "Send the current input to GeoAgent and stream the reply."
    global _thread_id
    history = state.chat_messages
    if retry:
        if not state.chat_retry or state.pending_approval:
            return
        index = _last_question()
        if index is None:
            return
        text = history[index]["text"]
        history = history[:index]
    else:
        text = (text or "").strip()
    if (not text or state.chat_busy or state.editingModel
            or state.loading or state.simulating or state.optimizing):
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
        if not retry:
            _append_message("user", text)
            server.force_state_push("chat_input")
        else:
            question = {**state.chat_messages[index], "interrupted": False}
            state.chat_messages = [*history, question, *state.chat_messages[index + 1:]]
        state.chat_retry = False
        state.chat_status = TEXT["connecting"]
        state.chat_busy = True
        state.chat_run_id = ""

    thread_id = _thread_id
    submitted = False
    try:
        client = _agent_client()
        graph_input = _graph_input(text)
        if thread_id:
            try:
                await asyncio.wait_for(client.threads.get(thread_id), 5)
            except Exception as err:
                if getattr(getattr(err, "response", None), "status_code", None) != 404:
                    raise
                thread_id = _thread_id = None
        if _thread_id is None:
            thread = await asyncio.wait_for(client.threads.create(), 5)
            _thread_id = thread["thread_id"]
            _save_chat()
            _announced_tool_call_ids.clear()
            _forecast_notice_state.update(running=False, result_pending=False)
            graph_input["messages"][:0] = _completed_history(history)
        thread_id = _thread_id
        submitted = True
        await _consume(
            client, thread_id=thread_id, assistant_id=ASSISTANT_ID,
            input=graph_input,
        )
    except Exception as err:  # noqa: BLE001 - surface any transport error in chat
        if thread_id != _thread_id or state.chat_stopping:
            return
        logger.exception("GeoAgent request failed")
        if not submitted or getattr(getattr(err, "response", None), "status_code", None) == 404:
            _fail_request(TEXT["send_failed"].format(error=_error_detail(err)), retry=True)
            return
        with state:
            state.chat_recovering = bool(_thread_id)
            state.chat_status = TEXT["recovering"]
            state.chat_retry = True
            _append_message(
                "system", TEXT["send_failed"].format(error=_error_detail(err))
            )
    finally:
        with state:
            if not state.chat_stopping and not state.chat_recovering and thread_id == _thread_id:
                state.chat_busy = False


@asynchronous.task
async def chat_send(text):
    await _send(text)


@asynchronous.task
async def chat_retry(**kwargs):
    await _send(retry=True)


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
        or approval.get("assistant_id", ASSISTANT_ID) != ASSISTANT_ID
    ):
        with state:
            state.pending_approval = None
            _append_message("system", TEXT["approval_other_thread"])
        return
    thread_id = _thread_id
    assistant_id = ASSISTANT_ID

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
        server.force_state_push("chat_input")
        state.chat_status = TEXT["connecting"]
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
            _fail_request(TEXT["server_restarted"], retry=False)
            return
        state.chat_recovering = bool(_thread_id)
        with state:
            state.chat_status = TEXT["recovering"]
            _append_message(
                "system",
                TEXT["resume_failed"].format(error=_error_detail(err)),
            )
    finally:
        with state:
            if not state.chat_stopping and not state.chat_recovering and thread_id == _thread_id:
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
ctrl.chat_retry = chat_retry
ctrl.approval_accept = approval_accept
ctrl.approval_reject = approval_reject


# ── Result auto-pickup (artifact contract) ────────────────────────────────


def prepare_field_states(result, field, path):
    dimensions = tuple(
        int(value) for value in np.asarray(field.grid.dimens.values).reshape(-1)
    )
    try:
        current_well_names = list(field.wells.names)
    except (AttributeError, TypeError):
        current_well_names = []
    validated = load_field_states(
        AGENT_RESULT_DIR / "results",
        result,
        loaded_model_path=path,
        grid_dimensions=dimensions,
        actnum=field.grid.actnum,
        current_well_names=current_well_names,
    )
    return to_spatial_states(validated, grid_dimensions=dimensions, actnum=field.grid.actnum)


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
    try:
        staged = prepare_field_states(result, field, state.loadedModelPath)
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
    state.simulationResultDir = None
    remember_result("simulation", agent_run=result["run_id"])

    state.modelID += 1
    tab_move("3d")
    _append_result_applied_notice(result.get("workflow_id"))


# ── Commands from the agent ───────────────────────────────────────────────
#

def _apply_load_model(result):
    "Open the model the agent picked."
    data_file = result.get("data_file")
    if not data_file:
        _append_message("system", TEXT["load_no_path"])
        return None
    if state.loading or state.simulating or state.optimizing or state.editingModel:
        _append_message("system", TEXT["load_busy"])
        return None

    state.user_request = data_file
    state.activeTab = "home"
    _append_message("system", TEXT["load_started"].format(path=data_file))

    owner = _thread_id

    @asynchronous.task
    async def open_when_idle():
        chat_id = state.chat_id
        while state.chat_busy and state.chat_id == chat_id:
            await asyncio.sleep(0.1)
        if owner == _thread_id and state.chat_id == chat_id and _can_switch_chat() and state.user_request == data_file:
            ctrl.load_file_async()

    return open_when_idle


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
    tab_move("opt")
    _append_message(
        "system",
        TEXT["opt_filled"],
    )
    return None


def apply_result(result):
    """Route a manifest to its handler based on `type`.

    Returns a callable to invoke once the state lock is released, or None.
    """
    if not _thread_id or result.get("thread_id") != _thread_id or state.chat_stopping:
        return None
    if result.get("status") != "ok":
        _append_message("system", "⚠ " + result.get("message", TEXT["result_failed"]))
        return None

    handlers = {
        "field_states": _apply_field_states,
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
        if state.loading:
            await asyncio.sleep(0.5)
            continue
        with state:
            _refresh_files(activate=True)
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
                style="font-size: 12px; white-space: pre-wrap; overflow-wrap: anywhere;",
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
    "Chat alongside the loaded model."
    with html.Div(
        classes="gv-chat",
        raw_attrs=['role="region"', 'aria-label="GeoAgent"'],
    ):
        with vuetify.VCard(
            flat=True,
            classes="d-flex flex-column fill-height",
        ):
            client.ClientStateChange(value="chat_messages", trigger_on_create=True, change="window.gv?.chat()")
            with vuetify.VCardText(classes="gv-chat-messages", raw_attrs=['role="log"']):
                html.P(
                    TEXT["empty_state"],
                    v_if="chat_messages.length === 0",
                    classes="text-medium-emphasis",
                )
                with html.Div(
                    v_for="msg, i in chat_messages",
                    key="i",
                    raw_attrs=[":class=\"['gv-chat-message', 'gv-chat-' + msg.role]\""],
                ):
                    html.Div("{{ msg.text }}")

            render_approval_card()

            with html.Div(v_if="chat_busy", classes="gv-panel-bar text-body-2 text-medium-emphasis",
                          raw_attrs=['role="status"']):
                vuetify.VProgressCircular(indeterminate=True, color="primary", size=16, width=2)
                html.Span("{{ chat_status }}")
                vuetify.VBtn(
                    TEXT["stop"], v_if="chat_run_id", disabled=("chat_stopping",),
                    classes="ml-auto", click=ctrl.chat_stop, size="small", color="warning", variant="tonal",
                )
            vuetify.VBtn(
                TEXT["retry"], prepend_icon="mdi-refresh", size="small", variant="text",
                classes="align-self-center mb-2", color="primary", click=ctrl.chat_retry,
                v_if="chat_retry && !chat_busy && !pending_approval",
                disabled=("loading || simulating || optimizing || editingModel",),
            )

            with vuetify.VCardActions(classes="gv-composer"):
                # While an approval is pending the box answers it rather than
                # starting a second run, so the placeholder has to say so —
                # a silently repurposed input is how people approve the wrong
                # thing.
                vuetify.VTextField(
                    v_model=("chat_input",),
                    label=(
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
                        "loading || simulating || optimizing || editingModel || chat_busy || (pending_approval && "
                        "!pending_approval.allow_edit && "
                        "!pending_approval.allow_respond)",
                    ),
                    v_on_keyup_enter=(ctrl.chat_send, "[chat_input]"),
                )
                vuetify.VBtn(
                    icon="mdi-arrow-up", size="small",
                    variant="flat", color="primary",
                    title=TEXT["send"],
                    aria_label=TEXT["send"],
                    click=(ctrl.chat_send, "[chat_input]"),
                    disabled=("loading || simulating || optimizing || editingModel || chat_busy || !chat_input?.trim()",),
                )

            with html.Div(classes="gv-panel-bar text-caption text-medium-emphasis"):
                html.Span("GeoAgent")
                with html.Button(type="button", classes="gv-pro-info ml-auto",
                                 raw_attrs=['aria-labelledby="gv-pro-label"']):
                    with html.Span(id="gv-pro-label"):
                        html.Span(TEXT["pro_link"] + "\u00a0")
                        html.Span("GeoAgentPro", classes="text-primary")
                    with vuetify.VMenu(activator="parent", location="top end", offset=4,
                                       max_width=360, close_on_content_click=False):
                        with vuetify.VCard(classes="pa-4 text-body-2", border=True, elevation=2):
                            html.P(TEXT["pro_tasks"])


def render_chat_list():
    "Conversation picker for the Home chat."
    with html.Aside(
        classes="gv-chat-sidebar",
        raw_attrs=[f'aria-label="{TEXT["chats"]}"'],
    ):
        vuetify.VBtn(
            TEXT["new_chat"], variant="text", color="primary", prepend_icon="mdi-square-edit-outline",
            disabled=(_chat_locked,),
            click=new_chat,
        )
        with vuetify.VList(density="compact", disabled=(_chat_locked,)):
            with vuetify.VListItem(
                v_for="chat in chat_list", key="chat.id",
                active=("chat.id === chat_id",), color="primary",
                click=(select_chat, "[chat.id]"),
            ):
                vuetify.VListItemTitle("{{ chat.title }}")
                vuetify.VListItemSubtitle("{{ chat.model }}", title=("chat.path",))
