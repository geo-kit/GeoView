"Home page."
import os
import hashlib
from pathlib import Path
from glob import glob
import asyncio
import time
import vtk
import numpy as np

from vtkmodules.vtkRenderingCore import (
    vtkActor,
    vtkDataSetMapper,
)

from trame.widgets import html, vuetify3 as vuetify
from trame.app import asynchronous

from geocode import Field

from . import scenarios
from .agent_results import apply_staged_field_states, canonical_model_path
from .detach import tab_move
from .simulation import simulate, simulation_progress
from .config import CHAT_LANG, state, ctrl, FIELD, renderer, actor_names
from .common import reset_camera
from .view_3d import render_window
from .processing import (process_grid, prepare_slices, get_field_attributes,
                         get_field_meta, compute_initial_content, compute_total_rates,
                         get_simulation_dates, add_scalars, add_wells, add_faults)


USER_DIR = os.path.expanduser("~")

HOME_STYLE = """
.gv-model-row { display: flex; align-items: center; gap: 8px; }
.gv-model-row .v-text-field { min-width: 0; }
.gv-model-name {
    flex: auto;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-weight: 500;
}
.gv-model-paths, .gv-model-status {
    color: rgb(var(--v-theme-on-surface));
    background: rgb(var(--v-theme-surface));
    overflow: auto;
    max-height: 30dvh;
}
.gv-model-paths { margin-top: 8px; border: 1px solid var(--gv-border); }
.gv-model-status { margin-top: 8px; overflow-wrap: anywhere; font-size: 0.875rem; }
.gv-notice { padding: 4px 16px; border-bottom: 1px solid var(--gv-border); }
.gv-notice span { overflow-wrap: anywhere; max-height: 20dvh; overflow-y: auto; }
.gv-loaded .gv-model-status, .gv-loaded .gv-model-paths {
    position: absolute;
    inset: calc(100% + 4px) 0 auto;
    padding: 8px 16px;
    border: 1px solid var(--gv-border);
    border-radius: 8px;
}
.gv-view { position: relative; flex: 1; min-height: 0; container-type: inline-size; }
.gv-view-tools {
    position: absolute;
    left: 0;
    top: calc((100% - 66px) / 2);
    transform: translateY(-50%);
    max-height: calc(100% - 66px);
    overflow-y: auto;
}
.gv-view-tools .v-btn--icon { width: 32px; height: 32px; }
.gv-view-timeline {
    position: absolute;
    inset: auto 12px 8px;
    display: grid;
    grid-template-columns: 144px minmax(0, 1fr) 76px auto auto;
    align-items: center;
    gap: 8px;
    margin-inline: auto;
    max-width: 820px;
    padding: 8px;
    border-radius: 8px;
    background: rgb(var(--v-theme-surface));
}
@container (max-width: 430px) {
    .gv-view-timeline { grid-template-columns: minmax(0, 1fr) 76px auto auto; }
    .gv-view-timeline .v-slider { grid-row: 1; grid-column: 1 / -1; }
    .gv-view-tools { top: calc((100% - 112px) / 2); max-height: calc(100% - 112px); }
}
html { overflow-y: auto; }
.gv-workspace {
    --gv-border: rgba(var(--v-theme-on-surface), .12);
    --accent: rgb(var(--v-theme-primary));
    --selection: rgba(var(--v-theme-primary), .12);
    --surface: rgb(var(--v-theme-surface));
    --muted: rgba(var(--v-theme-on-surface), .62);
    --tint: rgba(var(--v-theme-on-surface), .055);
    background: var(--surface);
    height: 100dvh;
    display: flex;
    flex-direction: column;
    font: 14px/1.5 Roboto, sans-serif;
    overflow: hidden;
}
.gv-workspace .v-btn { text-transform: none; letter-spacing: normal; font-weight: 500; box-shadow: none; }
.gv-header, .gv-actions, .gv-tab-scroll, .gv-tab, .gv-panel-bar, .gv-file-row, .gv-file-row button {
    display: flex;
    align-items: center;
}
.gv-header { flex: none; padding: 0 12px; height: 56px; gap: 4px; border-bottom: 1px solid var(--gv-border); }
.gv-workspace:not(.gv-loaded) .gv-header { border: 0; }
.gv-brand { font-weight: 500; font-size: 20px; margin: 0 auto 0 4px; }
.gv-loaded .gv-brand { margin-right: 12px; }
.gv-loaded .gv-model-loader {
    position: relative;
    top: 0;
    left: 0;
    transform: none;
    flex: 1;
    width: auto;
    padding: 0 12px;
    min-width: 0;
    border-left: 1px solid var(--gv-border);
}
.gv-model-loader {
    position: absolute;
    top: 50%;
    left: 50%;
    width: min(620px, calc(100% - 32px));
    transform: translate(-50%,-50%);
    z-index: 4;
}
@keyframes dock-model { from { transform: translateY(calc(50dvh - 28px)); } }
.gv-loaded .gv-model-loader { animation: dock-model 260ms ease-out; }
.gv-model-loader h1 { font-size: 28px; text-align: center; font-weight: 550; margin-bottom: 24px; }
.gv-model-row .v-btn { font-size: 13px; border-radius: 8px; }
.gv-model-done { font-size: 13px; color: var(--muted); }
.gv-strip .gv-back { display: none; }
.gv-body, .gv-center, .gv-panel, .gv-history, .gv-chat-slot, .gv-chat {
    display: flex;
    position: relative;
    min-width: 0;
    min-height: 0;
    flex: 1;
}
.gv-history {
    flex: 0 0 clamp(156px, var(--gv-history, 18vw), min(28vw, 360px));
    background: rgba(var(--v-theme-primary), .035);
    border-right: 1px solid var(--gv-border);
}
.gv-collapsed .gv-history, .gv-expanded .gv-split .gv-center, .gv-expanded .gv-split .gv-history,
.gv-popup .gv-resize, .gv-expanded .gv-resize-panel, .gv-solo .gv-resize { display: none; }
.gv-center, .gv-panel, .gv-chat-sidebar { flex-direction: column; }
.gv-solo .gv-body { flex-direction: column; }
.gv-solo .gv-center { flex: none; }
.gv-panel { border-left: 1px solid var(--gv-border); }
.gv-center:has(.gv-chat-slot) + .gv-panel {
    flex: 0 0 clamp(300px, var(--gv-panel, 48vw), calc(100% - 300px - clamp(156px, var(--gv-history, 18vw), min(28vw, 360px))));
}
.gv-collapsed .gv-center:has(.gv-chat-slot) + .gv-panel { flex-basis: clamp(300px, var(--gv-panel, 56vw), 100% - 300px); }
.gv-expanded .gv-split .gv-body .gv-panel { flex: 1; }
.gv-resize { position: absolute; top: 0; bottom: 0; width: 8px; z-index: 3; cursor: col-resize; touch-action: none; }
.gv-resize-history { right: -4px; }
.gv-resize-panel { left: -4px; }
.gv-resize:is(:hover,:active) { background: linear-gradient(to right, transparent 3px, var(--muted) 3px 5px, transparent 5px); }
.gv-chat-sidebar { display: flex; width: 100%; padding: 12px 8px; gap: 12px; }
.gv-chat-sidebar .v-btn { justify-content: flex-start; padding-inline: 16px; }
.gv-chat-sidebar .v-list { overflow-y: auto; background: transparent; padding: 0; }
.gv-chat-sidebar .v-list-item { border-radius: 8px; padding-inline: 12px; }
.gv-chat-sidebar .v-list-item-title { font-size: 14px; }
.gv-chat-sidebar .v-list-item-subtitle { font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.gv-actions { flex: none; height: 48px; padding: 0 8px; gap: 4px; border-bottom: 1px solid var(--gv-border); }
.gv-tools { overflow-x: auto; scrollbar-width: thin; flex-wrap: wrap; height: auto; padding-block: 8px; }
.gv-tools .v-btn { font-size: 13px; min-width: 36px; padding: 0 8px; border-radius: 6px; }
.gv-chat > .v-card { flex: 1; border-radius: 0; }
.gv-chat .gv-chat-messages, .gv-composer, .gv-panel-bar {
    width: min(calc(100% - 32px), 740px);
    margin-inline: auto;
}
.gv-chat .gv-chat-messages {
    display: flex;
    flex-direction: column;
    flex: 1;
    min-height: 0;
    overflow: auto;
    gap: 20px;
    padding: 24px 4px;
    font: 15px/1.6 Roboto, sans-serif;
    letter-spacing: normal;
}
.gv-chat-messages p:only-child { margin: auto; text-align: center; font-size: 17px; }
.gv-chat-message { display: flex; flex: none; }
.gv-chat-message > div { white-space: pre-wrap; overflow-wrap: anywhere; }
.gv-chat-user { justify-content: flex-end; }
.gv-chat-user > div { max-width: 88%; padding: 8px 16px; border-radius: 10px; background: var(--selection); }
.gv-chat-system { font-size: 13px; color: var(--muted); }
.gv-chat .gv-composer { padding: 8px 12px; border-radius: 10px; border: 1px solid var(--gv-border); }
.gv-composer .v-field__outline { display: none; }
.gv-chat .gv-composer:focus-within { border-color: var(--accent); }
.gv-panel-bar { min-height: 48px; padding: 0 12px 8px; gap: 8px; }
.gv-pro-info { min-height: 32px; text-align: right; text-wrap: balance; text-underline-offset: 3px; }
.gv-pro-info:is(:hover, :focus-visible, [aria-expanded=true]) .text-primary { text-decoration: underline; }
.gv-tab-scroll { flex: 1; min-width: 0; overflow-x: auto; scrollbar-width: thin; gap: 4px; }
.gv-tab { gap: 8px; border-radius: 6px; padding: 6px 8px 6px 12px; cursor: grab; max-width: 220px; flex: none; }
.gv-tab button { width: 20px; height: 20px; color: var(--muted); border-radius: 4px; }
.gv-tab:hover, .gv-tab button:hover, .gv-file-row:hover { background: var(--tint); }
.gv-tab[aria-selected=true] { font-weight: 500; color: var(--accent); background: var(--selection); }
.gv-tab[aria-selected=true] button, .gv-strip .v-btn:hover, .gv-tools .v-btn:hover,
.gv-file-row .v-icon, .gv-preview a { color: var(--accent); }
.gv-drop .gv-strip { outline: 1px dashed currentColor; outline-offset: -2px; }
.gv-view { overflow: auto; }
.gv-3d, .gv-2d { overflow: hidden; }
.gv-script, .gv-opt { padding: 16px; }
.gv-view .v-container, .gv-view .v-col { min-width: 0; }
.gv-ts > .v-container, .gv-pvt > .v-container, .gv-opt > .v-container { display: flex; flex-direction: column; height: 100%; }
.gv-view .v-row:has(+ .gv-chart) { flex: none; gap: 4px; padding: 8px !important; }
.gv-view .v-row:has(+ .gv-chart) > .v-col { flex: 1 0 108px; }
.gv-view .v-row:has(+ .gv-chart) > .v-col:first-child { flex-basis: 140px; }
.gv-chart { flex: 1; min-height: 240px; }
.gv-files { overflow: auto; padding: 8px 16px; width: 100%; }
.gv-scenario-select { max-width: min(25vw, 260px); }
.gv-scenario-select .v-btn__content { min-width: 0; }
.gv-case-heading, .gv-case, .gv-download-case { display: flex; align-items: center; gap: 10px; }
.gv-case-heading { justify-content: space-between; padding: 12px 8px; }
.gv-case-heading h3 { font-size: 15px; font-weight: 500; }
.gv-case { width: 100%; text-align: left; padding: 10px; border-radius: 6px; }
.gv-case strong { font-weight: 500; overflow-wrap: anywhere; }
.gv-case .text-right { margin-left: auto; font-size: 13px; }
.gv-case small { display: block; color: var(--muted); }
.gv-case:hover { background: var(--tint); }
.gv-case[aria-pressed=true] { color: var(--accent); background: var(--selection); }
.gv-input-file { display: flex; align-items: center; gap: 8px; padding: 6px 8px; width: 100%; text-align: left; }
.gv-input-file:hover { background: var(--tint); }
.gv-input-file[aria-expanded=true] { color: var(--accent); background: var(--tint); }
.gv-input-file span { flex: 1; overflow-wrap: anywhere; }
.gv-editor { display: grid; gap: 8px; padding: 8px 0; }
.gv-editor textarea { width: 100%; min-width: 0; height: 32vh; padding: 8px; font: 13px/1.5 monospace;
    resize: vertical; border: 1px solid var(--gv-border); border-radius: 4px; white-space: pre; }
.gv-editor .gv-actions { flex-wrap: wrap; justify-content: flex-end; }
.gv-upload { position: relative; margin-right: auto; color: var(--accent); font-size: 13px; }
.gv-upload input { position: absolute; inset: 0; width: 100%; opacity: 0; cursor: pointer; }
.gv-upload:focus-within { outline: 1px solid var(--accent); }
.gv-case-form { display: grid; gap: 14px; padding: 12px 8px; }
.gv-panel .gv-download-case { padding: 12px 8px 20px; color: var(--accent); font-size: 13px; border-bottom: 1px solid var(--gv-border); }
.gv-file-row { padding: 0 12px; gap: 16px; border-radius: 8px; }
.gv-file-row button { flex: 1; gap: 12px; padding: 12px 0; min-width: 0; text-align: left; overflow-wrap: anywhere; }
.gv-panel a { color: inherit; text-decoration: none; }
.gv-preview { position: absolute; inset: 48px 0 0; display: flex; flex-direction: column; }
.gv-preview .gv-actions { padding: 0 16px; }
.gv-preview iframe, .gv-image { flex: 1; border: 0; overflow: auto; }
.gv-image img { width: 100%; display: block; margin-inline: auto; }
@media(max-width: 900px) {
    .gv-model-done { display: none; }
    .gv-strip .gv-back { display: inline-grid; }
    .gv-strip .gv-expand { display: none; }
    .gv-history { position: absolute; inset: 0 auto 0 0; width: 224px; z-index: 5; background: var(--surface); }
    .gv-workspace .gv-body .gv-panel { flex: 1; }
    .gv-split:not(.gv-solo) .gv-center { display: none; }
    .gv-resize { display: none; }
}
@media(max-width: 660px) {
    .gv-header { height: auto; min-height: 56px; padding: 4px; }
    .gv-loaded .gv-brand, .gv-loaded .gv-model-name, .gv-model-done { display: none; }
    .gv-loaded .gv-model-loader { border: none; padding: 0; }
    .gv-model-row { flex-wrap: wrap; }
    .gv-model-row .v-btn { padding-inline: 8px; font-size: 12px; }
    .gv-loaded .gv-model-row:has(input) { background: var(--surface); position: fixed; inset: 0 0 auto; padding: 12px; z-index: 10; }
}
@media(prefers-reduced-motion: reduce) {
    .gv-model-loader { animation: none !important; }
}
"""

