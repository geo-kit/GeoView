"Tabs in separate browser windows."
import time

from trame.widgets import client

from .config import state, ctrl

state.windows = {}
state.mainTabs = []
state.activeTab = "home"
VIEWS = ("3d", "2d", "ts", "pvt", "info", "script", "opt", "artifacts")
state.fileLabels = {}

DETACH_JS = r"""
window.gv = (() => {
  const me = (location.search.match(/[?&]win=(\w+)/) || [])[1] || 'main';
  const TYPE = 'application/x-geoview-tab';
  const ch = new BroadcastChannel('geoview-tabs');
  const send = m => ch.postMessage(m);
  const trigger = (...a) => window.trame.trigger(...a);
  const ours = e => !!e.dataTransfer && Array.from(e.dataTransfer.types).includes(TYPE);
  const myTabs = () => ((window.trame.state.get('windows') || {})[me] || {}).tabs || [];

  const open = tab => {
    if (me !== 'main' && myTabs().length <= 1) return;
    const id = Math.random().toString(36).slice(2, 10);
    if (window.open('?win=' + id, 'geoview_' + id, 'popup,width=1200,height=800')) {
      trigger('win_open', [id, tab]);
    }
  };

  let registered = false;
  if (me === 'main') {
    let alive = null;
    ch.onmessage = ({ data }) => {
      if (data.alive && alive) alive.push(data.alive);
      if (data.bye) trigger('win_close', [data.bye]);
    };
    const call = () => { alive = []; send({ who: 1 }); setTimeout(() => trigger('win_alive', [alive]), 700); };
    setTimeout(call, 1000);
    setInterval(call, 3000);
  } else {
    let saved = null;
    try { saved = JSON.parse(sessionStorage.getItem('gvTabs')); } catch { /* storage blocked */ }
    if (saved) trigger('win_hello', [me, saved]);
    ch.onmessage = ({ data }) => { if (data.who) send({ alive: me }); };
    window.addEventListener('beforeunload', () => send({ bye: me }));
  }

  const root = document.documentElement;
  const prefs = 'gv-layout';
  const narrow = matchMedia('(max-width: 900px)');
  let menuOpen = false;
  const layout = { collapsed: false };
  try { Object.assign(layout, JSON.parse(localStorage.getItem(prefs))); } catch {}
  function apply() {
    for (const key of ['history', 'panel']) {
      if (layout[key]) root.style.setProperty('--gv-' + key, layout[key] + 'px');
    }
    root.classList.toggle('gv-collapsed', narrow.matches ? !menuOpen : layout.collapsed);
  }
  function save() {
    try { localStorage.setItem(prefs, JSON.stringify(layout)); } catch {}
  }
  narrow.addEventListener('change', () => { menuOpen = false; apply(); });
  apply();
  function resize(e, key) {
    const handle = e.currentTarget;
    handle.setPointerCapture(e.pointerId);
    handle.onpointermove = event => {
      layout[key] = key === 'history' ? Math.min(360, Math.max(156, event.clientX))
        : Math.min(innerWidth - 300, Math.max(300, innerWidth - event.clientX));
      apply();
    };
    handle.onlostpointercapture = () => {
      handle.onpointermove = null;
      save();
      window.dispatchEvent(new Event('resize'));
    };
  }
  const frame = on => root.classList.toggle('gv-drop', on);
  document.addEventListener('dragend', () => frame(false));
  document.addEventListener('dragover', e => {
    if (!ours(e)) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = 'move';
    frame(true);
  });
  document.addEventListener('dragleave', e => { if (!e.relatedTarget) frame(false); });
  document.addEventListener('drop', e => {
    if (!ours(e)) return;
    e.preventDefault();
    frame(false);
    const tab = e.dataTransfer.getData(TYPE);
    const target = e.target.closest('[data-tab]');
    if (target && target.dataset.tab === tab) return;
    if (e.dataTransfer.getData(TYPE + '-source') === me && !e.target.closest('.gv-strip')) open(tab);
    else trigger('tab_move', [tab, me, target?.dataset.tab || '']);
  });

  const api = {
    open, resize,
    async readInput(event) {
      const picker = event.target;
      const file = picker.files[0];
      if (!file) return;
      picker.value = '';
      const editor = picker.closest('.gv-editor').querySelector('textarea');
      const message = window.trame.state.get('inputFileError');
      try {
        if (file.size > 4 * 1024 ** 2) throw new Error();
        const text = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer());
        if (!text.trim() || text.includes('\0')) throw new Error();
        if (!editor.isConnected || editor.readOnly) return;
        editor.value = text;
        editor.dispatchEvent(new Event('input', { bubbles: true }));
        editor.focus();
      } catch {
        picker.setCustomValidity(message);
        picker.reportValidity();
        picker.setCustomValidity('');
      }
    },
    zoom(event, factor) {
      const image = event.currentTarget.closest('.gv-preview').querySelector('img');
      const width = parseFloat(image.style.width || '100');
      image.style.width = Math.max(20, Math.min(600, width * factor)) + '%';
    },
    history() {
      if (narrow.matches) menuOpen = !menuOpen;
      else layout.collapsed = !layout.collapsed;
      apply();
      save();
    },
    reveal() {
      requestAnimationFrame(() => document.querySelector('.gv-tab[aria-selected=true]')
        ?.scrollIntoView({block:'nearest', inline:'nearest'}));
    },
    chat() {
      menuOpen = false;
      apply();
      requestAnimationFrame(() => {
        const el = document.querySelector('.gv-chat-messages');
        if (el) el.scrollTop = el.scrollHeight;
      });
    },
    expand() {
      root.classList.toggle('gv-expanded');
      window.dispatchEvent(new Event('resize'));
    },
    dragStart(tab, e) {
      e.dataTransfer.setData(TYPE, tab);
      e.dataTransfer.setData(TYPE + '-source', me);
      e.dataTransfer.effectAllowed = 'move';
    },
    onWindows(windows) {
      api.reveal();
      if (me === 'main') return;
      const w = (windows || {})[me];
      if (w) {
        registered = true;
        try { sessionStorage.setItem('gvTabs', JSON.stringify(w.tabs)); } catch { /* storage blocked */ }
      } else if (registered) {
        window.close();
      }
    },
    dock() { trigger('win_dock', [me]); },
  };
  api.onWindows(window.trame.state.get('windows'));
  return api;
})();
"""


