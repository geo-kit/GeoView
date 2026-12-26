"App layout."
from importlib.util import find_spec
from pathlib import Path
import os
import signal
import subprocess
import sys

from trame.widgets import html, client, vuetify3 as vuetify
from trame.ui.vuetify3 import VAppLayout

if find_spec("geocode") is None:
    sys.path.append(str(Path(__file__).resolve().parents[2] / "GeoCode"))

from .src.agent_setup import check_agent_directory, configure_agent, load_env_file
from .src.config import (
    AGENT_DIR, AGENT_RESULT_DIR, TAB, WIN, CHAT_LANG,
    args, agent_enabled, server, state, ctrl)
from .src.home import HOME_STYLE, render_model_loader, make_empty_grid
from .src.view_3d import render_3d
from .src.view_2d import render_2d
from .src.view_1d import render_ts, render_pvt
from .src.common import reset_camera
from .src.info import render_info
from .src.script import render_script
from .src.help import render_help
from .src.agent_chat import render_chat_list, render_chat_panel, watch_agent_results
from .src.optimization import render_optimization
from .src.detach import render_detach_support
from .src.artifacts import render_artifacts

RU = CHAT_LANG == "ru"
TABS = {
    "3d": "3D", "2d": "2D", "ts": "1D", "artifacts": "Артефакты" if RU else "Artifacts",
    "pvt": "PVT/RP", "info": "Сведения" if RU else "Info",
    "opt": "Оптимизация" if RU else "Optimization", "script": "Скрипт" if RU else "Script",
}
DETACHED = f"!!{WIN}"
OPEN = f"({TAB} && {TAB} !== 'home')"
if not agent_enabled:
    del TABS["artifacts"]
WINDOW_TABS = f"({WIN} ? windows[{WIN}]?.tabs || [] : mainTabs)"
state.viewLabels = TABS


def icon(name, title, action, **kwargs):
    vuetify.VBtn(icon="mdi-" + name, title=title, aria_label=title, size="small",
                 variant="text", click=action, **kwargs)


def render_tools():
    with html.Div(classes="gv-actions gv-tools", v_if="activeTab === 'home'"):
        for key, label in TABS.items():
            vuetify.VBtn(label, variant="text", size="small",
                         click=f"trigger('tab_move', ['{key}'])")


def render_strip():
    with html.Div(classes="gv-strip gv-actions"):
        icon("arrow-left", "К чату" if RU else "Back to chat", "activeTab = 'home'",
             classes="gv-back", v_if=f"!{DETACHED} && agentMode")
        with html.Div(classes="gv-tab-scroll", raw_attrs=['role="tablist"']):
            with html.Div(v_for=f"tab in {WINDOW_TABS}", key="tab", classes="gv-tab", raw_attrs=[
                'draggable="true"', ':data-tab="tab"', 'role="tab"', 'tabindex="0"',
                f':aria-selected="{TAB} === tab"',
                '@dragstart="window.gv.dragStart(tab, $event)"',
                f"""@click="trigger('tab_move', [tab, {WIN} || 'main'])" """,
                f"""@keydown.enter.self="trigger('tab_move', [tab, {WIN} || 'main'])" """,
            ]):
                html.Span("{{ viewLabels[tab] || fileLabels[tab] }}", classes="text-truncate",
                          title=("viewLabels[tab] || fileLabels[tab]",))
                with html.Button(title="Закрыть" if RU else "Close",
                                 raw_attrs=["""@click.stop="trigger('tab_close', [tab])" """]):
                    vuetify.VIcon("mdi-close", size=15)
        title = "Добавить вкладку" if RU else "Add tab"
        with vuetify.VBtn(icon=True, variant="text", size="small", title=title, aria_label=title,
                          v_if=f"Object.keys(viewLabels).some(k => !{WINDOW_TABS}.includes(k))"):
            vuetify.VIcon("mdi-plus")
            with vuetify.VMenu(activator="parent", location="bottom end"):
                with vuetify.VList(density="compact"):
                    for key, label in TABS.items():
                        vuetify.VListItem(title=label, v_if=f"!{WINDOW_TABS}.includes('{key}')",
                                          click=f"trigger('tab_move', ['{key}', {WIN} || 'main'])")
        icon("arrow-expand", "Развернуть / свернуть" if RU else "Expand / restore",
             "window.gv.expand()", classes="gv-expand", v_if=f"!{DETACHED} && agentMode")
        icon("open-in-new", "В отдельное окно" if RU else "Pop out",
             f"window.gv.open({TAB})", v_if=f"!{DETACHED} || {WINDOW_TABS}.length > 1")
        icon("dock-window", "Вернуть вкладки" if RU else "Dock tabs",
             "window.gv.dock()", v_if=DETACHED)