state.user_request = USER_DIR
state.dirList = []
state.pathIndex = None
state.updateDirList = True
state.initialDirState = True
state.showDirList = False
state.recentFiles = []
state.loading = False
state.simulating = False
state.simulationStatus = ""
state.editingModel = False
state.modelPrompt = ""
state.showHistory = False
state.errMessage = ''
state.loadFailed = False
state.loadedModelPath = None
state.simulationResultDir = None
state.simulationFailed = False
state.modelID = 0

state.field_attrs = []
state.activeField = None
state.wellnames = []
state.dimens = [0, 0, 0]
state.max_timestep = 0
state.stateDate = None
state.startDate = None
state.lastDate = None
state.data1d = []
state.tables = []
state.i_cells = []
state.j_cells = []
state.k_cells = []
state.i_slice = [0, 0]
state.i_slice_0 = state.i_slice_1 = 0
state.j_slice = [0, 0]
state.j_slice_0 = state.j_slice_1 = 0
state.k_slice = [0, 0]
state.k_slice_0 = state.k_slice_1 = 0
state.field_slice = [0, 0]
state.field_slice_0 = state.field_slice_1 = 0
state.field_slice_min = 0
state.field_slice_max = 0
state.n_field_steps = 100
state.field_slice_step = 0
state.show_well_blocks = False
state.total_cells = 0
state.active_cells = 0
state.units = 0
state.pore_volume = 0
state.num_wells = 0
state.fluids = None
state.total_oil_production = 0
state.total_wat_production = 0
state.total_gas_production = 0
state.components_attrs = {
    'grid': [],
    'rock': [],
    'states': [],
    'tables': [],
    'wells': [],
    'faults': [],
    'aquifers': [],
    }
