"""Files produced by the active scenario. Only opaque keys leave the server."""
import asyncio
import hashlib
import re
import tempfile
from uuid import uuid4
from html import escape
from urllib.parse import quote

from aiohttp import web
from trame.widgets import html, vuetify3 as vuetify

from .config import CHAT_LANG, WIN, ctrl, state
from .detach import tab_close, tab_move
from .scenarios import inspect_inputs
from .table_preview import table_preview

OPTIMIZATION_FILES = ("production.csv", "optimal_bhp.csv", "summary.json")
IMAGES = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
TABLES = {".xlsx", ".xls", ".csv", ".tsv"}
TEXT = {".txt", ".md", ".json", ".py", ".jl", ".data", ".inc", ".yaml", ".yml"}
RU = CHAT_LANG == "ru"
_files = {}
_inputs = None
state.scenario_download = ""
state.artifacts = []
state.inputFileError = "Выберите текстовый файл UTF-8 до 4 МБ." if RU else "Select a UTF-8 text file up to 4 MB."
state.input_folded = False
state.input_name = ""
state.input_text = ""
state.client_only("input_text")


def _size(size):
    return f"{size} B" if size < 1024 else f"{size / 1024:.1f} KB"


def set_inputs(inputs):
    global _inputs
    _inputs = inputs
    close_input()
    state.scenario_download = "/scenario/" + uuid4().hex


def close_input():
    state.input_name = state.input_text = ""


def open_input(name):
    if not _inputs or name not in _inputs.files or state.loading:
        return
    if name == state.input_name:
        state.input_folded = not state.input_folded
        return
    path = _inputs.files[name]
    state.scenario_error = ""
    try:
        if path.stat().st_size > 4 * 1024**2 or path.suffix.lower() == ".hdf5":
            state.scenario_error = ("Редактор поддерживает текстовые файлы до 4 МБ." if RU
                                    else "The editor supports text files up to 4 MB.")
            return
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        state.scenario_error = f"Не удалось прочитать {name} как UTF-8." if RU else f"Cannot read {name} as UTF-8."
        return
    if "\0" in text:
        state.scenario_error = state.inputFileError
        return
    state.input_folded = False
    state.input_name = name
    state.input_text = text
    state.dirty("input_text")


async def download_scenario(request):
    inputs = _inputs
    if inputs is None or request.path != state.scenario_download:
        raise web.HTTPNotFound()
    current = await asyncio.to_thread(inspect_inputs, inputs.deck)
    if current.digest != inputs.digest:
        raise web.HTTPConflict(text="Inputs changed. Reload the model.")
    filename = quote(f"{inputs.deck.stem} - {state.scenario_name}.zip", safe="")
    response = web.StreamResponse(headers={
        "Content-Type": "application/zip", "Cache-Control": "no-store",
        "Content-Disposition": f"attachment; filename*=UTF-8''{filename}",
    })
    with tempfile.TemporaryFile() as output:
        await asyncio.to_thread(current.archive, output)
        response.content_length = output.tell()
        output.seek(0)
        await response.prepare(request)
        while chunk := output.read(256 * 1024):
            await response.write(chunk)
    return response


def refresh(*, activate=False, optimization=None, simulation=None):
    global _files
    try:
        files = {}
        for directory, names in ((optimization, OPTIMIZATION_FILES), (simulation, ("wells.csv",))):
            if not directory:
                continue
            for name in names:
                path = directory / name
                if path.is_file() and path.resolve() == path:
                    stat = path.stat()
                    key = "file-" + hashlib.sha256(str(path).encode()).hexdigest()
                    files[key] = path, stat.st_mtime_ns, stat.st_size
    except OSError:
        files = {}
    if files == _files:
        return
    for key in _files.keys() - files.keys():
        tab_close(key)
    changed = [key for key in files if _files.get(key) != files[key]]
    _files = files
    keys = sorted(files, key=lambda key: files[key][1], reverse=True)
    state.fileLabels = {k: files[k][0].name for k in keys}
    state.artifacts = [
        dict(id=k, name=files[k][0].name, size=_size(files[k][2]),
             image=files[k][0].suffix.lower() in IMAGES, version=str(files[k][1]))
        for k in keys
    ]
    if activate and changed:
        tab_move(max(changed, key=lambda key: files[key][1]))


def preview(path, page=0, dark=False):
    suffix = path.suffix.lower()
    if suffix in TABLES:
        return table_preview(path, page, ru=RU, dark=dark)
    if suffix in TEXT:
        with path.open(encoding="utf-8-sig", errors="replace") as source:
            text = source.read(200001)
        return "<pre>" + escape(text[:200000]) + ("…" if len(text) > 200000 else "") + "</pre>"
    return "Скачайте файл для просмотра." if RU else "Download this file to view it."