def divider(key):
    html.Div(classes=f"gv-resize gv-resize-{key}", raw_attrs=[
        'role="separator"', 'aria-orientation="vertical"',
        f"""@pointerdown.prevent="window.gv.resize($event, '{key}')" """,
    ])


def render_workspace():
    with html.Div(classes="gv-workspace", raw_attrs=[
        f""":class="{{ 'gv-loaded': loadedModelPath && !creatingChat, 'gv-popup': {DETACHED}, 'gv-split': {OPEN}, 'gv-solo': !agentMode }}" """,
    ]):
        with html.Header(classes="gv-header", v_if=f"!{DETACHED}"):
            html.Strong("GeoView", classes="gv-brand")
            vuetify.VBtn("Чаты" if RU else "Chats", variant="text", size="small", classes="mr-1",
                         title="Показать или скрыть чаты" if RU else "Show or hide chats",
                         click="window.gv.history()", v_if="agentMode && loadedModelPath && !creatingChat")
            render_model_loader()
            icon("theme-light-dark", "Сменить тему" if RU else "Switch theme", ctrl.change_theme)
            with vuetify.VBtn(icon=True, variant="text", size="small", title="Помощь" if RU else "Help"):
                vuetify.VIcon("mdi-help-circle-outline")
                with vuetify.VOverlay(activator="parent", location_strategy="connected"):
                    render_help()
        with html.Div(classes="gv-actions gv-notice", v_if="simulating", raw_attrs=['role="status"']):
            html.Span("{{ simulationStatus }}")
        with html.Div(classes="gv-actions gv-notice text-error", raw_attrs=['role="alert"'],
                      v_if="loadedModelPath && !editingModel && !loading && !simulating && "
                           "(scenario_error || ((loadFailed || simulationFailed) && errMessage))"):
            html.Span("{{ scenario_error || errMessage }}", classes="mr-auto")
            icon("close", "Скрыть сообщение" if RU else "Dismiss message",
                 "scenario_error ? (scenario_error = '') : (loadFailed = simulationFailed = false)")
        with html.Div(classes="gv-body", v_show="!creatingChat", v_if="loadedModelPath"):
            with html.Div(classes="gv-history", v_if=f"agentMode && !{DETACHED}"):
                render_chat_list()
                divider("history")
            with html.Div(classes="gv-center", v_if=f"!{DETACHED}"):
                render_tools()
                with html.Div(v_if="agentMode", classes="gv-chat-slot"):
                    render_chat_panel()
            with html.Section(classes="gv-panel", v_if=OPEN):
                divider("panel")
                render_strip()
                # Keep the VTK canvas mounted while its tab is in this window.
                with html.Div(v_if=f"{WINDOW_TABS}.includes('3d')",
                              v_show=f"{TAB} === '3d'", classes="gv-view gv-3d"):
                    render_3d()
                for key, render in [
                    ("2d", render_2d), ("ts", render_ts),
                    ("pvt", render_pvt), ("info", render_info), ("script", render_script),
                    ("opt", render_optimization),
                ]:
                    with html.Div(v_if=f"{TAB} === '{key}'", classes=f"gv-view gv-{key}"):
                        render()
                render_artifacts(TAB)


state.theme = 'light'
state.sideBarColor = "grey-lighten-4"
state.plotlyTheme = 'plotly'
state.bgColor = 'white'


def _agent_langgraph(agent_dir):
    """Return the langgraph CLI executable from GeoAgent's virtual environment."""
    if os.name == "nt":
        return agent_dir / ".venv" / "Scripts" / "langgraph.exe"
    return agent_dir / ".venv" / "bin" / "langgraph"