state.units1 = ''
state.units2 = ''
state.units3 = ''
state.units4 = ''
state.units5 = ''

state.pore_vol = 0
state.oil_vol = 0
state.wat_vol = 0
state.gas_vol = 0

def filter_path(path):
    "True if path is a directory or has .data or .hdf5 extension."
    if os.path.isdir(path):
        return True
    _, ext = os.path.splitext(path)
    return ext.lower() in ['.data', '.hdf5']

def select_path(path):
    "Use a path picked from completions or recent files."
    state.updateDirList = True
    state.showHistory = False
    state.user_request = path + os.sep if os.path.isdir(path) else path
    state.pathIndex = None

@state.change("user_request")
def get_path_variants(user_request, **kwargs):
    "Collect and filter paths."
    _ = kwargs
    if state.loading or state.simulating:
        return
    state.showHistory = False
    state.loadFailed = False
    _, ext = os.path.splitext(user_request or "")
    state.showDirList = bool(user_request) and not state.initialDirState and ext.lower() not in (".data", ".hdf5")
    if not state.showDirList:
        return
    if state.updateDirList:
        state.dirList = [p for p in glob(user_request + "*") if filter_path(p)]

def _digest(path):
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _read_model(path):
    field = Field(path)
    try:
        field.load()
    except AttributeError as err:
        if field.grid.dimens is not None:
            raise
        raise ValueError(
            "Не найдены размеры сетки. Проверьте основной файл модели и подключённые INCLUDE."
            if CHAT_LANG == "ru" else "Missing grid dimensions. Check the main deck and its INCLUDE files."
        ) from err
    return field