async def serve(request):
    key = request.match_info["key"]
    record = _files.get(key)
    if not record:
        raise web.HTTPNotFound()
    path = record[0]
    if not path.is_file() or path.resolve() != path:
        raise web.HTTPNotFound()
    headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
    if "download" in request.query:
        headers["Content-Disposition"] = "attachment; filename*=UTF-8''" + quote(path.name)
        return web.FileResponse(path, headers=headers)
    if path.suffix.lower() in IMAGES:
        return web.FileResponse(path, headers=headers)
    page = request.query.get("page", "0")
    if not re.fullmatch(r"[0-9]{1,9}", page):
        raise web.HTTPBadRequest()
    try:
        content = await asyncio.to_thread(preview, path, int(page), "dark" in request.query)
    except Exception:
        content = "Не удалось открыть файл." if RU else "Unable to preview this file."
    if _files.get(key) != record:
        raise web.HTTPNotFound()
    headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
    scheme = "dark" if "dark" in request.query else "light"
    return web.Response(headers=headers, content_type="text/html", text=f"""
        <meta charset="utf-8"><style>
        :root {{ color-scheme:{scheme}; font:14px system-ui }}
        body {{ margin:0; color:CanvasText; background:Canvas }}
        pre {{ margin:16px; white-space:pre-wrap; overflow-wrap:anywhere; line-height:1.6 }}
        nav {{ display:flex; align-items:center; gap:16px; padding:8px 12px; font-size:13px }}
        .sheet {{ overflow:auto; flex:1; min-height:0 }}
        body:has(.sheet) {{ display:flex; flex-direction:column; height:100vh }}
        table {{ width:100%; border-spacing:0; font-variant-numeric:tabular-nums }}
        th,td {{ white-space:nowrap; padding:8px 12px; border-bottom:1px solid #8883; text-align:right }}
        th {{ position:sticky; top:0; background:Canvas; z-index:1 }}
        td:first-child, th:first-child {{ position:sticky; left:0; background:Canvas }}
        th:first-child {{ z-index:2 }}
        tr:hover {{ background:#8881 }}
        th:first-child,td:first-child {{ text-align:left }}
        </style>{content}""")


@ctrl.on_server_bind.add
def bind(server):
    server.app.router.add_get("/artifacts/{key}", serve)
    server.app.router.add_get("/scenario/{token}", download_scenario)


def download():
    with html.A(raw_attrs=[':href="\'/artifacts/\' + file.id + \'?download\'"', ':download="file.name"'],
                title="Скачать" if RU else "Download"):
        vuetify.VIcon("mdi-download-outline", size="small")


def render_input_editor(locked):
    editable = "scenario_id !== 'base'"
    with html.Div(classes="gv-editor", v_if="input_name", v_show="!input_folded", key="input_name"):
        html.Strong("{{ input_name }}")
        html.Small("Базовая модель доступна для чтения. Создайте сценарий для правок." if RU else
                   "The base model is read-only. Create a scenario to edit.", v_if="scenario_id === 'base'")
        html.Textarea(v_model=("input_text",), readonly=(f"!({editable}) || loading",),
                      raw_attrs=['spellcheck="false"', ':aria-label="input_name"', 'wrap="off"'])
        html.Small("После сохранения потребуется новый расчёт. Результаты и экспорты прежней версии будут скрыты."
                   if RU else "Saving hides previous results and exports. Run the scenario again.",
                   v_if=editable + " && (artifacts.length || scenarios.some(s => s.id === scenario_id && (s.simulated || s.optimized)))")
        with html.Div(classes="gv-actions"):
            with html.Label(v_if=editable, classes="gv-upload"):
                html.Span("Выбрать файл…" if RU else "Choose file…")
                html.Input(type="file", disabled=(locked,), raw_attrs=['@change="window.gv.readInput($event)"'])
            vuetify.VBtn("Закрыть" if RU else "Close", variant="text", size="small", click=close_input,
                         disabled=("loading",))
            vuetify.VBtn("Сохранить" if RU else "Save", v_if=editable, variant="flat", color="primary", size="small",
                         disabled=(locked + " || !input_text?.trim()",), loading=("loading",),
                         click=(ctrl.save_input, "[scenario_download, input_name, input_text]"))