def _known(tab):
    return isinstance(tab, str) and (tab in VIEWS or tab in state.fileLabels)


def _remove(tab):
    if tab in state.mainTabs:
        tabs = list(state.mainTabs)
        index = tabs.index(tab)
        tabs.remove(tab)
        state.mainTabs = tabs
        if state.activeTab == tab:
            state.activeTab = tabs[min(index, len(tabs) - 1)] if tabs else "home"
    for key, window in state.windows.items():
        if tab in window["tabs"]:
            tabs = [t for t in window["tabs"] if t != tab]
            windows = dict(state.windows)
            if tabs:
                active = window["active"] if window["active"] in tabs else tabs[-1]
                windows[key] = dict(window, tabs=tabs, active=active)
            else:
                del windows[key]
            state.windows = windows
            break


@ctrl.trigger("tab_close")
def tab_close(tab):
    _remove(tab)


@ctrl.trigger("tab_move")
def tab_move(tab, dest="main", before=None):
    """Each view belongs to one window, even during a reorder."""
    if not _known(tab) or (dest != "main" and dest not in state.windows):
        return
    window = state.windows.get(dest)
    old = window["tabs"] if window else state.mainTabs
    if tab in old and before is None:
        tabs = list(old)
    else:
        _remove(tab)
        tabs = [t for t in old if t != tab]
        tabs.insert(old.index(before) if before in old else len(tabs), tab)
    if window:
        state.windows = {**state.windows, dest: dict(window, tabs=tabs, active=tab)}
    else:
        state.mainTabs = tabs
        state.activeTab = tab


@ctrl.trigger("win_open")
def win_open(win, tab):
    if not _known(tab) or win in state.windows or win == "main":
        return
    _remove(tab)
    state.windows = {**state.windows, win: dict(tabs=[tab], active=tab, born=time.time())}


@ctrl.trigger("win_hello")
def win_hello(win, tabs):
    if win in state.windows:
        return
    taken = {t for w in state.windows.values() for t in w["tabs"]}
    free = [t for t in tabs if _known(t) and t not in taken]
    if free:
        win_open(win, free[0])
        for tab in free[1:]:
            tab_move(tab, win)


@ctrl.trigger("win_close")
@ctrl.trigger("win_dock")
def win_close(win):
    window = state.windows.get(win)
    if window:
        for tab in window["tabs"]:
            tab_move(tab)
        state.activeTab = window["active"]


@ctrl.trigger("win_alive")
def win_alive(ids):
    for key, window in list(state.windows.items()):
        if key not in ids and time.time() - window["born"] >= 5:
            win_close(key)


def render_detach_support():
    client.Script(DETACH_JS)
    client.ClientStateChange(value="windows", trigger_on_create=True,
                             change="window.gv && window.gv.onWindows(windows)")
    client.ClientStateChange(value="activeTab",
                             change="activeTab === 'home' ? window.document.documentElement.classList.remove('gv-expanded') : window.gv?.reveal()")