def _load_error(err):
    if isinstance(err, scenarios.InvalidInclude):
        return (f"В «{err}» обнаружена таблица вместо данных модели. Проверьте INCLUDE или выберите исходную модель."
                if CHAT_LANG == "ru" else f"Table found in {err}. Check the INCLUDE or select the original model.")
    if isinstance(err, FileNotFoundError) and err.filename:
        name = Path(err.filename).name
        return f"Не найден файл «{name}»." if CHAT_LANG == "ru" else f"File not found: {name}."
    return str(err)


def _same_grid(first, second):
    if first is None or type(first.grid) is not type(second.grid):
        return False
    grid = second.grid
    return (first.grid.attributes == grid.attributes
            and all(np.array_equal(values, getattr(grid, key)) for key, values in first.grid.items()))


def _restore_dynamics(field):
    states, wells = FIELD["baseline"]
    for key in field.states.attributes:
        if key not in states:
            setattr(field.states, key, None)
    for key, value in states.items():
        setattr(field.states, key, value)
    field.wells.results = wells
    update_dynamics(field)


def reset_workspace(field, *, new_geometry=False, keep_tabs=False):
    from .optimization import reset_optimization

    state.anim_running = False
    state.activeStep = 0
    if not new_geometry:
        _restore_dynamics(field)
    reset_optimization()
    state.simulationFailed = False
    state.simulationResultDir = None
    state.modelID += 1
    if keep_tabs:
        return
    state.mainTabs = []
    state.activeTab = "home"
    state.windows = {}