def _start_agent_process(qualified_model, environment):
    """Start the GeoAgent LangGraph server so the in-app chat can reach it.

    ``qualified_model`` is the ``provider:model`` string chosen in GeoView and
    ``environment`` the provider credentials/URLs prepared by ``configure_agent``.
    Both are handed to the child so the LangGraph server boots already using the
    selected model (GeoAgent reads ``GEOAGENT_MODEL`` at import).
    """
    agent_dir = AGENT_DIR
    langgraph_executable = _agent_langgraph(agent_dir)

    for path, description in (
        (agent_dir, "GeoAgent project directory"),
        (langgraph_executable, "GeoAgent langgraph executable"),
    ):
        if not path.exists():
            raise FileNotFoundError(f"{description} was not found: {path}")

    # Force UTF-8 stdio so GeoAgent's rich console does not crash with
    # UnicodeEncodeError on legacy Windows code pages (e.g. cp1251).
    # GEOVIEW_RESULT_DIR is the agent's half of the artifact contract: passing it
    # here keeps it out of the prompt, so the model cannot get the path wrong.
    agent_env = {
        **environment,
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "GEOAGENT_MODEL": qualified_model,
        "GEOVIEW_RESULT_DIR": str(AGENT_RESULT_DIR),
        "GEOKIT_GEOVIEW_PYTHON": sys.executable,
    }

    process = subprocess.Popen(
        [
            str(langgraph_executable), "dev",
            "--host", "127.0.0.1",
            "--port", "2024",
            "--no-browser",
            "--no-reload",
            # GeoAgent's tools (Julia simulation, file IO) make synchronous blocking
            # calls; without this the dev server aborts runs with BlockingError.
            "--allow-blocking",
        ],
        cwd=agent_dir,
        env=agent_env,
        start_new_session=os.name != "nt",
    )
    print(f"GeoAgent started (PID {process.pid}) on http://127.0.0.1:2024 using {qualified_model}.")
    return process


def _stop_agent_process(process):
    """Stop this application's agent and its active calculation descendants."""
    if process is None or process.poll() is not None:
        return

    if os.name == "nt":
        stopped = subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if stopped.returncode and process.poll() is None:
            raise RuntimeError(f"Could not stop GeoAgent process tree: {stopped.stderr.strip()}")
    else:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)
    finally:
        if os.name != "nt":
            # The agent may exit before a child handles SIGTERM.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    print("GeoAgent stopped.")


def change_theme(*args, **kwargs):
    "Change app theme."
    _ = args, kwargs
    if state.theme == 'light':
        state.theme = 'dark'
        state.sideBarColor = "grey-darken-4"
        state.plotlyTheme = 'plotly_dark'
        state.bgColor = 'black'
    else:
        state.theme = 'light'
        state.sideBarColor = "grey-lighten-4"
        state.plotlyTheme = 'plotly'
        state.bgColor = 'white'
ctrl.change_theme = change_theme

make_empty_grid()
reset_camera()

with VAppLayout(server, theme=('theme',)) as layout:
    style = client.Style("body { background-color: white }\n" + HOME_STYLE)
    ctrl.update_style = style.update
    with layout.root:
        render_detach_support()
        with vuetify.VMain():
            render_workspace()


def server_start():
    # Select the GeoAgent provider/model *before* anything is launched, so the
    # LangGraph server later comes up already using that choice. Pull provider
    # credentials from GeoAgent/.env first so known API keys aren't prompted for.
    try:
        if agent_enabled:
            check_agent_directory(AGENT_DIR)
            load_env_file(AGENT_DIR / ".env")
        agent_launch = configure_agent(args) if agent_enabled else None
    except RuntimeError as error:
        raise SystemExit(f"GeoAgent setup failed: {error}") from None

    agent_process = None
    try:
        if agent_launch:
            agent_process = _start_agent_process(*agent_launch)
            ctrl.on_server_ready.add(lambda *a, **kw: watch_agent_results())
        # Keep the agent session alive while the browser reconnects.
        server.start(timeout=0 if agent_enabled else 100)
    finally:
        _stop_agent_process(agent_process)


if __name__ == "__main__":
    server_start()