def render_scenarios():
    locked = "loading || simulating || optimizing || editingModel || chat_busy || !!pending_approval"
    with html.Div(classes="gv-case-heading"):
        html.H3("Сценарии" if RU else "Scenarios")
        vuetify.VBtn("Новый сценарий" if RU else "New scenario", variant="text", color="primary",
                     prepend_icon="mdi-plus", size="small", disabled=(locked,),
                     click="scenario_form = !scenario_form; scenario_error = ''")
    with html.Div(v_if="scenario_form", classes="gv-case-form"):
        html.Small(("На основе «{{ scenario_name }}»" if RU else "Based on {{ scenario_name }}"))
        options = dict(density="compact", variant="outlined", hide_details=True, disabled=(locked,))
        vuetify.VTextField(label="Название" if RU else "Name", v_model=("scenario_label",),
                           maxlength=80, autofocus=True, **options)
        with html.Div(classes="gv-actions justify-end"):
            vuetify.VBtn("Отмена" if RU else "Cancel", variant="text",
                         click="scenario_form = false; scenario_error = ''", disabled=("loading",))
            vuetify.VBtn("Создать" if RU else "Create", color="primary", variant="flat", loading=("loading",),
                         disabled=(locked + " || !scenario_label?.trim()",),
                         click=(ctrl.create_scenario, "[scenario_label]"))
    with html.Button(v_for="item in scenarios", key="item.id", classes="gv-case",
                     raw_attrs=[':aria-pressed="scenario_id === item.id"'], disabled=(locked,),
                     click=(ctrl.switch_scenario, "[item.id]")):
        vuetify.VIcon(("scenario_id === item.id ? 'mdi-radiobox-marked' : 'mdi-radiobox-blank'",), size="18")
        with html.Div():
            html.Strong("{{ item.name }}")
            html.Small("{{ item.parent }}", v_if="item.parent")
        with html.Div(classes="text-right"):
            html.Span("Идёт расчёт" if RU else "Simulating", v_if="simulating && scenario_id === item.id")
            html.Span("Рассчитан" if RU else "Simulated", v_else_if="item.simulated")
            html.Span("Подготовлен" if RU else "Ready", v_else_if="!item.optimized")
            html.Small(("Оптимизация · " if RU else "Optimization · ") +
                       "NPV {{ item.gain > 0 ? '+' : '' }}{{ item.gain }}%", v_if="item.gain != null")
            html.Small("Оптимизация" if RU else "Optimized", v_if="item.optimized && item.gain == null")
    with html.Details(classes="pa-2", open=("scenario_id !== 'base' || !!input_name",)):
        html.Summary("Исходные файлы ({{ scenario_inputs.length }})" if RU else
                     "Input files ({{ scenario_inputs.length }})", style="cursor:pointer")
        with html.Button(v_for="file in scenario_inputs", key="file", classes="gv-input-file",
                         raw_attrs=[':aria-expanded="file === input_name && !input_folded"'],
                         disabled=(locked,), click=(open_input, "[file]")):
            vuetify.VIcon("mdi-file-document-outline", size=17)
            html.Span("{{ file }}")
            vuetify.VIcon("mdi-pencil-outline", size=16, v_if="scenario_id !== 'base'")
        render_input_editor(locked)
    with html.A(classes="gv-download-case", raw_attrs=[':href="scenario_download"', 'download']):
        vuetify.VIcon("mdi-folder-zip-outline", size="18")
        html.Span("Скачать модель с INCLUDE" if RU else "Download model with INCLUDE files")
    with html.Div(classes="gv-case-heading"):
        html.H3("Результаты и экспорты" if RU else "Results and exports")


def render_artifacts(active):
    with html.Div(v_if=f"{active} === 'artifacts'", classes="gv-files"):
        render_scenarios()
        html.P("Здесь появятся результаты расчёта и экспорты." if RU else
               "Simulation results and exports will appear here.",
               v_if="!artifacts.length && !simulating", classes="pa-4 text-medium-emphasis")
        with html.Div(v_for="file in artifacts", key="file.id", classes="gv-file-row"):
            with html.Button(click=f"trigger('tab_move', [file.id, {WIN} || 'main'])"):
                vuetify.VIcon(("file.image ? 'mdi-image-outline' : 'mdi-file-document-outline'",))
                html.Span("{{ file.name }}")
            html.Small("{{ file.size }}")
            download()
    with html.Div(v_for="file in artifacts", key="file.id"):
        with html.Div(v_if=f"{active} === file.id", classes="gv-preview", key="file.version"):
            with html.Div(classes="gv-actions"):
                html.Small("{{ file.size }}", classes="mr-auto")
                for icon, scale in [("minus", "0.8"), ("plus", "1.25")]:
                    vuetify.VBtn(icon="mdi-" + icon, v_if="file.image", size="small", variant="text",
                                 raw_attrs=[f'@click="window.gv.zoom($event, {scale})"'])
                download()
            with html.Div(classes="gv-image", v_if="file.image"):
                html.Img(raw_attrs=[':src="\'/artifacts/\' + file.id + \'?v=\' + file.version"', ':alt="file.name"'])
            html.Iframe(v_if="!file.image", raw_attrs=['sandbox=""', ':title="file.name"',
                        ':src="\'/artifacts/\' + file.id + \'?\' + theme + \'&v=\' + file.version"'])