def _install_model(field, digest):
    previous = FIELD.get("model")
    FIELD["model"] = field
    try:
        process_field(field, reuse_grid=_same_grid(previous, field))
    except Exception:
        FIELD["model"] = previous
        if previous is not None:
            process_field(previous)
        raise
    FIELD["model_copy"] = None
    FIELD["model_digest"] = digest
    if state.agentMode:
        # Simulations replace these arrays. Keep only the original deck's dynamics.
        FIELD["baseline"] = dict(field.states.items()), field.wells.results


def _apply_saved_results(field, directory, simulation, opt):
    from . import agent_chat, optimization

    if simulation is not None:
        try:
            if directory:
                apply_simulation(field, simulation)
                state.simulationResultDir = directory
            else:
                apply_staged_field_states(field, simulation, update_dynamics)
        except Exception:
            _restore_dynamics(field)
            raise
    if opt:
        for key in optimization.OPT_FIELDS:
            setattr(state, key, opt["inputs"][key])
        optimization.show_optimization(agent_chat.calculation_dir(opt["run_id"]), opt["wall_time"])
        opt.setdefault("gain", round(state.opt_improvement, 1))


@asynchronous.task
async def load_file_async():
    """Stage the requested deck before replacing the active workspace."""
    if (not state.user_request or state.loading or state.simulating or state.optimizing or state.chat_busy
            or (state.loadedModelPath and state.pending_approval)):
        return
    await open_workspace(state.user_request)


async def open_workspace(base_path, uid=None, case=None):
    from . import agent_chat

    with state:
        state.loading = True
        state.showHistory = state.showDirList = state.loadFailed = False
        state.anim_running = False

    warnings = []
    scenario_warning = ""
    try:
        base_path = str(Path(base_path).expanduser().resolve(strict=True))
        chat_id = state.chat_id
        if uid is None:
            base_digest = await asyncio.to_thread(_digest, base_path) if state.agentMode else None
            chat_id = agent_chat.chat_for_model(base_path, base_digest) if state.agentMode else None
            case = agent_chat.scenario_for_chat(chat_id)
        else:
            base_digest = FIELD["base_digest"]
        path = case.get("path", base_path)
        try:
            inputs = await asyncio.to_thread(scenarios.inspect_inputs, path) if state.agentMode else None
            if case.get("path") and case.get("digest") and inputs.digest != case["digest"]:
                raise ValueError("Файлы сценария изменились." if CHAT_LANG == "ru" else "Scenario inputs changed.")
        except (OSError, ValueError) as err:
            # A broken child should not prevent reopening its conversation.
            if uid is not None or not case.get("path"):
                raise
            base = agent_chat.scenario_for_chat(chat_id, base=True)
            if base is case:
                raise
            case_name = case["name"]
            path, case = base_path, base
            inputs = await asyncio.to_thread(scenarios.inspect_inputs, path)
            scenario_warning = (f"Открыт базовый вариант вместо «{case_name}». " if CHAT_LANG == "ru"
                                else f"Opened the base case instead of {case_name}. ") + _load_error(err)
        if case.get("digest") and inputs.digest != case["digest"]:
            if uid is not None or agent_chat.selecting_chat() or scenario_warning:
                raise ValueError("Изменились файлы сценария. Откройте модель отдельно."
                                 if CHAT_LANG == "ru" else "Scenario inputs changed. Open the model separately.")
            chat_id, case = None, {}
        reuse = (state.agentMode and state.loadedModelPath and FIELD["inputs"].digest == inputs.digest
                 and canonical_model_path(state.loadedModelPath) == canonical_model_path(path))
        field = FIELD["model"] if reuse else await asyncio.to_thread(_read_model, path)
        directory, simulation = None, None
        if case.get("simulation"):
            try:
                directory, simulation = await asyncio.to_thread(
                    agent_chat.read_chat_simulation, field, path, case)
            except Exception as err:
                warnings.append(str(err))

        digest = base_digest if path == base_path else await asyncio.to_thread(_digest, path)
        with state:
            if not reuse:
                _install_model(field, digest)
            FIELD["inputs"] = inputs
            FIELD["base_digest"] = base_digest
            FIELD["base_path"] = base_path
            reset_workspace(field, new_geometry=not reuse, keep_tabs=uid is not None)
            try:
                _apply_saved_results(field, directory, simulation, case.get("optimization"))
            except Exception as err:
                warnings.append(str(err))

            if base_path not in state.recentFiles:
                state.recentFiles = state.recentFiles + [base_path]
            state.user_request = base_path
            state.loadedModelPath = path
            if uid is not None:
                case["digest"] = inputs.digest
                agent_chat.commit_scenario(uid, case)
            elif state.agentMode:
                agent_chat.bind_model(chat_id, base_path, restore_base=bool(scenario_warning))
                state.scenario_error = scenario_warning
            else:
                tab_move("3d")
            state.errMessage = ""
            if warnings:
                state.simulationFailed = True
                state.errMessage = ("Не удалось восстановить расчёт. " if CHAT_LANG == "ru"
                                    else "Could not restore results. ") + " ".join(warnings)
            state.editingModel = False
    except Exception as err:
        with state:
            if agent_chat.selecting_chat() and state.loadedModelPath:
                # Resume the previous workspace on a failed history selection.
                agent_chat.cancel_selection()
                state.user_request = FIELD["base_path"]
                state.editingModel = False
                state.scenario_error = ("Не удалось открыть чат. " if CHAT_LANG == "ru"
                                        else "Could not open chat. ") + _load_error(err)
            elif uid is not None:
                state.scenario_error = _load_error(err)
            else:
                state.errMessage = _load_error(err)
                state.loadFailed = True
    finally:
        with state:
            state.loading = False

ctrl.load_file_async = load_file_async

def process_field(field, *, reuse_grid=False):
    "Prepare field data for visualization."
    for name in actor_names.__dict__.values():
        if name in FIELD:
            renderer.RemoveActor(FIELD[name])

    render_window.Render()
    reset_camera()
    ctrl.view_update()

    process_grid(field, reuse_grid=reuse_grid)
    prepare_slices()
    get_field_attributes(field)
    get_field_meta(field)

    compute_initial_content(field)
    compute_total_rates(field)
    get_simulation_dates(field)

    add_scalars()
    add_wells(field)
    add_faults(field)

    render_window.Render()
    reset_camera()
    ctrl.view_update()
    ctrl.default_view()

def update_dynamics(field):
    "Update dynamic data."
    get_field_attributes(field)
    compute_initial_content(field)
    compute_total_rates(field)
    get_simulation_dates(field)

def make_empty_grid():
    "Init variables."
    grid = vtk.vtkUnstructuredGrid()

    mapper = vtkDataSetMapper()
    mapper.SetInputData(grid)
    mapper.SetScalarRange(0, 1)

    actor = vtkActor()
    actor.SetMapper(mapper)

    renderer.AddActor(actor)
    renderer.ResetCamera()

    FIELD[actor_names.main] = actor
    FIELD['grid'] = grid

def change_model():
    state.editingModel = True
    state.showDirList = state.showHistory = False
    if state.agentMode:
        state.modelPrompt = ("Другая модель откроется в новом чате." if CHAT_LANG == "ru"
                             else "A different model opens in a new chat.")


def cancel_model_change():
    from .agent_chat import cancel_selection

    if not state.loading:
        cancel_selection()
        state.editingModel = state.loadFailed = False
        state.showDirList = state.showHistory = False
        state.user_request = state.loadedModelPath if not state.agentMode else FIELD["base_path"]


def on_keydown(key_code):
    "Autocomplete path input."
    if state.loading or state.simulating:
        return
    state.initialDirState = False
    if key_code == "Escape":
        state.showDirList = state.showHistory = False
        if state.loadedModelPath:
            cancel_model_change()
        return
    if key_code in ("ArrowDown", "ArrowUp") and not state.dirList:
        return
    state.showDirList = True
    if key_code == 'ArrowDown':
        if state.pathIndex is None:
            state.pathIndex = 0
        else:
            state.pathIndex = (state.pathIndex + 1) % len(state.dirList)
        state.updateDirList = False
        state.user_request = state.dirList[state.pathIndex]
        return
    if key_code == 'ArrowUp':
        if state.pathIndex is None:
            state.pathIndex = -1
        else:
            state.pathIndex = (state.pathIndex - 1) % len(state.dirList)
        state.updateDirList = False
        state.user_request = state.dirList[state.pathIndex]
        return
    if key_code == "Enter":
        state.updateDirList = True
        _, ext = os.path.splitext(state.user_request or "")
        if ext.lower() in ['.data', '.hdf5']:
            ctrl.load_file_async()
            return
        if state.pathIndex is None:
            state.pathIndex = 0
        if state.pathIndex < len(state.dirList):
            path = state.dirList[state.pathIndex]
            if os.path.isdir(path):
                path += os.sep
            state.user_request = path
            state.pathIndex = None
        return
    state.updateDirList = True

async def submit_simulation_task(path, directory):
    # Julia already runs in its own process. Propagate failures directly to the UI.
    task = asyncio.create_task(asyncio.to_thread(simulate, path, directory))
    start = time.monotonic()
    while not task.done():
        await asyncio.wait([task], timeout=1)
        if task.done():
            break
        progress = simulation_progress(directory or Path(path).parent / "result")
        if progress == "running":
            label = "Идёт расчёт" if CHAT_LANG == "ru" else "Simulating"
        elif progress:
            label = ("Шаг " if CHAT_LANG == "ru" else "Step ") + progress
        else:
            label = "Подготовка расчёта" if CHAT_LANG == "ru" else "Preparing simulation"
        elapsed = int(time.monotonic() - start)
        with state:
            state.simulationStatus = f"{label} · {elapsed // 60}:{elapsed % 60:02d}"
    return await task


def fill_unsimulated(data):
    "Fill cells skipped by the simulator with the timestep mean."
    means = np.nanmean(data, axis=1)
    nan_t, nan_c = np.where(np.isnan(data))
    data[nan_t, nan_c] = means[nan_t]
    return data

def apply_simulation(field, results):
    # Results are natural-grid arrays with NaN outside the simulator's
    # active set, which can be smaller than the model's ACTNUM.
    actnum_flat = np.asarray(field.grid.actnum).ravel(order='F').astype(bool)

    field.states.pressure = fill_unsimulated(results['pressure'][:, actnum_flat])
    for k, v in results['saturations'].items():
        setattr(field.states, k, fill_unsimulated(v[:, actnum_flat]))

    new_attrs = ['PRESSURE',] + list(results['saturations'].keys())
    for k in field.states.attributes:
        if k not in new_attrs:
            setattr(field.states, k, None)

    field.states.to_spatial()

    field.wells.results = results['welldata']

    update_dynamics(field)


async def check_inputs():
    if state.agentMode:
        inputs = FIELD["inputs"]
        if (await asyncio.to_thread(scenarios.inspect_inputs, inputs.deck)).digest != inputs.digest:
            raise ValueError("Файлы модели изменились. Загрузите её заново." if CHAT_LANG == "ru"
                             else "Input files changed. Reload the model.")


@asynchronous.task
async def simulate_async():
    from . import agent_chat

    if state.loading or state.simulating or state.optimizing or state.editingModel:
        return
    with state:
        state.simulating = True
        state.simulationStatus = "Запуск Julia…" if CHAT_LANG == "ru" else "Starting Julia…"
        state.scenario_error = ""
        state.simulationFailed = False
    try:
        if state.loadedModelPath is None:
            raise ValueError("Model is not loaded.")
        await check_inputs()
        case_dir, results = await submit_simulation_task(state.loadedModelPath, agent_chat.calculation_dir())
        await check_inputs()
        with state:
            apply_simulation(FIELD["model"], results)
            state.modelID += 1
            state.simulationResultDir = case_dir
            agent_chat.remember_result("simulation", run_id=Path(case_dir).name)
            tab_move("3d")
            state.errMessage = ""
    except Exception as err:
        with state:
            state.errMessage = _load_error(err)
            state.simulationFailed = True
    finally:
        with state:
            state.simulating = False

ctrl.simulate_async = simulate_async

def render_model_loader():
    ru = CHAT_LANG == "ru"
    with html.Section(classes="gv-model-loader"):
        with html.Div(v_if="!loadedModelPath || editingModel"):
            html.H1(
                "{{ loading ? 'Загрузка модели…' : 'Открыть модель' }}" if ru else
                "{{ loading ? 'Loading model…' : 'Open a reservoir model' }}",
                v_if="!loadedModelPath || creatingChat", raw_attrs=['aria-live="polite"'],
            )
            with html.Div(classes="gv-model-row"):
                vuetify.VTextField(
                    id="gv-model-path",
                    v_model=("user_request",),
                    label="Путь к модели" if ru else "Model path",
                    variant="outlined",
                    density="compact",
                    hide_details=True,
                    clearable=True,
                    autofocus=True,
                    disabled=("loading || simulating",),
                    keydown=(on_keydown, "[$event.code]"),
                    __events=["keydown"],
                )
                vuetify.VBtn(
                    icon="mdi-history", variant="text", size="small",
                    title="Недавние файлы" if ru else "Recent files", aria_label="Недавние файлы" if ru else "Recent files",
                    active=("showHistory",),
                    disabled=("loading || simulating",),
                    click="showHistory = !showHistory",
                )
                vuetify.VBtn(
                    "Загрузить" if ru else "Load model", color="primary", variant="flat",
                    loading=("loading",),
                    disabled=("!user_request || simulating",),
                    click=ctrl.load_file_async,
                )
                vuetify.VBtn(
                    icon="mdi-close", variant="text", size="small",
                    title="Закрыть" if ru else "Close model picker", aria_label="Закрыть" if ru else "Close model picker",
                    v_if="loadedModelPath", disabled=("loading",),
                    click=cancel_model_change,
                )
            html.Div("{{ modelPrompt }}", classes="gv-model-status", raw_attrs=['role="status"'],
                     v_if="modelPrompt && !loading && !loadFailed && !showHistory && !showDirList")
            with vuetify.VList(
                v_if="!loading && (showHistory || (showDirList && dirList.length))",
                classes="gv-model-paths",
                density="compact",
            ):
                vuetify.VListItem("Нет недавних файлов" if ru else "No recent files", v_if="showHistory && !recentFiles.length")
                vuetify.VListItem(
                    v_for="item in (showHistory ? recentFiles : dirList)",
                    key="item", title=("item",),
                    active=("!showHistory && item === user_request",),
                    click=(select_path, "[item]"),
                )

        with html.Div(
            classes="gv-model-row",
            v_show="loadedModelPath && !editingModel",
        ):
            html.Strong(
                r"{{ agentMode ? scenario_base : loadedModelPath?.split(/[\\/]/).pop() }}",
                title=("loadedModelPath",),
                classes="gv-model-name",
            )
            with vuetify.VBtn(v_if="agentMode", variant="text", classes="gv-scenario-select",
                              append_icon="mdi-chevron-down", color="primary",
                              disabled=("loading || chat_busy || simulating || optimizing || !!pending_approval",)):
                html.Span("{{ scenario_name }}", classes="text-truncate")
                with vuetify.VMenu(activator="parent"):
                    with vuetify.VList(density="compact"):
                        vuetify.VListItem(v_for="item in scenarios", title=("item.name",), key="item.id",
                                          active=("scenario_id === item.id",), color="primary",
                                          click=(ctrl.switch_scenario, "[item.id]"))
                        vuetify.VListItem(title="Все сценарии" if ru else "All scenarios",
                                          prepend_icon="mdi-folder-outline", click="trigger('tab_move', ['artifacts'])")
            html.Div(
                "Расчёт завершён" if ru else "Simulation complete",
                v_if="simulationResultDir && !loading && !simulating && !editingModel",
                classes="gv-model-done",
                raw_attrs=['role="status"'],
            )
            vuetify.VBtn(
                "Сменить модель" if ru else "Change model", variant="text",
                disabled=("loading || simulating || optimizing || chat_busy || !!pending_approval",),
                click=change_model,
            )
            vuetify.VBtn(
                "Рассчитать" if ru else "Simulate", color="primary", variant="tonal",
                disabled=("loading || simulating || optimizing || chat_busy || !!pending_approval",),
                loading=("simulating",), click=ctrl.simulate_async,
            )

        with html.Span(classes="d-sr-only", raw_attrs=['role="status"']):
            html.Span("Загрузка модели…" if ru else "Loading model…", v_if="loading && loadedModelPath")
        html.Div(
            "{{ errMessage }}",
            v_if="loadFailed && (editingModel || !loadedModelPath) && !loading",
            classes="gv-model-status text-error",
            raw_attrs=['role="alert"'],
        )
