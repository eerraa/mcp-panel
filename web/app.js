// MCP Panel WebUI — zero-dependency ES module.
// All user/config strings reach the DOM through textContent or attribute setters only.
import { t, setLanguage, getLanguage, formatNumber, listJoin, relativeTime } from "./i18n.js";

/* ==========================================================================
   DOM helpers
   ========================================================================== */
const $ = (sel, root = document) => root.querySelector(sel);

function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  if (props) {
    for (const [k, v] of Object.entries(props)) {
      if (v === undefined || v === null || (v === false && k !== "spellcheck")) continue;
      if (k === "class") el.className = Array.isArray(v) ? v.filter(Boolean).join(" ") : v;
      else if (k === "text") el.textContent = v;
      else if (k === "style") {
        for (const [sk, sv] of Object.entries(v)) {
          if (sk.startsWith("--")) el.style.setProperty(sk, sv); else el.style[sk] = sv;
        }
      }
      else if (k === "dataset") Object.assign(el.dataset, v);
      else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2).toLowerCase(), v);
      else if (k in el && !k.includes("-") && k !== "list" && k !== "form") el[k] = v;
      else el.setAttribute(k, v === true ? "" : String(v));
    }
  }
  append(el, kids);
  return el;
}

function append(el, kids) {
  for (const k of kids.flat(Infinity)) {
    if (k === null || k === undefined || k === false) continue;
    el.append(k instanceof Node ? k : document.createTextNode(String(k)));
  }
  return el;
}

function setChildren(el, ...kids) {
  el.replaceChildren();
  return append(el, kids);
}

const SVG_NS = "http://www.w3.org/2000/svg";
// Static, trusted icon markup (never user data).
const ICONS = {
  servers: '<rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/><path d="M7 7.5h.01M7 16.5h.01"/>',
  agents: '<rect x="4" y="7" width="16" height="12" rx="3"/><path d="M12 3v4M9 12h.01M15 12h.01M9 16h6"/>',
  usage: '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
  ports: '<path d="M5 12.55a11 11 0 0 1 14.08 0M1.42 9a16 16 0 0 1 21.16 0M8.53 16.11a6 6 0 0 1 6.95 0M12 20h.01"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  refresh: '<path d="M21 12a9 9 0 0 1-15.5 6.2L3 16M3 12a9 9 0 0 1 15.5-6.2L21 8"/><path d="M21 3v5h-5M3 21v-5h5"/>',
  power: '<path d="M12 3v9"/><path d="M18.36 6.64a9 9 0 1 1-12.73 0"/>',
  trash: '<path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6M10 11v6M14 11v6"/>',
  more: '<circle cx="5" cy="12" r="1.4"/><circle cx="12" cy="12" r="1.4"/><circle cx="19" cy="12" r="1.4"/>',
  x: '<path d="M18 6 6 18M6 6l12 12"/>',
  check: '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
  chevron: '<path d="m9 6 6 6-6 6"/>',
  up: '<path d="m6 15 6-6 6 6"/>',
  down: '<path d="m6 9 6 6 6-6"/>',
  file: '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/>',
  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  eyeOff: '<path d="M17.94 17.94A10.07 10.07 0 0 1 12 19c-6.5 0-10-7-10-7a18.5 18.5 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c6.5 0 10 7 10 7a18.5 18.5 0 0 1-2.16 3.19M14.12 14.12a3 3 0 1 1-4.24-4.24M3 3l18 18"/>',
  copy: '<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1"/>',
  warn: '<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><path d="M12 9v4M12 17h.01"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 16v-4M12 8h.01"/>',
  ok: '<circle cx="12" cy="12" r="9"/><path d="m8 12.5 2.5 2.5L16 9.5"/>',
  err: '<circle cx="12" cy="12" r="9"/><path d="M15 9l-6 6M9 9l6 6"/>',
  wand: '<path d="m15 4 1.5 3L20 8.5 16.5 10 15 13l-1.5-3L10 8.5 13.5 7z"/><path d="M4 20 13 11"/>',
  tool: '<path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18v3h3l6.3-6.3a4 4 0 0 0 5.4-5.4l-2.6 2.6-2.4-.6-.6-2.4z"/>',
  terminal: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="m7 9 3 3-3 3M13 15h4"/>',
  globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>',
  key: '<circle cx="8" cy="15" r="4"/><path d="m10.8 12.2 9.2-9.2M17 6l3 3M14 9l2 2"/>',
  braces: '<path d="M8 3H7a2 2 0 0 0-2 2v5a2 2 0 0 1-2 2 2 2 0 0 1 2 2v5a2 2 0 0 0 2 2h1M16 3h1a2 2 0 0 1 2 2v5a2 2 0 0 0 2 2 2 2 0 0 0-2 2v5a2 2 0 0 1-2 2h-1"/>',
  fileJson: '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5M10 12a1 1 0 0 0-1 1v1a1 1 0 0 1-1 1 1 1 0 0 1 1 1v1a1 1 0 0 0 1 1M14 18a1 1 0 0 0 1-1v-1a1 1 0 0 1 1-1 1 1 0 0 1-1-1v-1a1 1 0 0 0-1-1"/>',
  logout: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/>',
  plug: '<path d="M9 2v6M15 2v6M6 8h12v4a6 6 0 0 1-12 0zM12 18v4"/>',
  pin: '<path d="M12 17v5M9 3h6l-1 7 4 3H6l4-3z"/>',
};

function icon(name, cls) {
  const s = document.createElementNS(SVG_NS, "svg");
  s.setAttribute("viewBox", "0 0 24 24");
  s.setAttribute("fill", "none");
  s.setAttribute("stroke", "currentColor");
  s.setAttribute("stroke-width", "2");
  s.setAttribute("stroke-linecap", "round");
  s.setAttribute("stroke-linejoin", "round");
  s.setAttribute("aria-hidden", "true");
  if (cls) s.setAttribute("class", cls);
  s.innerHTML = ICONS[name] || "";
  return s;
}

function btn(label, props = {}, iconName) {
  const { variant, size, iconOnly, ...rest } = props;
  const cls = ["btn", variant, size, iconOnly && "icon"];
  const el = h("button", { type: "button", class: cls, ...rest }, iconName ? icon(iconName) : null, iconOnly ? null : label);
  if (iconOnly) { el.title = el.title || label; el.setAttribute("aria-label", label); }
  return el;
}

function chip(text, cls, title) {
  return h("span", { class: ["chip", cls], title }, text);
}

function callout(kind, iconName, ...content) {
  return h("div", { class: ["callout", kind] }, icon(iconName), h("div", { class: "grow" }, ...content));
}

function focusIn(el) {
  return !!(el && document.activeElement && el.contains(document.activeElement) &&
    /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName));
}

function setBusy(button, busy, label) {
  if (!button) return;
  button.disabled = busy;
  button.classList.toggle("busy", busy);
  const txt = [...button.childNodes].reverse().find((n) => n.nodeType === Node.TEXT_NODE);
  if (!txt) return;
  if (busy && label !== undefined) {
    if (button.dataset.label === undefined) button.dataset.label = txt.textContent;
    txt.textContent = label;
  } else if (!busy && button.dataset.label !== undefined) {
    txt.textContent = button.dataset.label;
    delete button.dataset.label;
  }
}

/* ==========================================================================
   API
   ========================================================================== */
async function api(method, path, body) {
  const init = { method, headers: { "X-MCP-Panel": "1" }, cache: "no-store" };
  if (body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  let res;
  try {
    res = await fetch(path, init);
  } catch {
    const e = new Error(t("err.network"));
    e.network = true;
    throw e;
  }
  let data;
  try { data = await res.json(); } catch { data = null; }
  if (!data || typeof data !== "object") {
    throw new Error(res.ok ? t("err.badResponse") : t("err.http", { status: res.status }));
  }
  if (!res.ok && data.ok !== false) data = { ok: false, error: t("err.http", { status: res.status }) };
  if (data.ok === false) {
    const e = new Error(res.status === 409 ? t("err.conflict") : data.error || t("err.unknown"));
    e.field = data.field;
    e.data = data;
    throw e;
  }
  return data;
}

const enc = encodeURIComponent;
const srvPath = (name, tail = "") => `/api/servers/${enc(name)}${tail}`;

async function pickFile(kind, title) {
  const res = await api("POST", "/api/system/pick-file", { kind, ...(title ? { title } : {}) });
  return res.path || null;
}
async function pickFolder(title) {
  const res = await api("POST", "/api/system/pick-folder", title ? { title } : {});
  return res.path || null;
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const ta = h("textarea", { value: text, style: { position: "fixed", opacity: "0" } });
    document.body.append(ta);
    ta.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch { ok = false; }
    ta.remove();
    if (!ok) { toast(t("common.copyFailed"), "err"); return; }
  }
  toast(t("common.copied"));
}

/* ==========================================================================
   App state
   ========================================================================== */
const DEFAULT_COLORS = { claude: "#C16B41", codex: "#087967", pi: "#8263C8", antigravity: "#3574C6" };
const DEFAULT_LABELS = { claude: "Claude Code", codex: "Codex", pi: "Pi", antigravity: "Antigravity" };

const S = {
  state: null,
  sig: "",
  view: "servers",
  filter: "all",
  query: "",
  offline: false,
  lastOk: 0,
  drawer: null,
  modal: null,
  menu: null,
  stopped: false,
  el: {},
  usage: { tab: "calls", days: 7, client: "all", data: null, recDays: 30, recs: null, sort: { key: "calls", dir: -1 }, recSort: { key: "status", dir: 1 }, loading: false },
  other: { data: null, target: "", source: "", snippet: null, loading: false },
  portDrafts: {},
};

const main = () => $("#main");
const clients = () => S.state?.clients || [];
const servers = () => S.state?.servers || [];
const clientById = (id) => clients().find((c) => c.id === id);
const clientLabel = (id) => clientById(id)?.label || DEFAULT_LABELS[id] || id;
const clientColor = (id) => clientById(id)?.color || DEFAULT_COLORS[id] || "#6b7f82";
const connectedIds = () => clients().filter((c) => c.connected).map((c) => c.id);
const serverByName = (name) => servers().find((s) => s.name === name);

function entriesOf(srv) {
  return clients().map((c) => [c.id, srv.entries?.[c.id] || null]);
}
function editableClients(srv) {
  return entriesOf(srv)
    .filter(([id, e]) => e && e.config && e.managed !== false && clientById(id)?.connected !== false)
    .map(([id]) => id);
}
function managedClients(srv) {
  return entriesOf(srv).filter(([, e]) => e && e.managed !== false).map(([id]) => id);
}
function revisionsFor(srv, ids) {
  return Object.fromEntries([...ids].map((id) => [id, srv.entries[id]?.revision]));
}
function isOauthServer(srv) {
  return entriesOf(srv).some(([, e]) => e && e.isOauth);
}
function kindOf(cfg) {
  if (!cfg) return "stdio";
  if (cfg.connection_file) return "json";
  if (cfg.url) return "http";
  return "stdio";
}
function typeClass(type) {
  const tp = String(type || "").toLowerCase();
  if (tp === "stdio") return "stdio";
  if (tp === "http") return "http";
  if (tp === "json") return "json";
  if (tp === "sse") return "oauth";
  return "";
}

/* ==========================================================================
   Toasts
   ========================================================================== */
function toast(message, kind = "ok", ms) {
  const box = $("#toasts");
  const iconName = kind === "err" ? "err" : kind === "warn" ? "warn" : kind === "info" ? "info" : "ok";
  const el = h("div", { class: ["toast", kind], role: kind === "err" ? "alert" : "status" },
    icon(iconName),
    h("div", { class: "msg", text: message }),
    h("button", { type: "button", class: "x", "aria-label": t("common.close"), onClick: () => dismiss() }, icon("x")));
  let timer;
  const dismiss = () => {
    clearTimeout(timer);
    el.classList.add("leaving");
    setTimeout(() => el.remove(), 200);
  };
  timer = setTimeout(dismiss, ms || (kind === "err" ? 7000 : 3800));
  el.addEventListener("mouseenter", () => clearTimeout(timer));
  el.addEventListener("mouseleave", () => { timer = setTimeout(dismiss, 2500); });
  box.append(el);
  while (box.children.length > 4) box.firstChild.remove();
}

function toastError(e) {
  toast(e?.message || t("err.unknown"), "err");
}

/* ==========================================================================
   Modal (single layer, never nested)
   ========================================================================== */
function openModal({ size = "", build, primary, onClose, canClose }) {
  closeMenu();
  if (S.modal) S.modal.close(true);
  const layer = $("#modal-layer");
  const modal = h("div", { class: ["modal", size], role: "dialog", "aria-modal": "true" });
  const ctl = {
    el: modal,
    primary,
    close(force = false) {
      if (!force && canClose && !canClose()) return;
      layer.hidden = true;
      layer.replaceChildren();
      if (S.modal === ctl) S.modal = null;
      onClose?.();
      if (ctl.returnFocus && document.contains(ctl.returnFocus)) ctl.returnFocus.focus();
    },
  };
  ctl.returnFocus = document.activeElement;
  S.modal = ctl;
  append(modal, [build(ctl)]);
  layer.replaceChildren(modal);
  layer.hidden = false;
  layer.onmousedown = (e) => { if (e.target === layer) ctl.close(); };
  requestAnimationFrame(() => {
    const first = modal.querySelector("[autofocus], .modal-body input:not([type=checkbox]):not([type=radio]), .modal-body textarea, .modal-foot .btn.primary");
    first?.focus();
  });
  return ctl;
}

function confirmModal({ title, body, confirmLabel, danger = false, extra }) {
  return new Promise((resolve) => {
    let result = false;
    openModal({
      size: "sm",
      onClose: () => resolve(result),
      build: (ctl) => {
        const ok = btn(confirmLabel || t("common.yes"), { variant: danger ? "danger solid" : "primary", autofocus: true });
        ok.addEventListener("click", () => { result = extra ? extra.value() : true; if (result === null) return; ctl.close(true); });
        ctl.primary = () => ok.click();
        return [
          h("div", { class: "modal-head" }, h("div", { class: "grow" }, h("h2", { text: title }))),
          h("div", { class: "modal-body stack" }, body ? h("p", { style: { margin: 0, color: "var(--text-2)" }, text: body }) : null, extra?.el || null),
          h("div", { class: "modal-foot" }, h("div", { class: "grow" }), btn(t("common.cancel"), { onClick: () => ctl.close(true) }), ok),
        ];
      },
    });
  });
}

/* ==========================================================================
   Popover menu
   ========================================================================== */
function openMenu(anchor, items) {
  closeMenu();
  const menu = h("div", { class: "menu", role: "menu" },
    items.map((it) => h("button", {
      type: "button", class: ["menu-item", it.danger && "danger"], role: "menuitem",
      onClick: () => { closeMenu(); it.action(); },
    }, it.icon ? icon(it.icon) : null, it.label)));
  document.body.append(menu);
  const r = anchor.getBoundingClientRect();
  menu.style.top = `${r.bottom + 6}px`;
  menu.style.left = `${Math.max(8, r.right - menu.offsetWidth)}px`;
  S.menu = menu;
  menu.querySelector("button")?.focus();
  setTimeout(() => document.addEventListener("mousedown", outsideMenu), 0);
}
function outsideMenu(e) {
  if (S.menu && !S.menu.contains(e.target)) closeMenu();
}
function closeMenu() {
  if (!S.menu) return false;
  S.menu.remove();
  S.menu = null;
  document.removeEventListener("mousedown", outsideMenu);
  return true;
}

/* ==========================================================================
   State loading & polling
   ========================================================================== */
function stateSignature(st) {
  const { checkedAt, ...rest } = st;
  return JSON.stringify(rest);
}

let stateRequest = 0;
async function loadState({ quiet = false } = {}) {
  const request = ++stateRequest;
  try {
    const st = await api("GET", "/api/state");
    if (request !== stateRequest) return false;
    const wasOffline = S.offline;
    S.offline = false;
    S.lastOk = Date.now();
    applyState(st, wasOffline);
    return true;
  } catch (e) {
    if (request !== stateRequest) return false;
    if (!S.offline && !quiet && S.state) toast(e.message, "err");
    S.offline = true;
    if (!S.state) renderBootError();
    else renderSidebar();
    return false;
  }
}

function applyState(st, force = false) {
  const langChanged = st.language !== getLanguage() || !S.state;
  setLanguage(st.language);
  const sig = stateSignature(st);
  const changed = sig !== S.sig;
  S.state = st;
  S.sig = sig;
  if (langChanged) { renderAll(); return; }
  if (changed || force) refreshViews();
  else renderSidebar();
  if (st.ports?.checking) schedulePortsPoll();
}

let portsTimer = null;
function schedulePortsPoll() {
  if (portsTimer) return;
  portsTimer = setTimeout(async () => { portsTimer = null; await loadState({ quiet: true }); }, 1800);
}

function pollTick() {
  if (S.stopped || document.visibilityState !== "visible") return;
  if (S.modal) return;
  loadState({ quiet: true });
}

/* ==========================================================================
   Rendering — shell
   ========================================================================== */
function renderAll() {
  renderSidebar();
  renderView();
  if (S.drawer) {
    if (!S.drawer.form?.dirty()) S.drawer.form = null;
    renderDrawer(true);
  }
}

function refreshViews() {
  renderSidebar();
  const m = main();
  if (S.view === "servers") renderServerList();
  else if (S.view === "agents") { if (!focusIn(m)) renderView(); }
  else if (S.view === "ports") { renderPortsStatus(); if (!focusIn(S.el.portMap)) renderPortMap(); }
  if (S.drawer && !focusIn($("#drawer"))) renderDrawer();
}

function renderBootError() {
  const m = main();
  m.replaceChildren(h("div", { class: "empty", style: { marginTop: "18vh" } },
    h("div", { class: "empty-art" }, icon("plug")),
    h("h3", { text: "MCP Panel" }),
    h("p", { text: t("boot.failed") }),
    btn(t("boot.retry"), { variant: "primary", onClick: () => loadState() }, "refresh")));
}

function renderSidebar() {
  const nav = $("#sidebar");
  if (!S.state) return;
  const st = S.state;
  const connected = connectedIds().length;
  const items = [
    ["servers", "servers", t("nav.servers"), h("span", { class: "nav-count", text: String(servers().length) })],
    ["agents", "agents", t("nav.agents"), connected === 0 ? h("span", { class: "nav-dot", title: t("agents.notConnected") }) : null],
    ["usage", "usage", t("nav.usage"), null],
    ["ports", "ports", t("nav.ports"), null],
  ];
  const pref = st.languagePreference || "system";
  const langBtn = (choice, label, title) => h("button", {
    type: "button", class: pref === choice ? "on" : "", title, "aria-pressed": pref === choice ? "true" : "false",
    onClick: () => changeLanguage(choice),
  }, label);
  const time = S.lastOk ? new Date(S.lastOk).toLocaleTimeString(getLanguage() === "en" ? "en-US" : "ko-KR", { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "";
  setChildren(nav,
    h("div", { class: "brand" },
      h("div", { class: "brand-mark" }, brandSvg()),
      h("div", null, h("div", { class: "brand-name", text: t("app.name") }), h("div", { class: "brand-ver", text: st.version ? `v${st.version}` : "" }))),
    items.map(([id, ic, label, extra]) => h("button", {
      type: "button", class: ["nav-item", S.view === id && "active"], "aria-current": S.view === id ? "page" : null,
      onClick: () => setView(id),
    }, icon(ic), h("span", { text: label }), extra)),
    h("div", { class: "sidebar-spacer" }),
    h("div", { class: "sidebar-foot" },
      h("div", { class: ["sidebar-status", S.offline && "offline"], title: S.offline ? t("status.offline") : t("status.live", { time }) },
        h("i", { class: "pulse" }), h("span", { text: S.offline ? t("status.offline") : t("status.live", { time }) })),
      h("div", { class: "lang-switch", role: "group", "aria-label": "Language" },
        langBtn("system", t("lang.system"), t("lang.systemTitle")), langBtn("ko", "KO", "한국어"), langBtn("en", "EN", "English")),
      h("button", { type: "button", class: "quit-btn", onClick: quitPanel }, icon("logout"), h("span", { text: t("nav.quit") }))));
}

function brandSvg() {
  const s = document.createElementNS(SVG_NS, "svg");
  s.setAttribute("viewBox", "0 0 32 32");
  s.innerHTML = '<path d="M7 24V8l9 9 9-9v16" fill="none" stroke="#34D1B4" stroke-width="3.4" stroke-linecap="round" stroke-linejoin="round"/>';
  return s;
}

function setView(view) {
  if (S.view === view) { main().scrollTop = 0; return; }
  S.view = view;
  renderSidebar();
  renderView();
}

function renderView() {
  const m = main();
  const same = m.dataset.view === S.view;
  const scroll = m.scrollTop;
  m.dataset.view = S.view;
  const page = ({ servers: viewServers, agents: viewAgents, usage: viewUsage, ports: viewPorts })[S.view]();
  m.replaceChildren(page);
  m.scrollTop = same ? scroll : 0;
}

function pageHead(title, sub, ...actions) {
  return h("div", { class: "page-head" },
    h("div", null, h("h1", { class: "page-title", text: title }), sub ? h("p", { class: "page-sub", text: sub }) : null),
    actions.length ? h("div", { class: "row-flex" }, ...actions) : null);
}

async function changeLanguage(choice) {
  try {
    const res = await api("PUT", "/api/settings/language", { choice });
    S.state.language = res.language;
    S.state.languagePreference = res.languagePreference;
    setLanguage(res.language);
    renderAll();
    toast(t("lang.changed"));
  } catch (e) { toastError(e); }
}

async function quitPanel() {
  const ok = await confirmModal({ title: t("quit.title"), body: t("quit.body"), confirmLabel: t("quit.confirm"), danger: true });
  if (!ok) return;
  try { await api("POST", "/api/system/shutdown", {}); } catch (e) { if (!e.network) { toastError(e); return; } }
  S.stopped = true;
  closeDrawer(true);
  document.body.replaceChildren(h("div", { class: "empty", style: { marginTop: "22vh" } },
    h("div", { class: "empty-art" }, icon("power")), h("h3", { text: "MCP Panel" }), h("p", { text: t("quit.done") })));
}

/* ==========================================================================
   Servers view
   ========================================================================== */
function viewServers() {
  const search = h("input", {
    type: "search", value: S.query, placeholder: t("servers.search"), "aria-label": t("servers.search"),
    spellcheck: false, autocomplete: "off",
    onInput: (e) => { S.query = e.target.value; renderServerList(); },
    onKeydown: (e) => {
      if (e.key === "Escape" && S.query) { e.stopPropagation(); S.query = ""; e.target.value = ""; renderServerList(); }
      if (e.key === "Enter") { const first = S.el.serverList?.querySelector("tr.row"); first?.click(); }
    },
  });
  S.el.search = search;
  const addBtn = h("button", { type: "button", class: "btn primary", title: t("kbd.add"), onClick: () => openAddModal() },
    icon("plus"), t("servers.add"), h("span", { class: "kbd-hint", text: "N" }));
  S.el.filters = h("div", { class: "pills", role: "tablist" });
  S.el.serverList = h("div");
  S.el.onboard = h("div");
  const page = h("div", { class: "page" },
    pageHead(t("servers.title"), t("servers.sub")),
    S.el.onboard,
    h("div", { class: "toolbar" },
      h("label", { class: "search", title: t("kbd.search") }, icon("search"), search, h("kbd", { text: "Ctrl K" })),
      S.el.filters,
      h("div", { class: "grow" }),
      btn(t("servers.refreshState"), { iconOnly: true, onClick: async (e) => { const b = e.currentTarget; setBusy(b, true); if (await loadState()) toast(t("toast.stateReloaded")); setBusy(b, false); } }, "refresh"),
      addBtn),
    S.el.serverList);
  renderServerList();
  return page;
}

function filterCounts() {
  const list = servers();
  return {
    all: list.length,
    diff: list.filter((s) => s.hasDiffs).length,
    partial: list.filter((s) => s.missing).length,
    off: list.filter((s) => s.anyOff).length,
  };
}

function matchesQuery(srv, q) {
  if (!q) return true;
  const hay = [srv.name, srv.commonDest, srv.commonType];
  for (const [, e] of entriesOf(srv)) {
    if (!e) continue;
    hay.push(e.dest, e.type);
    const c = e.config;
    if (c) hay.push(c.command, c.url, c.description, c.connection_file?.path, ...(c.args || []));
  }
  return hay.filter(Boolean).join("\n").toLowerCase().includes(q);
}

function visibleServers() {
  const q = S.query.trim().toLowerCase();
  return servers().filter((s) => {
    if (S.filter === "diff" && !s.hasDiffs) return false;
    if (S.filter === "partial" && !s.missing) return false;
    if (S.filter === "off" && !s.anyOff) return false;
    return matchesQuery(s, q);
  });
}

function renderServerList() {
  if (!S.el.serverList || S.view !== "servers") return;
  const counts = filterCounts();
  S.el.filters.replaceChildren(...["all", "diff", "partial", "off"].map((f) => h("button", {
    type: "button", class: ["pill", S.filter === f && "on"], role: "tab", "aria-selected": S.filter === f ? "true" : "false",
    onClick: () => { S.filter = f; renderServerList(); },
  }, t(`servers.filter.${f}`), h("span", { class: "n", text: String(counts[f]) }))));

  // Onboarding
  const connected = connectedIds().length;
  if (connected === 0 || servers().length === 0) {
    S.el.onboard.replaceChildren(h("div", { class: "onboard" },
      h("div", { class: ["onboard-step", connected > 0 && "done"] },
        h("div", { class: "n" }, connected > 0 ? icon("check") : "1"),
        h("div", null, h("b", { text: t("onboard.connect.title") }),
          h("p", { text: connected > 0 ? t("onboard.connect.done", { n: connected }) : t("onboard.connect.body") }),
          connected > 0 ? null : btn(t("onboard.connect.action"), { size: "sm", onClick: () => setView("agents") }, "plug"))),
      h("div", { class: ["onboard-step", servers().length > 0 && "done"] },
        h("div", { class: "n" }, servers().length > 0 ? icon("check") : "2"),
        h("div", null, h("b", { text: t("onboard.add.title") }), h("p", { text: t("onboard.add.body") }),
          btn(t("servers.add"), { size: "sm", variant: "primary", onClick: () => openAddModal() }, "plus")))));
  } else S.el.onboard.replaceChildren();

  const list = visibleServers();
  if (!servers().length) {
    S.el.serverList.replaceChildren(h("div", { class: "card" }, h("div", { class: "empty" },
      h("div", { class: "empty-art" }, icon("servers")),
      h("h3", { text: t("servers.empty.title") }),
      h("p", { text: t("servers.empty.body") }),
      h("div", { class: "row-flex", style: { justifyContent: "center" } },
        btn(t("servers.add"), { variant: "primary", onClick: () => openAddModal() }, "plus"),
        btn(t("servers.empty.import"), { onClick: () => openAddModal("paste") }, "braces")))));
    return;
  }
  if (!list.length) {
    S.el.serverList.replaceChildren(h("div", { class: "card" }, h("div", { class: "empty" },
      h("div", { class: "empty-art" }, icon("search")),
      h("p", { text: S.query.trim() ? t("servers.noMatch", { q: S.query.trim() }) : t("servers.noMatchFilter") }),
      btn(t("servers.clearFilter"), { onClick: () => { S.query = ""; S.filter = "all"; if (S.el.search) S.el.search.value = ""; renderServerList(); } }))));
    return;
  }

  const head = h("tr", null,
    h("th", { text: t("servers.col.server") }),
    clients().map((c) => h("th", { class: "th-agent hide-sm" }, h("span", { class: "dot", style: { background: clientColor(c.id) } }), c.label)),
    h("th", { class: "num", text: t("servers.col.tools") }),
    h("th", { "aria-label": "Actions" }));
  const body = h("tbody", null, list.map(serverRow));
  S.el.serverList.replaceChildren(h("div", { class: "card table-wrap" }, h("table", { class: "table" }, h("thead", null, head), body)));
}

function serverSubtitle(srv) {
  const parts = [];
  const type = srv.commonType || (srv.hasDiffs ? t("chip.mixed") : "");
  if (type) parts.push(chip(type, typeClass(type)));
  if (isOauthServer(srv)) parts.push(chip(t("chip.oauth"), "oauth"));
  if (srv.commonDest) parts.push(h("span", { class: "mono", title: srv.commonDest, text: srv.commonDest }));
  const total = srv.totalClients || clients().length;
  if (srv.hasDiffs) {
    const secs = (srv.diffSections || []).map((s) => t(`diff.${s}`));
    parts.push(chip(t("servers.sub.diff", { sections: secs.length ? listJoin(secs) : "…" }), "diff", srv.explanation || null));
  } else if (srv.missing) parts.push(h("span", { text: t("servers.sub.partial", { n: srv.count, total }) }));
  else if (srv.count > 1) parts.push(h("span", { text: t("servers.sub.match", { n: srv.count }) }));
  else parts.push(h("span", { text: t("servers.sub.one") }));
  return parts;
}

function agentPill(srv, id, entry) {
  const label = clientLabel(id);
  if (!entry) return h("span", { class: "status-pill none", title: `${label} · ${t("servers.pill.none")}` });
  const c = clientById(id);
  if (entry.managed === false || (c && !c.connected)) {
    return chip(t("chip.direct"), "outline", t("servers.pill.directTitle", { agent: label }));
  }
  if (entry.off) return chip(t("chip.off"), "off", t("servers.pill.title", { agent: label, state: t("chip.off") }));
  const type = entry.type || "";
  const el = chip(type || "?", typeClass(type), t("servers.pill.title", { agent: label, state: type }));
  if (srv.hasDiffs && entry.variant) {
    el.append(h("span", { class: "variant", text: entry.variant }));
    el.title += ` · ${t("servers.pill.variant", { v: entry.variant })}`;
  }
  return el;
}

function toolSummary(srv) {
  let max = null;
  let stale = false;
  for (const [, e] of entriesOf(srv)) {
    if (!e) continue;
    if (typeof e.toolCount === "number") max = Math.max(max ?? 0, e.toolCount);
    if (e.stale) stale = true;
  }
  return { count: max, stale };
}

function serverRow(srv) {
  const { count, stale } = toolSummary(srv);
  const managed = managedClients(srv);
  const selected = S.drawer?.name === srv.name;
  const refreshBtn = btn(t("servers.action.refresh"), {
    iconOnly: true, variant: "ghost", size: "sm", disabled: !managed.some((id) => !srv.entries[id].off),
    onClick: (e) => { e.stopPropagation(); refreshServer(srv.name, undefined, e.currentTarget); },
  }, "refresh");
  const anyOff = managed.some((id) => srv.entries[id].off);
  const toggleBtn = btn(anyOff ? t("servers.action.enable") : t("servers.action.disable"), {
    iconOnly: true, variant: "ghost", size: "sm", disabled: managed.length === 0,
    style: anyOff ? { color: "var(--amber)" } : null,
    onClick: (e) => { e.stopPropagation(); toggleServer(srv, anyOff, e.currentTarget); },
  }, "power");
  return h("tr", {
    class: ["row", selected && "selected"], tabIndex: 0, dataset: { name: srv.name },
    onClick: () => openDrawer(srv.name),
    onKeydown: (e) => { if (e.key === "Enter" && e.target === e.currentTarget) openDrawer(srv.name); },
  },
    h("td", null,
      h("div", { class: "srv-name" }, srv.name),
      h("div", { class: "srv-sub" }, serverSubtitle(srv))),
    entriesOf(srv).map(([id, e]) => h("td", { class: "agent-cell hide-sm" }, agentPill(srv, id, e))),
    h("td", { class: "num" }, count === null
      ? h("span", { class: "muted small", title: t("chip.noTools"), text: "—" })
      : h("span", { class: ["tool-count", stale && "stale"], title: stale ? t("chip.stale") : null }, icon("tool"), formatNumber(count))),
    h("td", null, h("div", { class: "row-actions" }, refreshBtn, toggleBtn)));
}

function summarizeResults(results) {
  if (!results) return { text: "", ok: true };
  let ok = true;
  const parts = Object.entries(results).map(([id, r]) => {
    if (!r?.ok) { ok = false; return t("drawer.resultErr", { agent: clientLabel(id) }); }
    return t("drawer.resultOk", { agent: clientLabel(id), n: r.toolCount ?? (r.tools?.length || 0) });
  });
  return { text: parts.join(" · "), ok };
}

async function refreshServer(name, clientIds, button) {
  setBusy(button, true);
  if (S.drawer?.name === name) { S.drawer.refreshing = true; renderDrawer(true); }
  try {
    const res = await api("POST", srvPath(name, "/refresh"), clientIds ? { clients: clientIds } : {});
    const sum = summarizeResults(res.results);
    toast(t(sum.ok ? "toast.refreshed" : "toast.refreshPartial", { summary: sum.text }), sum.ok ? "ok" : "warn", sum.ok ? 4200 : 8000);
    if (S.drawer?.name === name) S.drawer.results = res.results;
    await loadState({ quiet: true });
  } catch (e) { toastError(e); }
  finally {
    setBusy(button, false);
    if (S.drawer?.name === name) { S.drawer.refreshing = false; renderDrawer(); }
  }
}

async function toggleServer(srv, enabled, button, client) {
  const { name } = srv;
  setBusy(button, true);
  try {
    const ids = client ? [client] : managedClients(srv);
    await api("POST", srvPath(name, "/toggle"), { enabled, revisions: revisionsFor(srv, ids), ...(client ? { clients: ids } : {}) });
    toast(t(enabled ? "toast.toggledOn" : "toast.toggledOff", { name }));
  } catch (e) { toastError(e); }
  finally {
    await loadState({ quiet: true });
    if (S.drawer?.name === name) renderDrawer(true);
    setBusy(button, false);
  }
}

/* ==========================================================================
   Validation helpers & parsers
   ========================================================================== */
const VARIABLE = /^[A-Za-z_][A-Za-z0-9_]*$/;
const HEADER = /^[A-Za-z0-9_!#$%&'*+.^`|~-]+$/;
const RESERVED_HEADERS = new Set(["host", "content-length", "transfer-encoding", "connection", "accept",
  "content-type", "mcp-session-id", "mcp-protocol-version", "upgrade", "proxy-authorization"]);
// Mirrors web_server.valid_name (Python \w is Unicode-aware) and the OAuth scope rule.
const NAME_RE = /^[\p{L}\p{M}\p{N}_.-]{1,100}$/u;
const OAUTH_NAME_RE = /^[a-z0-9][a-z0-9_-]{0,63}$/;
const RESERVED_NAMES = new Set(["mcp-panel", "node_repl", ".", ".."]);

class FormError extends Error {
  constructor(field, message) { super(message); this.field = field; }
}

function splitNames(value) {
  return [...new Set(String(value || "").split(/[\s,]+/).map((s) => s.trim()).filter(Boolean))];
}

function validateName(value, { existing = true, oauth = false } = {}) {
  const v = String(value || "").trim();
  if (!v) return t("f.nameRequired");
  if (RESERVED_NAMES.has(v)) return t("f.nameReserved", { name: v });
  if (!NAME_RE.test(v)) return t("f.nameChars");
  if (oauth && !OAUTH_NAME_RE.test(v)) return t("f.oauthName");
  if (existing && servers().some((s) => s.name.toLowerCase() === v.toLowerCase())) return t("f.nameTaken");
  return null;
}

function checkUrl(value, { httpsOnly = false } = {}) {
  const v = String(value || "").trim();
  if (!v || /\s/.test(v)) return t("f.urlBad");
  let u;
  try { u = new URL(v); } catch { return t("f.urlBad"); }
  if (u.username || u.password || u.hash) return t("f.urlBad");
  if (u.search) return t("f.urlQuery");
  const local = ["localhost", "127.0.0.1", "[::1]"].includes(u.hostname);
  if (u.protocol === "https:") return null;
  if (httpsOnly) return t("f.oauthHttps");
  if (u.protocol === "http:" && local) return null;
  return t("f.urlBad");
}

function validJsonPath(p) {
  return /^[A-Za-z]:[\\/]/.test(p) && /\.json$/i.test(p) && !p.slice(2).includes(":") && !p.includes("\0");
}
const validPointer = (p) => typeof p === "string" && p.startsWith("/") && p.length <= 512 && !/~(?![01])/.test(p);
const validEndpoint = (p) => p.startsWith("/") && !p.startsWith("//") && /^[\x21-\x7e]+$/.test(p) && !/[ ?#\\]/.test(p);

// Doubles lone backslashes inside JSON strings so Windows paths parse ("D:\Apps" -> "D:\\Apps").
function fixBackslashes(text) {
  let out = "";
  let inStr = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (!inStr) { if (c === '"') inStr = true; out += c; continue; }
    if (c === "\\") {
      const n = text[i + 1];
      if (n === "\\" || n === '"') { out += c + n; i++; continue; }
      out += "\\\\";
      continue;
    }
    if (c === '"') inStr = false;
    out += c;
  }
  return out;
}

function hasControlChars(v) {
  if (typeof v === "string") return /[\b\f\n\r\t]/.test(v);
  if (Array.isArray(v)) return v.some(hasControlChars);
  if (v && typeof v === "object") return Object.values(v).some(hasControlChars);
  return false;
}

function parseLooseJson(text) {
  let strict;
  let strictOk = false;
  try { strict = JSON.parse(text); strictOk = true; } catch { /* try the fixed form */ }
  const looksLikePath = /[A-Za-z]:\\(?!\\)/.test(text);
  if (strictOk && !(looksLikePath && hasControlChars(strict))) return { value: strict, fixed: false };
  try { return { value: JSON.parse(fixBackslashes(text)), fixed: true }; } catch { /* fall through */ }
  if (strictOk) return { value: strict, fixed: false };
  return null;
}

// Windows-friendly command line splitter: quotes group, backslashes are literal.
function splitCommandLine(input) {
  const s = input.replace(/[\^`\\][ \t]*\r?\n/g, " ").replace(/\r?\n/g, " ").trim();
  const out = [];
  let cur = "";
  let has = false;
  let q = null;
  for (let i = 0; i < s.length; i++) {
    const c = s[i];
    if (q) {
      if (c === q) {
        if (q === '"' && s[i + 1] === '"') { cur += '"'; i++; continue; }
        q = null;
        continue;
      }
      if (c === "\\" && q === '"' && s[i + 1] === '"' && i + 2 < s.length && !/\s/.test(s[i + 2])) { cur += '"'; i++; continue; }
      cur += c;
      continue;
    }
    if (c === '"' || c === "'") { q = c; has = true; continue; }
    if (/\s/.test(c)) { if (has) { out.push(cur); cur = ""; has = false; } continue; }
    cur += c;
    has = true;
  }
  if (has) out.push(cur);
  if (out[0] === "&") out.shift();
  return out;
}

function entryToFill(entry, name) {
  if (!entry || typeof entry !== "object") return null;
  const url = entry.url || entry.httpUrl || entry.serverUrl;
  if (url && !entry.command) return { url: String(url), name };
  let command = entry.command;
  let args = Array.isArray(entry.args) ? entry.args.map(String) : [];
  if (Array.isArray(command)) { [command, ...args] = command.map(String); }
  if (typeof command !== "string" || !command) return null;
  const env = [];
  const envObj = entry.env || entry.environment;
  if (envObj && typeof envObj === "object") {
    for (const [k, v] of Object.entries(envObj)) {
      const m = /^(?:\$\{(?:env:)?([A-Za-z_]\w*)\}|\{env:([A-Za-z_]\w*)\})$/.exec(String(v));
      if (m) env.push({ name: k, mode: "ref", value: (m[1] || m[2]) === k ? "" : (m[1] || m[2]) });
      else env.push({ name: k, mode: "direct", value: String(v) });
    }
  }
  return { command, args, env, name, cwd: typeof entry.cwd === "string" ? entry.cwd : undefined };
}

function smartParse(raw) {
  const text = String(raw || "").trim();
  if (!text) return { error: t("quick.empty") };
  if (/^https?:\/\/\S+$/i.test(text)) return { url: text };
  if (/^[{["]/.test(text)) {
    let parsed = parseLooseJson(text);
    if (!parsed && text.startsWith('"')) parsed = parseLooseJson(`{${text.replace(/,\s*$/, "")}}`);
    if (parsed) {
      const v = parsed.value;
      if (Array.isArray(v)) {
        if (v.length && v.every((x) => typeof x === "string")) return { command: v[0], args: v.slice(1), env: [], fixed: parsed.fixed, json: true };
        return { error: t("quick.failed") };
      }
      if (v && typeof v === "object") {
        const map = v.mcpServers || v.servers || v.mcp_servers || v.mcp?.servers || v.context_servers;
        if (map && typeof map === "object") {
          const names = Object.keys(map);
          if (names.length > 1) return { multi: true, text };
          if (names.length === 1) { const f = entryToFill(map[names[0]], names[0]); if (f) return { ...f, fixed: parsed.fixed, json: true }; }
          return { error: t("quick.failed") };
        }
        if (v.command || v.url || v.httpUrl || v.serverUrl) {
          const f = entryToFill(v);
          if (f) return { ...f, fixed: parsed.fixed, json: true };
        }
        const keys = Object.keys(v);
        const nested = keys.filter((k) => v[k] && typeof v[k] === "object" && (v[k].command || v[k].url));
        if (nested.length > 1) return { multi: true, text };
        if (nested.length === 1) { const f = entryToFill(v[nested[0]], nested[0]); if (f) return { ...f, fixed: parsed.fixed, json: true }; }
      }
      return { error: t("quick.failed") };
    }
    if (text.startsWith("{") || text.startsWith("[")) return { error: t("quick.failed") };
  }
  const tokens = splitCommandLine(text);
  if (!tokens.length) return { error: t("quick.failed") };
  // "claude mcp add [opts] name -- cmd args" / "codex mcp add name -- cmd args"
  const addAt = tokens.findIndex((tk, i) => tk === "add" && tokens[i - 1] === "mcp");
  const dashAt = tokens.indexOf("--");
  if (addAt >= 0 && dashAt > addAt && dashAt < tokens.length - 1) {
    let name;
    const env = [];
    const withValue = new Set(["-s", "--scope", "-t", "--transport", "-H", "--header"]);
    for (let i = addAt + 1; i < dashAt; i++) {
      const tk = tokens[i];
      if (tk === "-e" || tk === "--env") {
        const kv = tokens[++i] || "";
        const eq = kv.indexOf("=");
        if (eq > 0) env.push({ name: kv.slice(0, eq), mode: "direct", value: kv.slice(eq + 1) });
      } else if (withValue.has(tk)) i++;
      else if (!tk.startsWith("-") && !name) name = tk;
    }
    const [command, ...args] = tokens.slice(dashAt + 1);
    return { command, args, env, name };
  }
  const [command, ...args] = tokens;
  return { command, args, env: [] };
}

/* ==========================================================================
   Form building blocks
   ========================================================================== */
function field(label, control, opts = {}) {
  const { hint, key, reg, optional, reassure, cls } = opts;
  const wrap = h("div", { class: ["field", cls], dataset: key ? { field: key } : undefined },
    label ? h("div", { class: "field-label" }, label, optional ? h("span", { class: "opt", text: `(${t("common.optional")})` }) : null) : null,
    control,
    hint ? h("div", { class: ["hint", reassure && "reassure"], text: hint }) : null,
    h("div", { class: "err-msg", role: "alert" }));
  if (key && reg) reg[key] = wrap;
  return wrap;
}

function clearFieldError(el) {
  const f = el?.closest?.(".field");
  if (f) f.classList.remove("invalid");
}

const FIELD_ALIASES = {
  env_vars: "env", env_from: "env", env: "env", args: "args", command: "command", cwd: "cwd", url: "url",
  connection_file: "file", startup_timeout_sec: "startup", tool_timeout_sec: "timeout",
  env_http_headers: "headers", bearer_token_env_var: "bearer", enabled_tools: "allowed", disabled_tools: "blocked",
  confirm_tools: "confirm", read_tools: "read", pinned_tools: "pinned", description: "description", clients: "agents",
  timeouts: "timeout", text: "paste", filePath: "paste",
};

function showFieldError(reg, key, message) {
  const k = reg[key] ? key : FIELD_ALIASES[key];
  const wrap = k && reg[k];
  if (!wrap) return false;
  wrap.classList.add("invalid");
  const msg = wrap.querySelector(":scope > .err-msg");
  if (msg) msg.textContent = message;
  let p = wrap.parentElement;
  while (p) { if (p.tagName === "DETAILS") p.open = true; p = p.parentElement; }
  wrap.scrollIntoView({ block: "center", behavior: "smooth" });
  const focusable = wrap.querySelector("input:not([type=checkbox]), textarea, select");
  focusable?.focus({ preventScroll: true });
  return true;
}

function clearErrors(reg) {
  for (const w of Object.values(reg)) w.classList.remove("invalid");
}

function bindInput(model, key, props = {}) {
  const { mono, placeholder, type = "text", onInput, ...rest } = props;
  const el = h("input", {
    class: ["input", mono && "mono"], type, value: model[key] ?? "", placeholder, spellcheck: false, autocomplete: "off", ...rest,
  });
  el.addEventListener("input", () => { model[key] = el.value; clearFieldError(el); onInput?.(el.value); });
  return el;
}

function pickerButton(label, iconName, pick, onPicked, props = {}) {
  const b = btn(label, { ...props }, iconName);
  b.addEventListener("click", async () => {
    setBusy(b, true);
    try { const p = await pick(); if (p) onPicked(p); } catch (e) { toastError(e); }
    finally { setBusy(b, false); }
  });
  return b;
}

function seg(options, value, onChange, cls) {
  const el = h("div", { class: ["seg", cls], role: "radiogroup" });
  const render = (v) => el.replaceChildren(...options.map((o) => h("button", {
    type: "button", class: o.value === v ? "on" : "", role: "radio", "aria-checked": o.value === v ? "true" : "false",
    disabled: o.disabled, title: o.title,
    onClick: () => { if (o.value !== v) { render(o.value); onChange(o.value); } },
  }, o.dot ? h("i", { class: "dot", style: { background: o.dot } }) : null, o.label)));
  render(value);
  return el;
}

function switchCtl(checked, label, onChange, props = {}) {
  const inp = h("input", { type: "checkbox", checked, disabled: props.disabled, role: "switch" });
  if (props.indeterminate) inp.indeterminate = true;
  inp.addEventListener("change", () => onChange(inp.checked, inp));
  return h("label", { class: "switch", title: props.title }, inp, h("span", { class: "track" }), label ? h("span", { text: label }) : null);
}

/* Agent picker chips (used in add modal, editor apply-to, delete). */
function agentPicker(selected, { ids, onChange, showAll = true, disabledIds = new Set(), subs = {} } = {}) {
  const wrap = h("div", { class: "stack", style: { gap: "8px" } });
  const list = ids || connectedIds();
  const render = () => {
    const chips = h("div", { class: "agent-chips" }, list.map((id) => {
      const on = selected.has(id);
      const dis = disabledIds.has(id);
      return h("button", {
        type: "button", class: ["agent-chip", on && "on"], disabled: dis, "aria-pressed": on ? "true" : "false",
        onClick: () => { if (on) selected.delete(id); else selected.add(id); clearFieldError(wrap); render(); onChange?.(); },
      }, h("span", { class: "box" }, icon("check")), h("i", { class: "dot", style: { background: clientColor(id) } }),
        clientLabel(id), subs[id] ? h("span", { class: "sub", text: subs[id] }) : null);
    }));
    const links = showAll && list.length > 1 ? h("div", { class: "row-flex", style: { gap: "12px" } },
      h("button", { type: "button", class: "link-btn", text: t("common.selectAll"), onClick: () => { list.forEach((id) => !disabledIds.has(id) && selected.add(id)); render(); onChange?.(); } }),
      h("button", { type: "button", class: "link-btn muted", text: t("common.selectNone"), onClick: () => { selected.clear(); render(); onChange?.(); } })) : null;
    wrap.replaceChildren(chips, links || "");
  };
  render();
  return wrap;
}

/* --------------------------------------------------------------------------
   Argument list editor (rows <-> JSON array)
   -------------------------------------------------------------------------- */
function ArgsEditor(model, onChange) {
  const root = h("div", { class: "args" });
  const rows = h("div", { class: "args" });
  const ta = h("textarea", { class: "input mono", rows: 3, spellcheck: false, hidden: true, "aria-label": t("f.args") });
  const jsonHint = h("div", { class: "hint", hidden: true });
  let jsonMode = false;
  let jsonValid = true;

  const changed = () => onChange?.();
  const focusRow = (i) => requestAnimationFrame(() => rows.querySelectorAll("input")[i]?.focus());

  function renderRows() {
    rows.replaceChildren();
    if (!model.args.length) rows.append(h("div", { class: "args-empty", text: t("f.argsEmpty") }));
    model.args.forEach((value, i) => {
      const inp = h("input", { class: "input mono", value, placeholder: t("f.argPh"), spellcheck: false, autocomplete: "off", "aria-label": `${t("f.args")} ${i + 1}` });
      inp.addEventListener("input", () => { model.args[i] = inp.value; clearFieldError(root); changed(); });
      inp.addEventListener("paste", (e) => {
        const text = e.clipboardData?.getData("text") || "";
        if (!/\r?\n/.test(text.trim())) return;
        e.preventDefault();
        const lines = text.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
        model.args.splice(i, 1, ...lines);
        renderRows(); changed(); focusRow(i + lines.length - 1);
      });
      inp.addEventListener("keydown", (e) => {
        if (e.key === "Enter" && !e.ctrlKey) { e.preventDefault(); model.args.splice(i + 1, 0, ""); renderRows(); changed(); focusRow(i + 1); }
        else if (e.key === "Backspace" && inp.value === "" && model.args.length > 0) { e.preventDefault(); model.args.splice(i, 1); renderRows(); changed(); focusRow(Math.max(0, i - 1)); }
        else if (e.key === "ArrowUp" && e.altKey && i > 0) { e.preventDefault(); move(i, -1); }
        else if (e.key === "ArrowDown" && e.altKey && i < model.args.length - 1) { e.preventDefault(); move(i, 1); }
      });
      const fileBtn = pickerButton(t("common.file"), null, () => pickFile("any"), (p) => { model.args[i] = p; inp.value = p; changed(); }, { size: "sm" });
      rows.append(h("div", { class: "arg-row" },
        h("span", { class: "idx", text: String(i + 1) }),
        h("div", { class: "input-row" }, inp, fileBtn),
        h("div", { class: "tools-inline" },
          btn(t("common.moveUp"), { iconOnly: true, variant: "ghost", size: "sm", disabled: i === 0, onClick: () => move(i, -1) }, "up"),
          btn(t("common.moveDown"), { iconOnly: true, variant: "ghost", size: "sm", disabled: i === model.args.length - 1, onClick: () => move(i, 1) }, "down"),
          btn(t("common.remove"), { iconOnly: true, variant: "ghost", size: "sm", onClick: () => { model.args.splice(i, 1); renderRows(); changed(); } }, "x"))));
    });
  }
  function move(i, d) {
    const [v] = model.args.splice(i, 1);
    model.args.splice(i + d, 0, v);
    renderRows(); changed(); focusRow(i + d);
  }
  function parseTa() {
    const txt = ta.value.trim();
    if (!txt) return { value: [], fixed: false };
    const p = parseLooseJson(txt);
    if (!p || !Array.isArray(p.value) || !p.value.every((x) => typeof x === "string" || typeof x === "number")) return null;
    return { value: p.value.map(String), fixed: p.fixed };
  }
  ta.addEventListener("input", () => {
    const p = parseTa();
    jsonValid = !!p;
    if (p) { model.args = p.value; changed(); clearFieldError(root); }
    jsonHint.hidden = false;
    jsonHint.textContent = p ? (p.fixed ? t("f.argsJsonFixed") : "") : t("f.argsJsonBad");
    jsonHint.style.color = p ? "var(--text-3)" : "var(--danger)";
  });
  const toggle = h("button", { type: "button", class: "link-btn", text: t("f.argsJson") });
  toggle.addEventListener("click", () => {
    if (!jsonMode) {
      ta.value = model.args.length ? JSON.stringify(model.args).replace(/","/g, '", "') : "[]";
      jsonMode = true; jsonValid = true;
      ta.hidden = false; rows.hidden = true; addBtn.hidden = true; jsonHint.hidden = true;
      toggle.textContent = t("f.argsList");
      ta.focus();
    } else {
      const p = parseTa();
      if (!p) { jsonHint.hidden = false; jsonHint.textContent = t("f.argsJsonBad"); jsonHint.style.color = "var(--danger)"; return; }
      model.args = p.value;
      jsonMode = false; jsonValid = true;
      ta.hidden = true; rows.hidden = false; addBtn.hidden = false; jsonHint.hidden = true;
      toggle.textContent = t("f.argsJson");
      renderRows(); changed();
    }
  });
  const addBtn = btn(t("f.addArg"), { size: "sm", onClick: () => { model.args.push(""); renderRows(); changed(); focusRow(model.args.length - 1); } }, "plus");
  append(root, [rows, ta, jsonHint, h("div", { class: "args-foot" }, addBtn, toggle)]);
  renderRows();
  return {
    el: root,
    refresh() {
      if (jsonMode) ta.value = JSON.stringify(model.args).replace(/","/g, '", "');
      else renderRows();
    },
    valid: () => !jsonMode || jsonValid,
  };
}

/* --------------------------------------------------------------------------
   Env var table (STDIO) and header table (HTTP)
   -------------------------------------------------------------------------- */
let rowSeq = 0;
function EnvTable(model, onChange) {
  const root = h("div", { class: "kv" });
  function render(focusLast = false) {
    root.replaceChildren();
    if (model.env.length) {
      root.append(h("div", { class: "kv-head hide-sm" },
        h("span", { text: t("f.envName") }), h("span", { text: t("f.envMode") }), h("span", { text: t("f.envValue") }), h("span")));
    }
    model.env.forEach((row, i) => {
      const name = h("input", { class: "input mono", value: row.name, placeholder: "API_HOME", spellcheck: false, autocomplete: "off", "aria-label": t("f.envName") });
      name.addEventListener("input", () => { row.name = name.value; clearFieldError(root); onChange?.(); });
      const mode = h("select", { class: "input", "aria-label": t("f.envMode") },
        h("option", { value: "direct", text: t("f.envDirect"), selected: row.mode === "direct" }),
        h("option", { value: "ref", text: t("f.envRef"), selected: row.mode === "ref" }));
      mode.addEventListener("change", () => { row.mode = mode.value; if (row.mode === "ref") row.revealed = true; render(); onChange?.(); });
      let valueCell;
      if (row.mode === "direct") {
        const val = h("input", { class: "input mono", type: row.revealed ? "text" : "password", value: row.value, spellcheck: false, autocomplete: "new-password", "aria-label": t("f.envValue") });
        val.addEventListener("input", () => { row.value = val.value; onChange?.(); });
        const eye = btn(row.revealed ? t("common.hide") : t("common.show"), {
          iconOnly: true, size: "sm", onClick: () => { row.revealed = !row.revealed; render(); },
        }, row.revealed ? "eyeOff" : "eye");
        const folder = pickerButton(t("common.chooseFolder"), "folder", () => pickFolder(), (p) => { row.value = p; row.revealed = true; render(); onChange?.(); }, { iconOnly: true, size: "sm" });
        valueCell = h("div", { class: "secret-wrap" }, val, eye, folder);
      } else {
        const val = h("input", { class: "input mono", value: row.value, placeholder: t("f.envRefPh"), spellcheck: false, autocomplete: "off", "aria-label": t("f.envValue") });
        val.addEventListener("input", () => { row.value = val.value; clearFieldError(root); onChange?.(); });
        valueCell = val;
      }
      root.append(h("div", { class: "kv-row" }, name, mode, valueCell,
        btn(t("common.remove"), { iconOnly: true, variant: "ghost", size: "sm", onClick: () => { model.env.splice(i, 1); render(); onChange?.(); } }, "x")));
    });
    root.append(h("div", null, btn(t("f.envAdd"), {
      size: "sm", onClick: () => { model.env.push({ id: ++rowSeq, name: "", mode: "direct", value: "", revealed: true }); render(true); onChange?.(); },
    }, "plus")));
    if (focusLast) requestAnimationFrame(() => root.querySelectorAll(".kv-row input.mono")[(model.env.length - 1) * 2]?.focus());
  }
  render();
  return { el: root, refresh: () => render() };
}

function HeaderTable(model, onChange) {
  const root = h("div", { class: "kv" });
  function render(focusLast = false) {
    root.replaceChildren();
    if (model.headers.length) root.append(h("div", { class: "kv-head http hide-sm" }, h("span", { text: t("f.headerName") }), h("span", { text: t("f.headerVar") }), h("span")));
    model.headers.forEach((row, i) => {
      const name = h("input", { class: "input mono", value: row.name, placeholder: "X-API-Key", spellcheck: false, autocomplete: "off", "aria-label": t("f.headerName") });
      name.addEventListener("input", () => { row.name = name.value; clearFieldError(root); onChange?.(); });
      const v = h("input", { class: "input mono", value: row.var, placeholder: "MY_API_KEY", spellcheck: false, autocomplete: "off", "aria-label": t("f.headerVar") });
      v.addEventListener("input", () => { row.var = v.value; clearFieldError(root); onChange?.(); });
      root.append(h("div", { class: "kv-row http" }, name, v,
        btn(t("common.remove"), { iconOnly: true, variant: "ghost", size: "sm", onClick: () => { model.headers.splice(i, 1); render(); onChange?.(); } }, "x")));
    });
    root.append(h("div", null, btn(t("f.headerAdd"), { size: "sm", onClick: () => { model.headers.push({ id: ++rowSeq, name: "", var: "" }); render(true); onChange?.(); } }, "plus")));
    if (focusLast) requestAnimationFrame(() => root.querySelectorAll(".kv-row input")[(model.headers.length - 1) * 2]?.focus());
  }
  render();
  return { el: root, refresh: () => render() };
}

/* --------------------------------------------------------------------------
   ConfigForm — shared by Add modal and drawer editor
   -------------------------------------------------------------------------- */
const OPTION_KEYS = ["description", "startup_timeout_sec", "tool_timeout_sec", "enabled_tools", "disabled_tools", "confirm_tools", "read_tools", "pinned_tools"];

function initModel(cfg, varies) {
  const v = (key, val) => (varies.has(key) ? "" : val);
  const env = [];
  for (const [k, val] of Object.entries(cfg.env || {})) env.push({ id: ++rowSeq, name: k, mode: "direct", value: String(val ?? ""), revealed: false });
  for (const k of cfg.env_vars || []) env.push({ id: ++rowSeq, name: k, mode: "ref", value: "", revealed: true });
  for (const [k, val] of Object.entries(cfg.env_from || {})) env.push({ id: ++rowSeq, name: k, mode: "ref", value: String(val), revealed: true });
  const headers = Object.entries(cfg.env_http_headers || {}).map(([k, val]) => ({ id: ++rowSeq, name: k, var: String(val) }));
  const cf = cfg.connection_file || {};
  return {
    command: cfg.command || "",
    args: Array.isArray(cfg.args) ? cfg.args.map(String) : [],
    cwd: cfg.cwd || "",
    env,
    url: cfg.url || "",
    bearer: cfg.bearer_token_env_var || "",
    headers,
    file: {
      path: cf.path || "",
      addr: cf.url ? "url" : "port",
      port: cf.port || "/port",
      endpoint: cf.endpoint || "/mcp",
      url: cf.url || "/url",
      auth: cf.token ? (cf.header ? "header" : "bearer") : "none",
      token: cf.token || "/token",
      header: cf.header || "X-API-Key",
    },
    description: v("description", cfg.description || ""),
    startup: v("startup_timeout_sec", String(cfg.startup_timeout_sec ?? 10)),
    timeout: v("tool_timeout_sec", String(cfg.tool_timeout_sec ?? 120)),
    restrict: varies.has("enabled_tools") ? false : Array.isArray(cfg.enabled_tools),
    allowed: v("enabled_tools", (cfg.enabled_tools || []).join(", ")),
    blocked: v("disabled_tools", (cfg.disabled_tools || []).join(", ")),
    confirm: v("confirm_tools", (cfg.confirm_tools || []).join(", ")),
    read: v("read_tools", (cfg.read_tools || []).join(", ")),
    pinned: v("pinned_tools", (cfg.pinned_tools || []).join(", ")),
  };
}

const snapshot = (m) => JSON.stringify(m, (k, v) => (k === "id" || k === "revealed" ? undefined : v));

function ConfigForm({ kind = "stdio", config = null, optionsOnly = false, varies = new Set(), preserve = null, onChange } = {}) {
  const cfg = config || {};
  const reg = {};
  const m = initModel(cfg, varies);
  const initial = snapshot(m);
  const changed = () => onChange?.();
  const variesPh = (key, ph) => (varies.has(key) ? t("editor.varies") : ph);

  let argsEd = null;
  let envTable = null;
  let headerTable = null;
  const refs = {};
  const mainEls = [];

  if (!optionsOnly && kind === "stdio") {
    refs.command = bindInput(m, "command", { mono: true, placeholder: t("f.commandPh"), onInput: changed, "aria-label": t("f.command") });
    const browse = pickerButton(t("common.browse"), "file", () => pickFile("exe"), (p) => { m.command = p; refs.command.value = p; clearFieldError(refs.command); changed(); });
    argsEd = ArgsEditor(m, changed);
    mainEls.push(
      field(t("f.command"), h("div", { class: "input-row" }, refs.command, browse), { key: "command", reg }),
      field(t("f.args"), argsEd.el, { key: "args", reg, hint: t("f.argsHint") }));
  } else if (!optionsOnly && kind === "http") {
    refs.url = bindInput(m, "url", { mono: true, placeholder: t("f.urlPh"), onInput: changed, "aria-label": t("f.url") });
    refs.bearer = bindInput(m, "bearer", { mono: true, placeholder: t("f.bearerPh"), onInput: changed });
    mainEls.push(
      field(t("f.url"), refs.url, { key: "url", reg, hint: t("f.urlHint") }),
      field(t("f.bearer"), refs.bearer, { key: "bearer", reg, hint: t("f.bearerHint"), optional: true }));
  } else if (!optionsOnly && kind === "json") {
    const f = m.file;
    refs.path = bindInput(f, "path", { mono: true, placeholder: t("f.jsonFilePh"), onInput: changed });
    const browse = pickerButton(t("common.chooseFile"), "fileJson", () => pickFile("json"), (p) => { f.path = p; refs.path.value = p; clearFieldError(refs.path); changed(); });
    const addrBox = h("div", { class: "stack", style: { gap: "10px" } });
    const renderAddr = () => {
      addrBox.replaceChildren(
        seg([{ value: "port", label: t("f.addrPort") }, { value: "url", label: t("f.addrUrl") }], f.addr, (v) => { f.addr = v; renderAddr(); changed(); }),
        f.addr === "port"
          ? h("div", { class: "field-row" },
            field(t("f.portPointer"), bindInput(f, "port", { mono: true, placeholder: "/port", onInput: changed })),
            field(t("f.endpoint"), bindInput(f, "endpoint", { mono: true, placeholder: "/mcp", onInput: changed })))
          : field(t("f.urlPointer"), bindInput(f, "url", { mono: true, placeholder: "/url", onInput: changed })),
        h("div", { class: "hint", text: t("f.pointerHint") }));
    };
    renderAddr();
    const authBox = h("div", { class: "stack", style: { gap: "10px" } });
    const renderAuth = () => {
      setChildren(authBox,
        seg([{ value: "none", label: t("f.authNone") }, { value: "bearer", label: t("f.authBearer") }, { value: "header", label: t("f.authHeader") }], f.auth, (v) => { f.auth = v; renderAuth(); changed(); }),
        f.auth === "none" ? null : h("div", { class: "field-row" },
          field(t("f.tokenPointer"), bindInput(f, "token", { mono: true, placeholder: "/token", onInput: changed })),
          f.auth === "header" ? field(t("f.headerNameLabel"), bindInput(f, "header", { mono: true, placeholder: "X-API-Key", onInput: changed })) : h("div")));
    };
    renderAuth();
    mainEls.push(
      field(t("f.jsonFile"), h("div", { class: "input-row" }, refs.path, browse), { key: "file", reg, hint: t("f.jsonFileHint") }),
      field(t("f.address"), addrBox, { key: "address", reg }),
      field(t("f.fileAuth"), authBox, { key: "fileauth", reg }));
  }

  // Sections ---------------------------------------------------------------
  const sections = [];
  sections.push({
    key: "description", plain: true,
    el: field(t("f.description"), bindInput(m, "description", { placeholder: variesPh("description", t("f.descriptionPh")), onInput: changed }), { key: "description", reg, optional: true }),
  });
  if (!optionsOnly && kind === "stdio") {
    envTable = EnvTable(m, changed);
    sections.push({ key: "env", title: t("f.env"), open: m.env.length > 0, count: m.env.length, el: field(null, h("div", { class: "stack", style: { gap: "8px" } }, h("div", { class: "hint", text: t("f.envHint") }), envTable.el), { key: "env", reg }) });
  }
  if (!optionsOnly && kind === "http") {
    headerTable = HeaderTable(m, changed);
    sections.push({ key: "headers", title: t("f.headers"), open: m.headers.length > 0, count: m.headers.length, el: field(null, headerTable.el, { key: "headers", reg }) });
  }
  const runRow = h("div", { class: "field-row" },
    field(`${t("f.startup")} (${t("common.seconds")})`, bindInput(m, "startup", { type: "number", min: 0, max: 86400, step: "any", placeholder: variesPh("startup_timeout_sec", "10"), onInput: changed }), { key: "startup", reg }),
    field(`${t("f.toolTimeout")} (${t("common.seconds")})`, bindInput(m, "timeout", { type: "number", min: 0, max: 86400, step: "any", placeholder: variesPh("tool_timeout_sec", "120"), onInput: changed }), { key: "timeout", reg, hint: t("f.toolTimeoutHint"), reassure: true }));
  const runEls = [runRow];
  if (!optionsOnly && kind === "stdio") {
    refs.cwd = bindInput(m, "cwd", { mono: true, placeholder: t("f.cwdPh"), onInput: changed });
    runEls.push(field(t("f.cwd"), h("div", { class: "input-row" }, refs.cwd,
      pickerButton(t("common.chooseFolder"), "folder", () => pickFolder(), (p) => { m.cwd = p; refs.cwd.value = p; changed(); })), { key: "cwd", reg, optional: true }));
  }
  const runChanged = (cfg.startup_timeout_sec !== undefined && cfg.startup_timeout_sec !== 10) || (cfg.tool_timeout_sec !== undefined && cfg.tool_timeout_sec !== 120) || !!cfg.cwd;
  sections.push({ key: "run", title: t("f.run"), open: runChanged, el: h("div", { class: "stack" }, runEls) });

  const allowedInput = bindInput(m, "allowed", { mono: true, placeholder: variesPh("enabled_tools", "read_file, search"), onInput: changed, disabled: !m.restrict });
  const policyEls = h("div", { class: "stack" },
    h("div", { class: "hint", text: t("f.policyHint") }),
    switchCtl(m.restrict, t("f.restrict"), (on) => { m.restrict = on; allowedInput.disabled = !on; if (on) allowedInput.focus(); changed(); }),
    field(t("f.allowed"), allowedInput, { key: "allowed", reg }),
    h("div", { class: "field-grid-policy" },
      field(t("f.blocked"), bindInput(m, "blocked", { mono: true, placeholder: variesPh("disabled_tools", ""), onInput: changed }), { key: "blocked", reg }),
      field(t("f.confirm"), bindInput(m, "confirm", { mono: true, placeholder: variesPh("confirm_tools", ""), onInput: changed }), { key: "confirm", reg }),
      field(t("f.read"), bindInput(m, "read", { mono: true, placeholder: variesPh("read_tools", ""), onInput: changed }), { key: "read", reg, hint: t("f.readHint") }),
      field(t("f.pinned"), bindInput(m, "pinned", { mono: true, placeholder: variesPh("pinned_tools", ""), onInput: changed }), { key: "pinned", reg, hint: t("f.pinnedHint") })));
  const policyCount = ["enabled_tools", "disabled_tools", "confirm_tools", "read_tools", "pinned_tools"]
    .filter((k) => (k === "enabled_tools" ? Array.isArray(cfg[k]) : Array.isArray(cfg[k]) && cfg[k].length > 0)).length;
  sections.push({ key: "policy", title: t("f.policy"), open: policyCount > 0, count: policyCount, el: policyEls });

  // Reading ----------------------------------------------------------------
  // Empty means "use the default". Fractional seconds are valid.
  function parseTimeout(raw, key) {
    const s = String(raw ?? "").trim();
    if (reg[key]?.querySelector("input")?.validity.badInput) throw new FormError(key, t("f.timeoutBad"));
    if (!s) return undefined;
    const n = Number(s);
    if (!(n > 0 && n <= 86400)) throw new FormError(key, t("f.timeoutBad"));
    return n;
  }

  function readOptions(out) {
    if (m.description.trim()) out.description = m.description.trim();
    const st = parseTimeout(m.startup, "startup");
    const tt = parseTimeout(m.timeout, "timeout");
    if (st !== undefined && (st !== 10 || cfg.startup_timeout_sec !== undefined)) out.startup_timeout_sec = st;
    if (tt !== undefined && (tt !== 120 || cfg.tool_timeout_sec !== undefined)) out.tool_timeout_sec = tt;
    if (m.restrict) out.enabled_tools = splitNames(m.allowed);
    for (const [key, mk] of [["disabled_tools", "blocked"], ["confirm_tools", "confirm"], ["read_tools", "read"], ["pinned_tools", "pinned"]]) {
      const list = splitNames(m[mk]);
      if (list.length) out[key] = list;
    }
  }

  function read() {
    clearErrors(reg);
    const out = {};
    if (!optionsOnly && kind === "stdio") {
      const command = m.command.trim();
      if (!command) throw new FormError("command", t("f.commandRequired"));
      if (argsEd && !argsEd.valid()) throw new FormError("args", t("f.argsJsonBad"));
      out.command = command;
      const args = m.args.filter((a) => a !== "");
      if (args.length) out.args = args;
      if (m.cwd.trim()) out.cwd = m.cwd.trim();
      const env = {}; const envVars = []; const envFrom = {};
      const seen = new Set();
      for (const row of m.env) {
        const name = row.name.trim();
        if (!name && !row.value) continue;
        if (!name || name.includes("=") || seen.has(name.toLowerCase())) throw new FormError("env", t("f.envBadName"));
        seen.add(name.toLowerCase());
        if (row.mode === "direct") env[name] = row.value;
        else {
          const ref = row.value.trim() || name;
          if (!VARIABLE.test(ref)) throw new FormError("env", t("f.envBadRef"));
          if (ref === name) envVars.push(name); else envFrom[name] = ref;
        }
      }
      if (Object.keys(env).length) out.env = env;
      if (envVars.length) out.env_vars = envVars;
      if (Object.keys(envFrom).length) out.env_from = envFrom;
    } else if (!optionsOnly && kind === "http") {
      const url = m.url.trim();
      const err = checkUrl(url);
      if (err) throw new FormError("url", err);
      out.url = url;
      const headers = {};
      const seen = new Set();
      for (const row of m.headers) {
        const name = row.name.trim(); const v = row.var.trim();
        if (!name && !v) continue;
        const low = name.toLowerCase();
        if (!HEADER.test(name) || RESERVED_HEADERS.has(low) || seen.has(low) || !VARIABLE.test(v)) throw new FormError("headers", t("f.headerBad"));
        seen.add(low);
        headers[name] = v;
      }
      if (Object.keys(headers).length) out.env_http_headers = headers;
      const bearer = m.bearer.trim();
      if (bearer) {
        if (!VARIABLE.test(bearer) || seen.has("authorization")) throw new FormError("bearer", t("f.envBadRef"));
        out.bearer_token_env_var = bearer;
      }
    } else if (!optionsOnly && kind === "json") {
      const f = m.file;
      const path = f.path.trim();
      if (!validJsonPath(path)) throw new FormError("file", t("f.jsonFileBad"));
      const spec = { path };
      if (f.addr === "port") {
        if (!validPointer(f.port.trim())) throw new FormError("address", t("f.pointerBad"));
        const ep = f.endpoint.trim() || "/mcp";
        if (!validEndpoint(ep)) throw new FormError("address", t("f.endpointBad"));
        spec.port = f.port.trim();
        if (ep !== "/mcp") spec.endpoint = ep;
      } else {
        if (!validPointer(f.url.trim())) throw new FormError("address", t("f.pointerBad"));
        spec.url = f.url.trim();
      }
      if (f.auth !== "none") {
        if (!validPointer(f.token.trim())) throw new FormError("fileauth", t("f.pointerBad"));
        spec.token = f.token.trim();
        if (f.auth === "header") {
          const hn = f.header.trim();
          if (!HEADER.test(hn) || RESERVED_HEADERS.has(hn.toLowerCase())) throw new FormError("fileauth", t("f.headerBad"));
          spec.header = hn;
        }
      }
      out.connection_file = spec;
    }
    readOptions(out);
    if (preserve) Object.assign(out, preserve);
    return out;
  }

  // Only the option fields the user changed (patch_options). null clears a key.
  function readPatch() {
    clearErrors(reg);
    const init = JSON.parse(initial);
    const out = {};
    if (m.description !== init.description) out.description = m.description.trim();
    if (m.startup !== init.startup) out.startup_timeout_sec = parseTimeout(m.startup, "startup") ?? 10;
    if (m.timeout !== init.timeout) out.tool_timeout_sec = parseTimeout(m.timeout, "timeout") ?? 120;
    if (m.restrict !== init.restrict || (m.restrict && m.allowed !== init.allowed)) out.enabled_tools = m.restrict ? splitNames(m.allowed) : null;
    for (const [key, mk] of [["disabled_tools", "blocked"], ["confirm_tools", "confirm"], ["read_tools", "read"], ["pinned_tools", "pinned"]]) {
      if (m[mk] !== init[mk]) out[key] = splitNames(m[mk]);
    }
    return out;
  }

  return {
    kind, optionsOnly, model: m, reg, main: mainEls, sections,
    read, readPatch,
    dirty: () => snapshot(m) !== initial,
    showError: (key, msg) => showFieldError(reg, key, msg),
    refreshMain() {
      if (refs.command) refs.command.value = m.command;
      if (refs.url) refs.url.value = m.url;
      if (refs.cwd) refs.cwd.value = m.cwd;
      argsEd?.refresh();
      envTable?.refresh();
    },
  };
}

function sectionTitleEl(s) {
  return h("h4", { class: "section-title", style: { margin: "4px 0 0" }, text: s.title });
}

/* ==========================================================================
   Drawer
   ========================================================================== */
function drawerDirty() {
  const d = S.drawer;
  if (!d) return false;
  const assignDirty = d.assign && assignmentDiff(serverByName(d.name), d.assign).changed;
  return !!(d.form?.dirty() || assignDirty);
}

function guardDirty(action) {
  if (!drawerDirty()) { action(); return; }
  S.drawer.pending = action;
  renderDrawerFoot();
  S.el.drawerFoot?.querySelector(".btn.danger")?.focus();
}

function openDrawer(name, extra = {}) {
  closeMenu();
  const go = () => {
    S.drawer = {
      name, scope: null, mode: "patch", base: null, applyTo: null, assign: null,
      results: extra.results || null, refreshing: false, toolQuery: "", toolClient: null,
      historyOpen: false, historyClient: null, history: null, historyLoading: false,
      form: null, formKey: "", pending: null,
    };
    const dr = $("#drawer");
    dr.classList.add("open");
    dr.setAttribute("aria-hidden", "false");
    renderDrawer(true);
    markSelectedRow();
    if (isOauthServer(serverByName(name) || { entries: {} })) loadHistory();
    requestAnimationFrame(() => dr.querySelector(".drawer-head .btn")?.focus({ preventScroll: true }));
  };
  if (S.drawer && S.drawer.name === name) return;
  if (S.drawer) guardDirty(go); else go();
}

function closeDrawer(force = false) {
  if (!S.drawer) return;
  const done = () => {
    S.drawer = null;
    const dr = $("#drawer");
    dr.classList.remove("open");
    dr.setAttribute("aria-hidden", "true");
    markSelectedRow();
    setTimeout(() => { if (!S.drawer) dr.replaceChildren(); }, 300);
  };
  if (force) done(); else guardDirty(done);
}

function markSelectedRow() {
  S.el.serverList?.querySelectorAll("tr.row").forEach((tr) => tr.classList.toggle("selected", tr.dataset.name === S.drawer?.name));
}

function assignmentDiff(srv, draft) {
  if (!srv || !draft) return { added: [], removed: [], changed: false };
  const { initial, selected } = draft;
  const added = [...selected].filter((id) => !initial.has(id));
  const removed = [...initial].filter((id) => !selected.has(id));
  return { added, removed, changed: added.length + removed.length > 0 };
}

function configsDiffer(srv, ids) {
  const strip = (c) => { const { enabled, ...rest } = c || {}; return JSON.stringify(sortKeys(rest)); };
  const set = new Set(ids.map((id) => strip(srv.entries[id]?.config)));
  return set.size > 1;
}
function sortKeys(o) {
  if (Array.isArray(o)) return o.map(sortKeys);
  if (o && typeof o === "object") return Object.fromEntries(Object.keys(o).sort().map((k) => [k, sortKeys(o[k])]));
  return o;
}
function varyingOptionKeys(srv, ids) {
  const out = new Set();
  for (const key of OPTION_KEYS) {
    const vals = new Set(ids.map((id) => {
      const v = srv.entries[id]?.config?.[key];
      return JSON.stringify(Array.isArray(v) ? [...v].sort() : v ?? null);
    }));
    if (vals.size > 1) out.add(key);
  }
  return out;
}

function renderDrawer(force = false) {
  const d = S.drawer;
  const dr = $("#drawer");
  if (!d) return;
  if (!force && focusIn(dr)) { d.needsRender = true; return; }
  d.needsRender = false;
  const body = dr.querySelector(".drawer-body");
  const scroll = body ? body.scrollTop : 0;
  const srv = serverByName(d.name);
  if (!srv) {
    dr.replaceChildren(
      h("div", { class: "drawer-head" }, h("div", { class: "drawer-title-row" }, h("h2", { class: "drawer-title", text: d.name }), h("div", { class: "grow" }),
        btn(t("drawer.close"), { iconOnly: true, variant: "ghost", onClick: () => closeDrawer(true) }, "x"))),
      h("div", { class: "drawer-body" }, callout("info", "info", t("drawer.gone"))));
    return;
  }
  // Polling must not replace a dirty form, change its scope, or advance its revision.
  const editing = d.form?.dirty() ? d.formSource : srv;
  const editable = d.form?.dirty() ? d.formClients : editableClients(srv);
  const managed = managedClients(srv);
  if (d.scope && d.scope !== "common" && !editable.includes(d.scope)) d.scope = null;
  if (!d.scope) d.scope = editable.length > 1 ? "common" : editable[0] || null;

  // Header ---------------------------------------------------------------
  const type = srv.commonType || (srv.hasDiffs ? t("chip.mixed") : "");
  const allOff = managed.length > 0 && managed.every((id) => srv.entries[id]?.off);
  const someOff = managed.some((id) => srv.entries[id].off) && !allOff;
  const refreshBtn = btn(d.refreshing ? t("drawer.refreshing") : t("drawer.refreshAll"), {
    variant: "primary", size: "sm", disabled: !managed.length || allOff,
    onClick: (e) => refreshServer(srv.name, undefined, e.currentTarget),
  }, "refresh");
  if (d.refreshing) setBusy(refreshBtn, true);
  const toggle = switchCtl(!allOff, allOff ? t("drawer.offState") : someOff ? t("drawer.partlyOff") : t("drawer.on"),
    (on, inp) => { inp.disabled = true; toggleServer(srv, on); }, { disabled: !managed.length || d.form?.dirty() || d.saving, indeterminate: someOff });
  const moreBtn = btn(t("common.more"), { iconOnly: true, variant: "ghost", size: "sm" }, "more");
  moreBtn.addEventListener("click", () => openMenu(moreBtn, [
    { label: t("drawer.deleteServer"), icon: "trash", danger: true, action: () => deleteServer(srv) },
  ]));
  const head = h("div", { class: "drawer-head" },
    h("div", { class: "drawer-title-row" },
      h("h2", { class: "drawer-title", text: srv.name, title: srv.name }),
      type ? chip(type, typeClass(type)) : null,
      isOauthServer(srv) ? chip(t("chip.oauth"), "oauth") : null,
      h("div", { class: "grow" }),
      btn(t("drawer.close"), { iconOnly: true, variant: "ghost", onClick: () => closeDrawer() }, "x")),
    srv.commonDest ? h("div", { class: "drawer-sub mono", text: srv.commonDest }) : null,
    h("div", { class: "drawer-actions" }, refreshBtn, toggle, h("div", { class: "grow" }), moreBtn));

  // Body -----------------------------------------------------------------
  const sections = [];
  if (d.results) sections.push(resultsSection(d.results));
  if (isOauthServer(srv)) sections.push(oauthSection(srv));
  sections.push(assignSection(srv));
  if (managed.length > 1 || srv.hasDiffs) sections.push(comparisonSection(srv));
  sections.push(toolsSection(srv));
  sections.push(editorSection(editing, editable));
  sections.push(historySection(srv, managed));

  const newBody = h("div", { class: "drawer-body" }, sections);
  newBody.inert = !!d.saving;
  S.el.drawerFoot = h("div", { class: "drawer-foot" });
  dr.replaceChildren(head, newBody, S.el.drawerFoot);
  renderDrawerFoot();
  newBody.scrollTop = scroll;
}

function comparisonSection(srv) {
  const d = S.drawer;
  const rows = entriesOf(srv).filter(([, e]) => e).map(([id, entry]) => {
    const label = clientLabel(id);
    const settings = entry.managed
      ? switchCtl(!entry.off, entry.off ? t("drawer.offState") : t("drawer.on"),
        (on, input) => { input.disabled = true; toggleServer(srv, on, null, id); },
        { title: label, disabled: d.form?.dirty() || d.saving })
      : chip(t("chip.direct"), "outline");
    const notes = entry.notes || [];
    return h("div", { class: "comparison-row" },
      h("span", { class: "row-flex" }, h("i", { class: "dot", style: { background: clientColor(id) } }), label),
      chip(entry.variant, "outline", t("servers.pill.variant", { v: entry.variant })),
      h("span", { class: "comparison-notes", text: notes.length ? notes.join(" · ") : entry.dest }),
      settings);
  });
  return h("div", { class: "dsection" },
    h("div", { class: "dsection-head" }, h("h4", { text: t("drawer.compare") })),
    h("div", { class: "comparison" }, rows));
}

function resultsSection(results) {
  return h("div", { class: "dsection" },
    h("div", { class: "dsection-head" }, h("h4", { text: t("drawer.refreshResult") }),
      h("button", { type: "button", class: "link-btn muted", text: t("common.close"), onClick: () => { S.drawer.results = null; renderDrawer(true); } })),
    h("div", { class: "refresh-summary" }, Object.entries(results).map(([id, r]) => r?.ok
      ? chip(t("drawer.resultOk", { agent: clientLabel(id), n: r.toolCount ?? (r.tools?.length || 0) }), "ok")
      : chip(t("drawer.resultErr", { agent: clientLabel(id) }), "err", r?.error || ""))),
    Object.entries(results).filter(([, r]) => !r?.ok && r?.error).map(([id, r]) =>
      callout("danger", "warn", h("b", { text: `${clientLabel(id)}: ` }), r.error)));
}

function oauthSection(srv) {
  const d = S.drawer;
  const info = d.history?.oauth;
  const target = d.historyClient || managedClients(srv)[0];
  const reconnect = btn(t("oauth.reconnect"), { size: "sm", variant: "primary" }, "key");
  reconnect.addEventListener("click", async () => {
    setBusy(reconnect, true);
    try { await api("POST", srvPath(srv.name, "/oauth"), { client: target, action: "reconnect" }); toast(t("oauth.reconnected")); await loadState({ quiet: true }); if (S.drawer === d) loadHistory(); }
    catch (e) { toastError(e); } finally { setBusy(reconnect, false); }
  });
  const off = btn(t("oauth.disableAll"), { size: "sm", variant: "danger" }, "power");
  off.addEventListener("click", async () => {
    if (!await confirmModal({ title: t("oauth.disableAll"), body: t("oauth.disableConfirm", { name: srv.name }), confirmLabel: t("oauth.disableAll"), danger: true })) return;
    try { await api("POST", srvPath(srv.name, "/oauth"), { client: target, action: "disable_all" }); toast(t("oauth.disabled")); await loadState({ quiet: true }); }
    catch (e) { toastError(e); }
  });
  return h("div", { class: "dsection card card-pad", style: { padding: "14px 16px" } },
    h("div", { class: "dsection-head" }, h("h4", null, t("oauth.title"))),
    info ? h("div", { class: "small", style: { color: "var(--text-2)" } },
      info.sharedClients?.length ? h("div", { text: t("oauth.shared", { agents: listJoin(info.sharedClients.map(clientLabel)) }) }) : null,
      h("div", { text: info.loginSaved ? t("oauth.saved") : t("oauth.notSaved"), style: { color: info.loginSaved ? "var(--ok)" : "var(--amber)", fontWeight: 600 } }))
      : h("div", { class: "small muted" }, d.historyLoading ? h("span", { class: "spin" }) : null, " "),
    h("div", { class: "row-flex" }, reconnect, off));
}

function assignSection(srv) {
  const d = S.drawer;
  const current = new Set(managedClients(srv).filter((id) => clientById(id)?.connected));
  const draft = d.assign?.selected || current;
  const directOnly = entriesOf(srv).filter(([id, e]) => e && (e.managed === false || !clientById(id)?.connected)).map(([id]) => id);
  const chips = h("div", { class: "agent-chips" }, clients().map((c) => {
    const entry = srv.entries?.[c.id];
    const on = draft.has(c.id);
    const disabled = !c.connected || entry?.managed === false;
    const changedChip = on !== current.has(c.id);
    const sub = disabled ? (entry ? t("drawer.directOnly") : t("drawer.notConnected")) : null;
    return h("button", {
      type: "button", class: ["agent-chip", on && "on", changedChip && "changed"], disabled, "aria-pressed": on ? "true" : "false",
      title: disabled ? sub : null,
      onClick: () => {
        if (!d.assign) d.assign = { initial: current, selected: new Set(current), revisions: revisionsFor(srv, current) };
        if (on) d.assign.selected.delete(c.id); else d.assign.selected.add(c.id);
        if (!assignmentDiff(srv, d.assign).changed) d.assign = null;
        renderDrawer(true);
      },
    }, h("span", { class: "box" }, icon("check")), h("i", { class: "dot", style: { background: clientColor(c.id) } }), c.label,
      sub ? h("span", { class: "sub", text: sub }) : null);
  }));
  const diff = assignmentDiff(srv, d.assign);
  let bar = null;
  if (diff.changed) {
    const apply = btn(t("drawer.assignApply"), { size: "sm", variant: "primary" }, "check");
    apply.addEventListener("click", () => applyAssignment(srv, apply));
    bar = callout("amber", "info",
      h("div", { class: "row-flex", style: { justifyContent: "space-between" } },
        h("span", { text: t("drawer.assignBar", { add: diff.added.length ? listJoin(diff.added.map(clientLabel)) : "—", remove: diff.removed.length ? listJoin(diff.removed.map(clientLabel)) : "—" }) }),
        h("div", { class: "row-flex" }, btn(t("common.cancel"), { size: "sm", variant: "ghost", onClick: () => { d.assign = null; renderDrawer(true); } }), apply)));
  }
  return h("div", { class: "dsection" },
    h("div", { class: "dsection-head" }, h("h4", { text: t("drawer.agents") }), h("span", { class: "hint", text: t("drawer.agentsHint") })),
    chips, bar,
    directOnly.length ? h("div", { class: "hint small muted", text: t("drawer.directNote", { agents: listJoin(directOnly.map(clientLabel)) }) }) : null);
}

async function applyAssignment(srv, button) {
  const drawer = S.drawer;
  if (drawer.form?.dirty() || drawer.saving) { toast(t("editor.saveFirst"), "warn"); return; }
  const { initial, selected, revisions } = drawer.assign;
  const editable = editableClients(srv);
  const source = (S.drawer.scope && S.drawer.scope !== "common" && editable.includes(S.drawer.scope)) ? S.drawer.scope : editable[0];
  if (!source) { toast(t("drawer.assignNoSource"), "err"); return; }
  setBusy(button, true);
  try {
    // Assignment replaces the entire managed membership in one transaction.
    await api("POST", srvPath(srv.name, "/assign"), { clients: [...selected], expected: [...initial], revisions, source });
    toast(t("drawer.assignDone"));
    drawer.assign = null;
    drawer.form = null;
    drawer.applyTo = null;
    await loadState({ quiet: true });
    renderDrawer(true);
  } catch (e) { toastError(e); setBusy(button, false); }
}

function toolsSection(srv) {
  const d = S.drawer;
  const withTools = entriesOf(srv).filter(([, e]) => e && Array.isArray(e.tools) && e.tools.length);
  if (!d.toolClient || !withTools.some(([id]) => id === d.toolClient)) {
    const best = [...withTools].sort((a, b) => (b[1].tools.length - a[1].tools.length))[0];
    d.toolClient = best ? best[0] : null;
  }
  const entry = d.toolClient ? srv.entries[d.toolClient] : null;
  const head = h("div", { class: "dsection-head" }, h("h4", null, t("drawer.tools"), entry ? ` · ${formatNumber(entry.tools.length)}` : ""));
  if (!entry) {
    return h("div", { class: "dsection" }, head, h("div", { class: "tools-empty", text: t("drawer.toolsNone") }));
  }
  const picker = withTools.length > 1 ? seg(withTools.map(([id, e]) => ({ value: id, label: `${clientLabel(id)} · ${e.tools.length}`, dot: clientColor(id) })), d.toolClient,
    (v) => { d.toolClient = v; renderDrawer(true); }) : null;
  const cfg = entry.config || {};
  const ro = new Set(cfg.read_tools || []); const pin = new Set(cfg.pinned_tools || []);
  const blocked = new Set(cfg.disabled_tools || []); const ask = new Set(cfg.confirm_tools || []);
  const allowed = Array.isArray(cfg.enabled_tools) ? new Set(cfg.enabled_tools) : null;
  const list = h("div", { class: "tools" });
  const renderList = () => {
    const q = d.toolQuery.trim().toLowerCase();
    const items = entry.tools.filter((n) => !q || n.toLowerCase().includes(q));
    list.replaceChildren(...(items.length ? items.map((n) => {
      const isBlocked = blocked.has(n) || (allowed && !allowed.has(n));
      return h("span", { class: ["tool", isBlocked && "blocked"], title: n }, n,
        pin.has(n) ? h("span", { class: "tag pin", text: t("chip.pinned") }) : null,
        ro.has(n) ? h("span", { class: "tag ro", text: t("chip.readOnly") }) : null,
        ask.has("*") || ask.has(n) ? h("span", { class: "tag ask", text: t("chip.ask") }) : null,
        isBlocked ? h("span", { class: "tag block", text: t("chip.blocked") }) : null);
    }) : [h("div", { class: "tools-empty", text: t("drawer.toolsNoMatch") })]));
  };
  renderList();
  const search = entry.tools.length > 10 ? h("label", { class: "search", style: { maxWidth: "none" } }, icon("search"),
    h("input", { type: "search", value: d.toolQuery, placeholder: t("drawer.toolsSearch"), onInput: (e) => { d.toolQuery = e.target.value; renderList(); } })) : null;
  const meta = h("div", { class: "hint small muted" },
    t("drawer.toolsFrom", { agent: clientLabel(d.toolClient), time: entry.refreshedAt ? relativeTime(entry.refreshedAt) : "—" }),
    entry.stale ? h("span", { style: { color: "var(--amber)", marginLeft: "6px" }, text: t("drawer.toolsStale") }) : null);
  return h("div", { class: "dsection" }, head, picker, search, list, meta);
}

function editorSection(srv, editable) {
  const d = S.drawer;
  const wrap = h("div", { class: "dsection" }, h("div", { class: "dsection-head" }, h("h4", { text: t("editor.title") })));
  if (!editable.length) { d.form = null; wrap.append(callout("info", "info", t("editor.noManaged"))); return wrap; }
  const oauth = isOauthServer(srv);

  // Scope selector
  const scopeOpts = [];
  if (editable.length > 1) scopeOpts.push({ value: "common", label: t("editor.scopeCommon") });
  for (const id of editable) scopeOpts.push({ value: id, label: editable.length > 1 ? t("editor.scopeOnly", { agent: clientLabel(id) }) : clientLabel(id), dot: clientColor(id) });
  const guarded = (action) => {
    guardDirty(action);
    if (S.drawer?.pending) { renderDrawer(true); S.el.drawerFoot?.querySelector(".btn.danger")?.focus(); }
  };
  wrap.append(seg(scopeOpts, d.scope, (v) => guarded(() => { d.scope = v; d.form = null; renderDrawer(true); })));

  let optionsOnly = oauth;
  let baseCfg;
  let varies = new Set();
  const preserve = null;
  if (d.scope === "common") {
    if (!d.applyTo) d.applyTo = new Set(editable);
    const differ = configsDiffer(srv, editable);
    if (differ) {
      const secs = (srv.diffSections || []).map((s) => t(`diff.${s}`));
      wrap.append(callout("amber", "warn",
        h("b", { text: t("editor.diffTitle") }),
        secs.length ? h("div", { class: "row-flex mt-8" }, secs.map((s) => chip(s, "diff"))) : null,
        srv.explanation ? h("div", { class: "mt-8", text: srv.explanation }) : null));
      if (!oauth) {
        const opt = (value, title, hint) => h("label", { class: ["exposure-opt", d.mode === value && "on"] },
          h("input", { type: "radio", name: "edit-mode", checked: d.mode === value, onChange: () => guarded(() => { d.mode = value; d.form = null; renderDrawer(true); }) }),
          h("div", null, h("b", { text: title }), h("span", { text: hint })));
        wrap.append(h("div", { class: "exposure" },
          opt("patch", t("editor.modePatch"), t("editor.modePatchHint")),
          opt("replace", t("editor.modeReplace"), t("editor.modeReplaceHint"))));
        if (d.mode === "replace") {
          if (!d.base || !editable.includes(d.base)) d.base = editable[0];
          wrap.append(field(t("editor.baseAgent"), seg(editable.map((id) => ({ value: id, label: clientLabel(id), dot: clientColor(id) })), d.base,
            (v) => guarded(() => { d.base = v; d.form = null; renderDrawer(true); }))));
        }
      }
      optionsOnly = oauth || d.mode === "patch";
      if (optionsOnly) varies = varyingOptionKeys(srv, editable);
      baseCfg = srv.entries[d.mode === "replace" && !oauth ? d.base : editable[0]].config;
    } else {
      baseCfg = srv.entries[editable[0]].config;
    }
    wrap.append(field(t("editor.applyTo"), agentPicker(d.applyTo, { ids: editable, showAll: false, onChange: () => renderDrawerFoot() }), { key: "agents" }));
  } else {
    baseCfg = srv.entries[d.scope].config;
  }
  if (oauth) wrap.append(callout("info", "info", t("oauth.optionsOnly")));

  const key = `${d.scope}|${optionsOnly ? "opt" : "full"}|${d.mode}|${d.base}`;
  const sig = JSON.stringify(revisionsFor(srv, editable));
  if (!d.form || d.formKey !== key || (!d.form.dirty() && d.formSig !== sig)) {
    d.form = ConfigForm({ kind: kindOf(baseCfg), config: baseCfg, optionsOnly, varies, preserve, onChange: () => renderDrawerFoot() });
    d.formKey = key;
    d.formSig = sig;
    d.formSource = srv;
    d.formClients = editable;
  }
  const form = d.form;
  const body = h("div", { class: "form", style: { gap: "14px" } }, form.main);
  for (const s of form.sections) {
    if (s.plain) { body.append(s.el); continue; }
    if (form.optionsOnly) { body.append(sectionTitleEl(s), s.el); continue; }
    const det = h("details", { class: "fold", open: s.open },
      h("summary", null, icon("chevron", "chev"), s.title, s.count ? h("span", { class: "badge-count", text: String(s.count) }) : null),
      h("div", { class: "fold-body" }, s.el));
    body.append(det);
  }
  body.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && (e.key === "Enter" || e.key.toLowerCase() === "s")) { e.preventDefault(); saveEditor(false); }
  });
  wrap.append(body);
  return wrap;
}

function historySection(srv, managed) {
  const d = S.drawer;
  if (!managed.length) return h("div");
  if (!d.historyClient || !managed.includes(d.historyClient)) d.historyClient = managed[0];
  const det = h("details", { class: "fold", open: d.historyOpen },
    h("summary", null, icon("chevron", "chev"), t("drawer.history")));
  det.addEventListener("toggle", () => {
    d.historyOpen = det.open;
    if (det.open && !d.history && !d.historyLoading) loadHistory();
  });
  const bodyEl = h("div", { class: "fold-body" });
  if (managed.length > 1) bodyEl.append(seg(managed.map((id) => ({ value: id, label: clientLabel(id), dot: clientColor(id) })), d.historyClient,
    (v) => { d.historyClient = v; d.history = null; loadHistory(); }));
  if (d.historyLoading) bodyEl.append(h("div", { class: "small muted" }, h("span", { class: "spin" }), " ", t("drawer.historyLoading")));
  else if (d.history) {
    const ev = d.history.events || [];
    bodyEl.append(ev.length ? h("div", { class: "history" }, ev.map((x) => h("div", { class: "history-row" },
      h("time", { text: x.timeLabel || (x.timestamp ? new Date(x.timestamp * 1000).toLocaleString() : "") }),
      h("span", { class: `k-${x.kind}`, text: x.label || x.kind }))))
      : h("div", { class: "small muted", text: t("drawer.historyEmpty") }));
  }
  det.append(bodyEl);
  return det;
}

async function loadHistory() {
  const d = S.drawer;
  if (!d) return;
  const srv = serverByName(d.name);
  if (!srv) return;
  const managed = managedClients(srv);
  if (!d.historyClient || !managed.includes(d.historyClient)) d.historyClient = managed[0];
  if (!d.historyClient) return;
  const name = d.name;
  d.historyLoading = true;
  renderDrawer();
  try {
    const res = await api("GET", `${srvPath(name, "/history")}?client=${enc(d.historyClient)}`);
    if (S.drawer?.name === name) S.drawer.history = res;
  } catch (e) {
    if (S.drawer?.name === name) S.drawer.history = { events: [] };
    toastError(e);
  } finally {
    if (S.drawer?.name === name) { S.drawer.historyLoading = false; renderDrawer(); }
  }
}

function renderDrawerFoot() {
  const d = S.drawer;
  const foot = S.el.drawerFoot;
  if (!d || !foot) return;
  $("#drawer").querySelectorAll(".drawer-actions .switch input, .comparison .switch input").forEach((input) => {
    input.disabled = !!d.saving || !!d.form?.dirty() || !d.form;
  });
  if (d.pending) {
    const discard = btn(t("common.discard"), { variant: "danger", size: "sm" });
    discard.addEventListener("click", () => {
      const action = d.pending;
      d.pending = null; d.form = null; d.assign = null;
      action();
      if (S.drawer === d) renderDrawer(true);
    });
    foot.replaceChildren(h("span", { class: "dirty-note", text: t("common.confirmDiscard") }), h("div", { class: "grow" }),
      btn(t("common.keepEditing"), { size: "sm", onClick: () => { d.pending = null; renderDrawerFoot(); } }), discard);
    return;
  }
  if (!d.form) { foot.replaceChildren(); foot.hidden = true; return; }
  foot.hidden = false;
  const dirty = d.form.dirty();
  const save = btn(t("editor.save"), { size: "sm", disabled: !dirty, onClick: (e) => saveEditor(false, e.currentTarget) });
  const saveRefresh = btn(t("editor.saveRefresh"), { size: "sm", variant: "primary", disabled: !dirty, onClick: (e) => saveEditor(true, e.currentTarget) }, "refresh");
  setChildren(foot,
    dirty ? h("span", { class: "dirty-note", text: t("common.unsaved") }) : h("span", { class: "small muted", text: "Ctrl+S" }),
    h("div", { class: "grow" }),
    dirty ? btn(t("common.discard"), { size: "sm", variant: "ghost", onClick: () => { d.form = null; renderDrawer(true); } }) : null,
    save, saveRefresh);
}

async function saveEditor(refresh, button) {
  const d = S.drawer;
  if (!d?.form || !d.form.dirty() || d.saving) return;
  const srv = d.formSource;
  const form = d.form;
  const editable = d.formClients;
  const targets = d.scope === "common" ? [...(d.applyTo || [])].filter((id) => editable.includes(id)) : [d.scope];
  if (!targets.length) { toast(t("editor.needAgent"), "err"); return; }
  let cfg; let mode;
  try {
    if (form.optionsOnly) {
      cfg = form.readPatch();
      mode = "patch_options";
      if (!Object.keys(cfg).length) { toast(t("editor.patchNothing"), "warn"); return; }
    } else {
      cfg = form.read();
      mode = "replace";
    }
  } catch (e) {
    if (e instanceof FormError) { form.showError(e.field, e.message); toast(e.message, "err"); return; }
    throw e;
  }
  const buttons = S.el.drawerFoot?.querySelectorAll(".btn") || [];
  buttons.forEach((b) => { b.disabled = true; });
  d.saving = true;
  $("#drawer .drawer-body").inert = true;
  setBusy(button, true);
  try {
    // The backend checks every target and commits the full selection together.
    const res = await api("PUT", srvPath(srv.name), {
      clients: targets, kind: form.kind, config: cfg, mode, refresh,
      preserveEnabled: true, revisions: revisionsFor(srv, targets),
    });
    const updated = res.updated.length;
    const results = res.refreshResults;
    toast(updated > 1 ? t("editor.savedN", { name: srv.name, n: updated }) : t("editor.saved", { name: srv.name }));
    if (results && Object.keys(results).length) {
      d.results = results;
      const sum = summarizeResults(results);
      if (!sum.ok) toast(t("toast.refreshPartial", { summary: sum.text }), "warn", 8000);
    }
    d.form = null;
    await loadState({ quiet: true });
  } catch (e) {
    if (e.field) form.showError(e.field, e.message);
    toastError(e);
    await loadState({ quiet: true });
  } finally {
    d.saving = false;
    if (S.drawer === d) renderDrawer(true);
  }
}

async function deleteServer(srv) {
  const managed = managedClients(srv).filter((id) => clientById(id)?.connected);
  const selected = new Set(managed);
  const pickerEl = managed.length > 1 ? field(t("del.removeFrom"), agentPicker(selected, { ids: managed, showAll: false })) : null;
  const ok = await confirmModal({
    title: t("del.title", { name: srv.name }), body: t("del.body"), confirmLabel: t("del.confirm"), danger: true,
    extra: { el: pickerEl, value: () => (selected.size ? [...selected] : null) },
  });
  if (!ok) return;
  try {
    const clientsToRemove = Array.isArray(ok) ? ok : managed;
    await api("DELETE", srvPath(srv.name), { clients: clientsToRemove, revisions: revisionsFor(srv, clientsToRemove) });
    toast(t("del.done", { name: srv.name }));
    if (clientsToRemove.length >= managed.length) closeDrawer(true);
    else if (S.drawer) { S.drawer.form = null; S.drawer.assign = null; }
    await loadState({ quiet: true });
  } catch (e) { toastError(e); }
}

/* ==========================================================================
   Add server modal
   ========================================================================== */
function openAddModal(initialTab = "stdio", prefill = null) {
  if (S.modal) return;
  const st = {
    tab: initialTab,
    name: { value: prefill?.name || "" },
    agents: new Set(connectedIds()),
    forms: {},
    oauth: { url: "", transport: "http-only" },
    paste: { text: prefill?.text || "", format: "auto", candidates: null, skipped: 0, selected: new Set(), names: {}, enable: false, filePath: null, loading: false, sequence: 0 },
    quick: { text: "" },
    busy: false,
    confirmClose: false,
  };
  const reg = {};
  let ctl;
  const bodyEl = h("div", { class: "modal-body" });
  const footEl = h("div", { class: "modal-foot" });
  const tabsEl = h("div", { class: "modal-tabs", role: "tablist" });

  const TABS = [
    ["stdio", "terminal", t("add.tab.stdio")],
    ["http", "globe", t("add.tab.http")],
    ["oauth", "key", t("add.tab.oauth")],
    ["paste", "braces", t("add.tab.paste")],
    ["json", "fileJson", t("add.tab.json")],
  ];

  const formFor = (kind) => {
    if (!st.forms[kind]) st.forms[kind] = ConfigForm({ kind, config: null });
    return st.forms[kind];
  };
  const isDirty = () => !!(st.name.value || st.quick.text || st.paste.text || st.oauth.url || Object.values(st.forms).some((f) => f.dirty()));

  function renderTabs() {
    tabsEl.replaceChildren(...TABS.map(([id, ic, label]) => h("button", {
      type: "button", class: ["modal-tab", st.tab === id && "on"], role: "tab", "aria-selected": st.tab === id ? "true" : "false",
      onClick: () => { if (st.tab !== id && !st.busy) { st.tab = id; st.confirmClose = false; render(); } },
    }, icon(ic), label)));
  }

  function nameField() {
    const inp = bindInput(st.name, "value", { placeholder: t("f.namePh"), "aria-label": t("f.name"), maxLength: 100 });
    inp.addEventListener("blur", () => {
      const err = st.name.value.trim() ? validateName(st.name.value, { oauth: st.tab === "oauth" }) : null;
      if (err) showFieldError(reg, "name", err);
    });
    return field(t("f.name"), inp, { key: "name", reg, hint: t("f.nameHint") });
  }

  function agentsField() {
    if (!connectedIds().length) {
      return field(t("f.agents"), callout("amber", "warn", h("div", { text: t("add.noAgents") }),
        h("div", { class: "mt-8" }, btn(t("add.goAgents"), { size: "sm", onClick: () => { ctl.close(true); setView("agents"); } }, "plug"))), { key: "agents", reg });
    }
    return field(t("f.agents"), agentPicker(st.agents), { key: "agents", reg });
  }

  function advancedBlock(form) {
    if (!form.sections.length) return null;
    const inner = h("div", { class: "fold-body" });
    for (const s of form.sections) {
      if (s.plain) inner.append(s.el);
      else inner.append(sectionTitleEl(s), s.el);
    }
    return h("details", { class: "fold" },
      h("summary", null, icon("chevron", "chev"), t("f.advanced"), h("span", { class: "hint", text: t("f.advancedHint") })),
      inner);
  }

  function quickFill(form) {
    const result = h("div", { class: "result", hidden: true });
    const ta = h("textarea", { class: "input mono", rows: 1, placeholder: t("quick.placeholder"), spellcheck: false, value: st.quick.text, "aria-label": t("quick.title") });
    const run = () => {
      const r = smartParse(ta.value);
      result.hidden = false;
      result.classList.remove("bad");
      if (r.error) { result.textContent = r.error; result.classList.add("bad"); return; }
      if (r.multi) { st.paste.text = r.text; st.paste.candidates = null; st.tab = "paste"; render(); toast(t("quick.multi"), "info"); requestAnimationFrame(() => runPreview()); return; }
      if (r.url) {
        st.tab = "http";
        const hf = formFor("http");
        hf.model.url = r.url;
        if (r.name && !st.name.value) st.name.value = r.name;
        render();
        hf.refreshMain();
        toast(t("quick.urlDetected"), "info");
        return;
      }
      form.model.command = r.command;
      form.model.args = r.args || [];
      if (r.cwd) form.model.cwd = r.cwd;
      if (r.env?.length) {
        const existing = new Set(form.model.env.map((e) => e.name.toLowerCase()));
        for (const e of r.env) if (!existing.has(e.name.toLowerCase())) form.model.env.push({ id: ++rowSeq, ...e, revealed: e.mode !== "direct" });
      }
      let filledName = false;
      if (r.name && !st.name.value.trim()) { st.name.value = r.name; filledName = true; }
      if (!st.name.value.trim()) {
        const guess = guessName(r.command, r.args || []);
        if (guess) { st.name.value = guess; filledName = true; }
      }
      const nameInput = reg.name?.querySelector("input");
      if (nameInput) { nameInput.value = st.name.value; clearFieldError(nameInput); }
      form.refreshMain();
      clearFieldError(form.reg.command?.querySelector("input"));
      let msg;
      if (r.json) {
        const extra = (r.env?.length ? t("quick.filledEnv", { n: r.env.length }) : "") + (filledName && r.name ? t("quick.filledName") : "");
        msg = t("quick.filledJson", { n: (r.args || []).length, extra });
      } else msg = t("quick.filledCmd", { n: (r.args || []).length });
      if (r.fixed) msg += t("quick.fixedSlashes");
      result.textContent = `✓ ${msg}`;
      if (r.env?.length) { const det = bodyEl.querySelector("details.fold"); if (det) det.open = true; }
    };
    ta.addEventListener("input", () => { st.quick.text = ta.value; ta.style.height = "auto"; ta.style.height = `${Math.min(ta.scrollHeight, 140)}px`; });
    ta.addEventListener("paste", () => setTimeout(() => { st.quick.text = ta.value; if (ta.value.trim()) run(); }, 0));
    ta.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.ctrlKey) { e.preventDefault(); run(); } });
    return h("div", { class: "quickfill" },
      h("div", { class: "quickfill-head" }, icon("wand"), t("quick.title")),
      h("div", { class: "input-row" }, ta, btn(t("quick.fill"), { variant: "primary", onClick: run }, "wand")),
      result);
  }

  function bodyStdio() {
    const form = formFor("stdio");
    return h("div", { class: "form" }, quickFill(form), nameField(), form.main, agentsField(), advancedBlock(form));
  }
  function bodyHttp() {
    const form = formFor("http");
    return h("div", { class: "form" }, nameField(), form.main, agentsField(), advancedBlock(form));
  }
  function bodyJson() {
    const form = formFor("json");
    return h("div", { class: "form" }, nameField(), form.main, agentsField(), advancedBlock(form));
  }
  function bodyOauth() {
    const url = bindInput(st.oauth, "url", { mono: true, placeholder: "https://mcp.example.com/mcp" });
    return h("div", { class: "form" },
      callout("info", "key", t("f.oauthNote")),
      nameField(),
      field(t("f.oauthUrl"), url, { key: "url", reg }),
      field(t("f.transport"), seg([{ value: "http-only", label: t("f.transportHttp") }, { value: "sse-only", label: t("f.transportSse") }], st.oauth.transport, (v) => { st.oauth.transport = v; })),
      agentsField());
  }

  function invalidatePreview() {
    const p = st.paste;
    p.sequence++;
    p.loading = false;
    p.candidates = null;
    p.enable = false;
    p.filePath = null;
  }

  async function runPreview(filePath = st.paste.filePath) {
    const p = st.paste;
    if (S.modal !== ctl || st.tab !== "paste" || st.busy) return;
    if (!filePath && !p.text.trim()) { showFieldError(reg, "paste", t("imp.needText")); return; }
    invalidatePreview();
    const current = p.sequence;
    p.filePath = filePath;
    if (filePath) p.text = "";
    p.loading = true; render();
    try {
      const res = await api("POST", "/api/import/parse", filePath ? { filePath } : { text: p.text, format: p.format });
      if (p.sequence !== current || S.modal !== ctl) return;
      p.candidates = res.candidates || [];
      p.skipped = Array.isArray(res.skipped) ? res.skipped.length : (res.skipped || 0);
      p.selected = new Set(p.candidates.map((c, i) => i));
      p.names = Object.fromEntries(p.candidates.map((c, i) => [i, c.name]));
    } catch (e) {
      if (p.sequence !== current || S.modal !== ctl) return;
      toastError(e);
      setTimeout(() => { if (p.sequence === current && S.modal === ctl && st.tab === "paste") showFieldError(reg, "paste", e.message); }, 0);
    } finally {
      if (p.sequence === current && S.modal === ctl) {
        p.loading = false;
        if (st.tab === "paste") render();
      }
    }
  }

  function bodyPaste() {
    const p = st.paste;
    const ta = h("textarea", { class: "input mono", rows: 8, placeholder: t("imp.pastePh"), spellcheck: false, value: p.text, style: { minHeight: "150px" } });
    const reset = () => {
      invalidatePreview();
      setBusy(previewBtn, false);
      clearFieldError(ta);
      renderList();
      renderFoot();
    };
    ta.addEventListener("input", (event) => {
      p.text = ta.value;
      reset();
      if (event.inputType === "insertFromPaste" && p.text.trim()) runPreview();
    });
    const fmt = h("select", { class: "input", style: { width: "auto" }, "aria-label": t("imp.format") },
      ["auto", "json", "toml"].map((v) => h("option", { value: v, text: v === "auto" ? t("imp.auto") : v.toUpperCase(), selected: p.format === v })));
    fmt.addEventListener("change", () => { p.format = fmt.value; reset(); });
    const openBtn = pickerButton(t("imp.openFile"), "file", () => pickFile("import"), (path) => runPreview(path));
    const previewBtn = btn(t("imp.preview"), { onClick: () => runPreview() }, "search");
    if (p.loading) setBusy(previewBtn, true);
    const listEl = h("div", { class: "stack" });
    function renderList() {
      listEl.replaceChildren();
      if (p.filePath) listEl.append(h("div", { class: "hint mono", text: p.filePath }));
      if (!p.candidates) return;
      if (p.skipped) listEl.append(callout("amber", "warn", t("imp.skipped", { n: p.skipped })));
      if (!p.candidates.length) { listEl.append(callout("info", "info", t("imp.none"))); return; }
      listEl.append(h("div", { class: "section-title", style: { margin: 0 }, text: t("imp.found", { n: p.candidates.length }) }));
      listEl.append(h("div", { class: "import-list" }, p.candidates.map((c, i) => {
        const on = p.selected.has(i);
        const nameInp = h("input", { class: "input", value: p.names[i], style: { height: "30px", maxWidth: "240px" }, "aria-label": t("f.name") });
        const warn = h("span", { class: "small", style: { color: "var(--danger)", fontWeight: 600 } });
        const checkName = () => { const err = validateName(p.names[i]); warn.textContent = err === t("f.nameTaken") ? t("imp.exists") : (err || ""); };
        nameInp.addEventListener("input", () => { p.names[i] = nameInp.value; checkName(); });
        checkName();
        const cb = h("input", { type: "checkbox", checked: on, "aria-label": c.name });
        cb.addEventListener("change", () => { if (cb.checked) p.selected.add(i); else p.selected.delete(i); item.classList.toggle("off", !cb.checked); renderFoot(); });
        const kindLabel = String(c.kind || kindOf(c.config)).toUpperCase();
        const item = h("label", { class: ["import-item", !on && "off"] }, cb,
          h("div", { class: "stack", style: { gap: "4px" } },
            h("div", { class: "row-flex" }, nameInp, warn),
            h("div", { class: "meta" }, chip(kindLabel, typeClass(kindLabel)), c.dest ? h("span", { class: "mono", text: c.dest }) : null),
            c.requiredEnvVars?.length ? h("div", { class: "small", style: { color: "var(--amber)" }, text: t("imp.requiredEnv", { vars: c.requiredEnvVars.join(", ") }) }) : null),
          h("span"));
        return item;
      })));
      const enable = h("label", { class: "check" }, h("input", { type: "checkbox", checked: p.enable, onChange: (e) => { p.enable = e.target.checked; } }), t("imp.enable"));
      listEl.append(agentsField(), enable);
    }
    renderList();
    return h("div", { class: "form" },
      field(t("imp.paste"), ta, { key: "paste", reg, hint: t("imp.pasteHint") }),
      h("div", { class: "row-flex" }, fmt, openBtn, h("div", { style: { flex: 1 } }), previewBtn),
      listEl);
  }

  function renderFoot() {
    footEl.replaceChildren();
    if (st.confirmClose) {
      footEl.append(h("span", { class: "dirty-note small", style: { color: "var(--amber)", fontWeight: 600 }, text: t("common.confirmDiscard") }), h("div", { class: "grow" }),
        btn(t("common.keepEditing"), { onClick: () => { st.confirmClose = false; renderFoot(); } }),
        btn(t("common.discard"), { variant: "danger", onClick: () => ctl.close(true) }));
      return;
    }
    footEl.append(h("span", { class: "foot-hint hide-sm", text: t("add.ctrlEnter") }), h("div", { class: "grow" }));
    const noAgents = !connectedIds().length;
    if (st.tab === "paste") {
      const n = st.paste.candidates ? st.paste.selected.size : 0;
      const commit = btn(n ? t("imp.commit", { n }) : t("imp.commitNone"), { variant: "primary", disabled: !st.paste.candidates || !n || noAgents, onClick: (e) => commitImport(e.currentTarget) }, "check");
      footEl.append(btn(t("common.cancel"), { onClick: () => requestClose() }), commit);
      ctl.primary = () => (st.paste.candidates ? commit.click() : runPreview());
    } else if (st.tab === "oauth") {
      const go = btn(t("f.oauthSubmit"), { variant: "primary", disabled: noAgents, onClick: (e) => submitOauth(e.currentTarget) }, "key");
      footEl.append(btn(t("common.cancel"), { onClick: () => requestClose() }), go);
      ctl.primary = () => go.click();
    } else {
      const saveOnly = btn(t("add.saveOnly"), { disabled: noAgents, onClick: (e) => submitServer(false, e.currentTarget) });
      const saveLoad = btn(t("add.saveRefresh"), { variant: "primary", disabled: noAgents, onClick: (e) => submitServer(true, e.currentTarget) }, "refresh");
      footEl.append(saveOnly, saveLoad);
      ctl.primary = () => saveLoad.click();
    }
  }

  function render() {
    renderTabs();
    const scroll = bodyEl.scrollTop;
    for (const k of Object.keys(reg)) delete reg[k];
    const builders = { stdio: bodyStdio, http: bodyHttp, oauth: bodyOauth, paste: bodyPaste, json: bodyJson };
    bodyEl.replaceChildren(builders[st.tab]());
    bodyEl.scrollTop = scroll;
    renderFoot();
  }

  function requestClose() {
    if (st.busy) return;
    if (isDirty() && !st.confirmClose) { st.confirmClose = true; renderFoot(); return; }
    ctl.close(true);
  }

  function lockFoot(lock, button, label) {
    st.busy = lock;
    bodyEl.inert = lock;
    footEl.querySelectorAll(".btn").forEach((b) => { b.disabled = lock; });
    setBusy(button, lock, label);
  }

  function checkCommon() {
    const err = validateName(st.name.value, { oauth: st.tab === "oauth" });
    if (err) { showFieldError(reg, "name", err); return false; }
    if (!st.agents.size) { showFieldError(reg, "agents", t("f.agentsRequired")); toast(t("f.agentsRequired"), "err"); return false; }
    return true;
  }

  async function submitServer(refresh, button) {
    if (st.busy) return;
    const form = formFor(st.tab);
    clearErrors(reg);
    if (!checkCommon()) return;
    let cfg;
    try { cfg = form.read(); } catch (e) {
      if (e instanceof FormError) { form.showError(e.field, e.message); return; }
      throw e;
    }
    const name = st.name.value.trim();
    lockFoot(true, button, refresh ? t("add.loadingTools") : t("add.saving"));
    try {
      const res = await api("POST", "/api/servers", { name, clients: [...st.agents], kind: st.tab, config: cfg, refresh });
      const finalName = res.name || name;
      const sum = summarizeResults(res.refreshResults);
      ctl.close(true);
      toast(res.refreshResults ? t("add.addedTools", { name: finalName, summary: sum.text }) : t("add.added", { name: finalName }), sum.ok ? "ok" : "warn", sum.ok ? 4500 : 8000);
      setView("servers");
      await loadState({ quiet: true });
      openDrawer(finalName, { results: res.refreshResults });
    } catch (e) {
      lockFoot(false, button);
      if (e.field === "name") showFieldError(reg, "name", e.message);
      else if (e.field === "clients") showFieldError(reg, "agents", e.message);
      else if (e.field) form.showError(e.field, e.message);
      toastError(e);
    }
  }

  async function submitOauth(button) {
    if (st.busy) return;
    clearErrors(reg);
    if (!checkCommon()) return;
    const url = st.oauth.url.trim();
    const err = checkUrl(url, { httpsOnly: true });
    if (err) { showFieldError(reg, "url", err); return; }
    const name = st.name.value.trim();
    lockFoot(true, button, t("add.saving"));
    try {
      const res = await api("POST", "/api/servers/oauth", { name, url, transport: st.oauth.transport, clients: [...st.agents] });
      ctl.close(true);
      toast(t("add.added", { name: res.name || name }));
      setView("servers");
      await loadState({ quiet: true });
      openDrawer(res.name || name);
    } catch (e) {
      lockFoot(false, button);
      if (e.field && reg[FIELD_ALIASES[e.field] || e.field]) showFieldError(reg, FIELD_ALIASES[e.field] || e.field, e.message);
      toastError(e);
    }
  }

  async function commitImport(button) {
    if (st.busy) return;
    const p = st.paste;
    if (!p.candidates) { toast(t("imp.needPreview"), "warn"); return; }
    const idx = [...p.selected];
    if (!idx.length) { toast(t("imp.needSelection"), "warn"); return; }
    if (!st.agents.size) { showFieldError(reg, "agents", t("f.agentsRequired")); return; }
    const seen = new Set();
    for (const i of idx) {
      const n = String(p.names[i] || "").trim();
      const err = validateName(n);
      if (err || seen.has(n.toLowerCase())) { toast(`${p.candidates[i].name}: ${err || t("f.nameTaken")}`, "err"); return; }
      seen.add(n.toLowerCase());
    }
    lockFoot(true, button, p.enable ? t("add.loadingTools") : t("add.saving"));
    try {
      const items = idx.map((i) => ({ name: String(p.names[i]).trim(), config: p.candidates[i].config }));
      const res = await api("POST", "/api/import/commit", { items, clients: [...st.agents], enable: p.enable, refresh: p.enable });
      const added = Array.isArray(res.added) ? res.added : items.map((x) => x.name);
      ctl.close(true);
      toast(t("imp.done", { n: added.length }));
      setView("servers");
      await loadState({ quiet: true });
      if (added.length === 1) {
        const first = typeof added[0] === "string" ? added[0] : added[0]?.name;
        const results = res.refreshResults && first && res.refreshResults[first] && typeof res.refreshResults[first] === "object" && !("ok" in res.refreshResults[first])
          ? res.refreshResults[first] : null;
        if (first) openDrawer(first, { results });
      }
    } catch (e) {
      lockFoot(false, button);
      toastError(e);
    }
  }

  ctl = openModal({
    build: (c) => {
      ctl = c;
      render();
      return [
        h("div", { class: "modal-head" },
          h("div", { class: "grow" }, h("h2", { text: t("add.title") }), h("p", { text: t("add.sub") })),
          btn(t("common.close"), { iconOnly: true, variant: "ghost", onClick: () => requestClose() }, "x")),
        tabsEl, bodyEl, footEl,
      ];
    },
    canClose: () => { requestClose(); return false; },
  });
  if (prefill?.text && initialTab === "paste") runPreview();
  requestAnimationFrame(() => bodyEl.querySelector(".quickfill textarea, input, textarea")?.focus());
}

function guessName(command, args) {
  const base = (p) => String(p || "").split(/[\\/]/).pop().replace(/\.(exe|cmd|bat|mjs|cjs|js|py|ps1)$/i, "");
  const generic = /^(node|npx|uvx|uv|python3?|py|pwsh|powershell|cmd|bun|bunx|deno|docker|java|dotnet|pipx|npm|pnpm|yarn)$/i;
  let candidate = base(command);
  if (generic.test(candidate)) {
    const arg = args.find((a) => a && !a.startsWith("-") && !/^(run|exec|x|mcp|serve|server|start|stdio)$/i.test(a));
    candidate = arg ? base(arg.replace(/^@[^/]+\//, "").replace(/@[\d.^~]+$/, "")) : "";
  }
  candidate = candidate.toLowerCase().replace(/[^a-z0-9._-]+/g, "-").replace(/^[^a-z0-9]+|[-_.]+$/g, "").replace(/-?mcp-?server$|^mcp-?server-?|-mcp$|^mcp-/g, "") || candidate;
  return candidate && NAME_RE.test(candidate) && !validateName(candidate) ? candidate : "";
}

/* ==========================================================================
   Agents view
   ========================================================================== */
function viewAgents() {
  const page = h("div", { class: "page" }, pageHead(t("agents.title"), t("agents.sub")));
  page.append(h("div", { class: "agent-grid" }, clients().map(agentCard)));
  page.append(callout("info", "info", t("agents.restartHint")));
  page.append(otherClientsCard());
  return page;
}

function pathLine(label, path, onOpen) {
  if (!path) return null;
  return h("div", { class: "stack", style: { gap: "4px" } },
    h("div", { class: "small muted", text: label }),
    h("div", { class: "path-line" }, h("code", { title: path }, h("bdi", { text: path })),
      btn(t("common.openFolder"), { size: "xs", variant: "ghost", onClick: onOpen }, "folder")));
}

async function reveal(body) {
  try { await api("POST", "/api/system/reveal", body); } catch (e) { toastError(e); }
}

function agentCard(c) {
  const state = c.error ? "err" : c.connected ? "on" : "";
  const stateText = c.error ? `${t("agents.error")} · ${c.error}` : c.connected ? `${t("agents.connected")} · ${c.supportsIndexed ? (c.indexed ? t("agents.indexed") : t("agents.shared")) : t("agents.shared")}` : t("agents.notConnected");
  const action = c.connected
    ? btn(t("agents.disconnect"), { size: "sm", variant: "ghost", onClick: () => disconnectAgent(c) }, "x")
    : btn(t("agents.connect"), { size: "sm", variant: "primary", onClick: () => openConnectModal(c) }, "plug");
  let exposure = null;
  if (c.connected && c.supportsIndexed) {
    const opt = (indexed, title, hint) => h("label", { class: ["exposure-opt", !!c.indexed === indexed && "on"] },
      h("input", { type: "radio", name: `exp-${c.id}`, checked: !!c.indexed === indexed, onChange: () => setExposure(c, indexed) }),
      h("div", null, h("b", { text: title }), h("span", { text: hint })));
    exposure = h("div", { class: "stack", style: { gap: "6px" } },
      h("div", { class: "small muted", text: t("agents.exposure") }),
      h("div", { class: "exposure" }, opt(false, t("agents.shared"), t("agents.sharedHint")), opt(true, t("agents.indexed"), t("agents.indexedHint"))));
  }
  return h("div", { class: "card agent-card", style: { "--agent-color": clientColor(c.id) } },
    h("div", { class: "agent-card-head" },
      h("div", { class: "agent-avatar", style: { background: clientColor(c.id) }, text: (c.label || c.id).slice(0, 1).toUpperCase() }),
      h("div", { style: { flex: 1, minWidth: 0 } }, h("h3", { text: c.label }), h("div", { class: ["state", state] }, h("i", { class: "led" }), h("span", { text: stateText }))),
      h("div", { class: "stats" }, h("div", null, h("b", { text: formatNumber(c.serverCount ?? 0) }), t("agents.servers")))),
    pathLine(t("agents.config"), c.configPath, () => reveal({ client: c.id, target: "config" })),
    c.connected ? pathLine(t("agents.profile"), c.profilePath, () => reveal({ client: c.id, target: "profile" })) : null,
    exposure,
    h("div", { class: "foot" }, action));
}

async function setExposure(c, indexed) {
  try {
    await api("PUT", "/api/agents/exposure", { changes: { [c.id]: indexed } });
    toast(t("agents.exposureSaved", { agent: c.label }), "ok", 5500);
    await loadState({ quiet: true });
    renderView();
  } catch (e) { toastError(e); renderView(); }
}

async function disconnectAgent(c) {
  const ok = await confirmModal({ title: t("agents.disconnectTitle", { agent: c.label }), body: t("agents.disconnectBody", { agent: c.label }), confirmLabel: t("agents.disconnect"), danger: true });
  if (!ok) return;
  try {
    await api("POST", `/api/agents/${enc(c.id)}/disconnect`, {});
    toast(t("agents.disconnectDone", { agent: c.label }));
    await loadState({ quiet: true });
    renderView();
  } catch (e) { toastError(e); }
}

function openConnectModal(c) {
  const st = { indexed: !!c.supportsIndexed, data: null, loading: true };
  let content;
  const load = async () => {
    st.loading = true; render();
    try { st.data = await api("GET", `/api/agents/${enc(c.id)}/snippet?indexed=${st.indexed}`); }
    catch (e) { toastError(e); st.data = null; }
    finally { st.loading = false; render(); }
  };
  const render = () => {
    if (!content) return;
    const d = st.data;
    setChildren(content,
      d ? h("p", { style: { margin: 0, color: "var(--text-2)" }, text: t("agents.connectSub", { agent: c.label }) }) : null,
      d?.configPath ? h("div", { class: "path-line" }, h("code", { title: d.configPath }, h("bdi", { text: d.configPath }))) : null,
      st.loading ? h("div", { class: "small muted" }, h("span", { class: "spin" }), " ", t("boot.loading"))
        : d ? h("div", { class: "code-wrap" }, h("pre", { class: "code-box", text: d.snippet || "" }),
          btn(t("common.copy"), { size: "xs", class: "btn xs copy-btn", onClick: () => copyText(d.snippet || "") }, "copy")) : null,
      d ? callout("info", "info", d.profileExists ? t("agents.connectProfile", { n: d.profileServerCount ?? 0 }) : t("agents.connectNoProfile")) : null,
      c.supportsIndexed ? h("label", { class: "check" },
        h("input", { type: "checkbox", checked: st.indexed, onChange: (e) => { st.indexed = e.target.checked; load(); } }), t("agents.connectIndexed")) : null);
  };
  openModal({
    size: "md",
    build: (ctl) => {
      content = h("div", { class: "modal-body stack" });
      const go = btn(t("agents.connectAction"), { variant: "primary" }, "plug");
      go.addEventListener("click", async () => {
        setBusy(go, true);
        try {
          await api("POST", `/api/agents/${enc(c.id)}/connect`, { indexed: !!st.indexed });
          ctl.close(true);
          toast(t("agents.connectDone", { agent: c.label }), "ok", 6000);
          await loadState({ quiet: true });
          renderView();
        } catch (e) { toastError(e); setBusy(go, false); }
      });
      ctl.primary = () => go.click();
      render();
      return [
        h("div", { class: "modal-head" }, h("div", { class: "grow" }, h("h2", { text: t("agents.connectTitle", { agent: c.label }) })),
          btn(t("common.close"), { iconOnly: true, variant: "ghost", onClick: () => ctl.close(true) }, "x")),
        content,
        h("div", { class: "modal-foot" }, h("div", { class: "grow" }), btn(t("common.cancel"), { onClick: () => ctl.close(true) }), go),
      ];
    },
  });
  load();
}

function otherClientsCard() {
  const o = S.other;
  const card = h("div", { class: "card mt-16" });
  const body = h("div", { class: "card-pad stack" });
  card.append(h("div", { class: "card-head" }, h("div", null, h("h3", { class: "card-title", text: t("other.title") }), h("div", { class: "small muted", text: t("other.sub") }))), body);
  const render = () => {
    body.replaceChildren();
    if (!o.data) { body.append(h("div", { class: "small muted" }, h("span", { class: "spin" }), " ", t("boot.loading"))); return; }
    const targets = o.data.targets || [];
    const sources = o.data.sources || [];
    if (!targets.length || !sources.length) { body.append(h("div", { class: "small muted", text: t("other.none") })); return; }
    if (!o.target || !targets.includes(o.target)) o.target = o.data.detected?.find((x) => targets.includes(x)) || targets[0];
    if (!o.source || !sources.includes(o.source)) o.source = sources[0] || "";
    const tSel = h("select", { class: "input", "aria-label": t("other.target") }, targets.map((x) => h("option", { value: x, text: x + ((o.data.detected || []).includes(x) ? "  ✓" : ""), selected: x === o.target })));
    tSel.addEventListener("change", () => { o.target = tSel.value; loadSnippet(); });
    const sSel = h("select", { class: "input", "aria-label": t("other.source") }, sources.map((x) => h("option", { value: x, text: DEFAULT_LABELS[x] || clientLabel(x), selected: x === o.source })));
    sSel.addEventListener("change", () => { o.source = sSel.value; loadSnippet(); });
    append(body, [
      h("div", { class: "field-row" }, field(t("other.target"), tSel), sources.length ? field(t("other.source"), sSel) : h("div")),
      o.data.detected?.length ? h("div", { class: "row-flex small" }, h("span", { class: "muted", text: t("other.detected") }), o.data.detected.map((x) => chip(x, "ok"))) : null,
      o.loading ? h("div", { class: "small muted" }, h("span", { class: "spin" }), " ", t("other.loading"))
        : o.snippet !== null ? h("div", { class: "code-wrap" }, h("pre", { class: "code-box", text: o.snippet }),
          btn(t("common.copy"), { size: "xs", class: "btn xs copy-btn", onClick: () => copyText(o.snippet) }, "copy")) : null]);
  };
  const loadSnippet = async () => {
    o.loading = true; render();
    try {
      const q = `target=${enc(o.target)}${o.source ? `&source=${enc(o.source)}` : ""}`;
      const res = await api("GET", `/api/clients/other/snippet?${q}`);
      o.snippet = res.snippet || "";
    } catch (e) { o.snippet = null; toastError(e); }
    finally { o.loading = false; render(); }
  };
  render();
  if (!o.data) {
    api("GET", "/api/clients/other").then((res) => { o.data = res; render(); if (res.targets?.length && res.sources?.length) loadSnippet(); })
      .catch((e) => { o.data = { targets: [], sources: [], detected: [] }; render(); toastError(e); });
  }
  return card;
}

/* ==========================================================================
   Usage view
   ========================================================================== */
function viewUsage() {
  const u = S.usage;
  const page = h("div", { class: "page" }, pageHead(t("usage.title"), t("usage.sub")));
  const tabs = h("div", { class: "tabs-line", role: "tablist" },
    h("button", { type: "button", class: u.tab === "calls" ? "on" : "", role: "tab", onClick: () => { u.tab = "calls"; renderView(); } }, icon("usage"), t("usage.tab.calls")),
    h("button", { type: "button", class: u.tab === "recs" ? "on" : "", role: "tab", onClick: () => { u.tab = "recs"; renderView(); } }, icon("pin"), t("usage.tab.recs")));
  page.append(tabs);
  const days = u.tab === "calls" ? u.days : u.recDays;
  const periodOpts = [{ value: 7, label: t("usage.d7") }, { value: 30, label: t("usage.d30") }];
  if (u.tab === "calls") periodOpts.unshift({ value: 1, label: t("usage.today") });
  const periods = seg(periodOpts, days, (v) => {
    if (u.tab === "calls") { u.days = v; u.data = null; } else { u.recDays = v; u.recs = null; }
    renderView();
  });
  const sel = h("select", { class: "input", style: { width: "auto", minWidth: "160px" }, "aria-label": t("usage.col.agent") },
    h("option", { value: "all", text: t("usage.allAgents"), selected: u.client === "all" }),
    clients().map((c) => h("option", { value: c.id, text: c.label, selected: u.client === c.id })));
  sel.addEventListener("change", () => { u.client = sel.value; u.data = null; u.recs = null; renderView(); });
  const reload = btn(t("common.refresh"), { iconOnly: true, onClick: () => { if (u.tab === "calls") u.data = null; else u.recs = null; renderView(); } }, "refresh");
  page.append(h("div", { class: "toolbar" }, periods, sel, h("div", { class: "grow" }), reload));
  const content = h("div");
  page.append(content);
  if (u.tab === "calls") renderUsageCalls(content); else renderRecs(content);
  return page;
}

function unavailableNote(un) {
  if (!un || (Array.isArray(un) && !un.length)) return null;
  const why = Array.isArray(un) ? un.map((x) => (DEFAULT_LABELS[x] ? clientLabel(x) : String(x))).join(", ") : typeof un === "string" ? un : "";
  return callout("amber", "warn", why ? t("usage.unavailable", { why }) : t("usage.unavailableGeneric"));
}

function loadingBox() {
  return h("div", { class: "card" }, h("div", { class: "empty" }, h("span", { class: "spin" }), " ", t("boot.loading")));
}

function sortRows(rows, sort) {
  const { key, dir } = sort;
  return [...rows].sort((a, b) => {
    const x = a[key]; const y = b[key];
    if (typeof x === "number" || typeof y === "number") return ((x ?? -Infinity) - (y ?? -Infinity)) * dir;
    return String(x ?? "").localeCompare(String(y ?? "")) * dir;
  });
}

function sortableHead(cols, sort, onSort) {
  return h("tr", null, cols.map(([key, label, num]) => h("th", {
    class: ["sortable", num && "num"], "aria-sort": sort.key === key ? (sort.dir > 0 ? "ascending" : "descending") : null,
    onClick: () => onSort(key, num),
  }, label, sort.key === key ? h("span", { class: "arrow", text: sort.dir > 0 ? "▲" : "▼" }) : null)));
}

async function renderUsageCalls(box) {
  const u = S.usage;
  if (!u.data) {
    box.replaceChildren(loadingBox());
    const key = `${u.days}|${u.client}`;
    try {
      const res = await api("GET", `/api/usage?days=${u.days}&client=${enc(u.client)}`);
      if (`${u.days}|${u.client}` !== key) return;
      u.data = res;
    } catch (e) { toastError(e); u.data = { rows: [], totals: {}, error: e.message }; }
    if (S.view === "usage" && u.tab === "calls" && document.contains(box)) renderUsageCalls(box);
    return;
  }
  const d = u.data;
  const tot = d.totals || {};
  const calls = tot.calls || 0;
  const kpi = (label, value, cls) => h("div", { class: ["card kpi", cls] },
    h("div", { class: "label", text: label }), h("div", { class: "value", text: formatNumber(value || 0) }),
    h("div", { class: "bar" }, h("i", { style: { width: `${calls ? Math.round(((value || 0) / calls) * 100) : 0}%` } })));
  const cols = [
    ["clientLabel", t("usage.col.agent")], ["server", t("usage.col.server")], ["calls", t("usage.col.calls"), true],
    ["success", t("usage.col.success"), true], ["errors", t("usage.col.errors"), true], ["uncertain", t("usage.col.uncertain"), true],
    ["averageMs", t("usage.col.avg"), true], ["rawKiB", t("usage.col.raw"), true], ["views", t("usage.col.views"), true],
    ["savedKiB", t("usage.col.saved"), true], ["searches", t("usage.col.searches"), true], ["details", t("usage.col.details")],
  ];
  const rows = sortRows(d.rows || [], u.sort);
  const table = rows.length ? h("div", { class: "card table-wrap" }, h("table", { class: "table" },
    h("thead", null, sortableHead(cols, u.sort, (key, num) => { u.sort = { key, dir: u.sort.key === key ? -u.sort.dir : (num ? -1 : 1) }; renderUsageCalls(box); })),
    h("tbody", null, rows.map((r) => h("tr", null,
      h("td", null, h("span", { class: "row-flex", style: { gap: "6px" } }, h("i", { class: "dot", style: { width: "7px", height: "7px", borderRadius: "50%", background: clientColor(r.client), display: "inline-block" } }), r.clientLabel || clientLabel(r.client))),
      h("td", { style: { fontWeight: 600 }, text: r.server }),
      h("td", { class: "num", text: formatNumber(r.calls) }),
      h("td", { class: "num", style: { color: "var(--ok)" }, text: formatNumber(r.success) }),
      h("td", { class: "num", style: r.errors ? { color: "var(--danger)", fontWeight: 600 } : null, text: formatNumber(r.errors) }),
      h("td", { class: "num", style: r.uncertain ? { color: "var(--amber)" } : null, text: formatNumber(r.uncertain) }),
      h("td", { class: "num", text: formatNumber(r.averageMs) }),
      h("td", { class: "num", text: formatNumber(r.rawKiB, 1) }),
      h("td", { class: "num", text: formatNumber(r.views) }),
      h("td", { class: "num", text: formatNumber(r.savedKiB, 1) }),
      h("td", { class: "num", text: formatNumber(r.searches) }),
      h("td", { class: "details-cell", text: Array.isArray(r.details) ? r.details.join(" · ") : (r.details || "") }))))))
    : h("div", { class: "card" }, h("div", { class: "empty" }, h("div", { class: "empty-art" }, icon("usage")), h("p", { text: t("usage.empty") })));
  box.replaceChildren(
    unavailableNote(d.unavailable) || "",
    h("div", { class: "kpis" }, kpi(t("usage.kpi.calls"), tot.calls), kpi(t("usage.kpi.success"), tot.success, "ok"), kpi(t("usage.kpi.errors"), tot.errors, "err"), kpi(t("usage.kpi.uncertain"), tot.uncertain, "warn")),
    table);
}

const REC_STATUS_ORDER = ["Suggested", "Pinned", "Needs list refresh", "Large declaration", "Rarely searched", "Too few samples"];

async function renderRecs(box) {
  const u = S.usage;
  if (!u.recs) {
    box.replaceChildren(loadingBox());
    const key = `${u.recDays}|${u.client}`;
    try {
      const res = await api("GET", `/api/recommendations?days=${u.recDays}&client=${enc(u.client)}`);
      if (`${u.recDays}|${u.client}` !== key) return;
      u.recs = res;
    } catch (e) { toastError(e); u.recs = { rows: [], suggestedCount: 0, totalCount: 0 }; }
    if (S.view === "usage" && u.tab === "recs" && document.contains(box)) renderRecs(box);
    return;
  }
  const d = u.recs;
  const statusLabel = (s) => { const k = `recs.status.${s}`; const v = t(k); return v === k ? s : v; };
  const statusCls = (s) => (s === "Suggested" ? "suggested" : s === "Pinned" ? "pinned" : s === "Needs list refresh" || s === "Large declaration" ? "warn" : "");
  const cols = [
    ["clientLabel", t("usage.col.agent")], ["server", t("usage.col.server")], ["tool", t("recs.col.tool")],
    ["calls", t("recs.col.calls"), true], ["days", t("recs.col.days"), true], ["discovered", t("recs.col.discovered"), true],
    ["direct", t("recs.col.direct"), true], ["size", t("recs.col.size"), true], ["tokens", t("recs.col.tokens"), true],
    ["status", t("recs.col.status")], ["_action", ""],
  ];
  let rows = d.rows || [];
  if (u.recSort.key === "status") {
    rows = [...rows].sort((a, b) => (REC_STATUS_ORDER.indexOf(a.status) - REC_STATUS_ORDER.indexOf(b.status)) * u.recSort.dir || (b.calls || 0) - (a.calls || 0));
  } else rows = sortRows(rows, u.recSort);
  const pinBtn = (r) => {
    const b = btn(r.pinned ? t("recs.unpin") : t("recs.pin"), {
      size: "xs", variant: r.pinned ? "ghost" : "primary", disabled: !r.pinned && r.status !== "Suggested",
    }, r.pinned ? "x" : "pin");
    b.addEventListener("click", async () => {
      setBusy(b, true);
      try {
        const res = await api("POST", "/api/recommendations/apply", { client: r.client, server: r.server, tool: r.tool, key: r.key, days: u.recDays });
        const pinned = typeof res.pinned === "boolean" ? res.pinned : !r.pinned;
        toast(pinned ? t("recs.pinned", { tool: r.tool }) : t("recs.unpinned", { tool: r.tool }));
        u.recs = null;
        renderRecs(box);
        loadState({ quiet: true });
      } catch (e) { toastError(e); setBusy(b, false); }
    });
    return b;
  };
  const table = rows.length ? h("div", { class: "card table-wrap" }, h("table", { class: "table" },
    h("thead", null, sortableHead(cols.slice(0, -1), u.recSort, (key, num) => { u.recSort = { key, dir: u.recSort.key === key ? -u.recSort.dir : (num ? -1 : 1) }; renderRecs(box); })),
    h("tbody", null, rows.map((r) => h("tr", null,
      h("td", { text: r.clientLabel || clientLabel(r.client) }),
      h("td", { style: { fontWeight: 600 }, text: r.server }),
      h("td", null, h("code", { text: r.tool })),
      h("td", { class: "num", text: formatNumber(r.calls) }),
      h("td", { class: "num", text: formatNumber(r.days) }),
      h("td", { class: "num", text: formatNumber(r.discovered) }),
      h("td", { class: "num", text: formatNumber(r.direct) }),
      h("td", { class: "num", text: typeof r.size === "number" ? `${formatNumber(r.size)} B` : (r.size ?? "—") }),
      h("td", { class: "num", text: formatNumber(r.tokens) }),
      h("td", null, h("span", { class: ["status-tag", statusCls(r.status)], text: statusLabel(r.status) })),
      h("td", { class: "num" }, pinBtn(r)))))))
    : h("div", { class: "card" }, h("div", { class: "empty" }, h("div", { class: "empty-art" }, icon("pin")), h("p", { text: t("recs.empty") })));
  // Header row for the action column (no sort)
  table.querySelector("thead tr")?.append(h("th"));
  box.replaceChildren(
    unavailableNote(d.unavailable) || "",
    h("div", { class: "row-flex", style: { marginBottom: "12px", justifyContent: "space-between" } },
      h("b", { text: t("recs.summary", { n: formatNumber(d.suggestedCount || 0), total: formatNumber(d.totalCount || 0) }) })),
    callout("info", "info", t("recs.hint")),
    h("div", { class: "mt-16" }, table));
}

/* ==========================================================================
   Ports view
   ========================================================================== */
function viewPorts() {
  const recheck = btn(t("ports.recheck"), { variant: "primary" }, "refresh");
  recheck.addEventListener("click", async () => {
    setBusy(recheck, true);
    try {
      const res = await api("POST", "/api/ports/refresh", {});
      if (res.ports) { S.state.ports = res.ports; renderPortsStatus(); }
      if (res.ports?.checking) schedulePortsPoll(); else toast(t("ports.checked"));
    } catch (e) { toastError(e); }
    finally { setBusy(recheck, false); }
  });
  S.el.portStatus = h("div");
  S.el.portMap = h("div");
  const page = h("div", { class: "page" },
    pageHead(t("ports.title"), t("ports.sub"), recheck),
    h("div", { class: "split" }, S.el.portStatus, S.el.portMap));
  renderPortsStatus();
  renderPortMap();
  return page;
}

function renderPortsStatus() {
  const box = S.el.portStatus;
  if (!box || S.view !== "ports") return;
  const p = S.state?.ports || {};
  const items = p.items || [];
  const stateEl = (s) => h("span", { class: ["port-state", s || "unknown"], text: t(`ports.state.${["open", "closed", "checking"].includes(s) ? s : "unknown"}`) });
  box.replaceChildren(
    p.error ? callout("danger", "warn", typeof p.error === "string" ? p.error : t("ports.error")) : "",
    h("div", { class: "card" },
      h("div", { class: "card-head" }, h("h3", { class: "card-title", text: t("ports.title") }),
        h("span", { class: "small muted" }, p.checking ? h("span", { class: "spin" }) : null, " ", p.summary || "")),
      items.length ? h("div", { class: "table-wrap" }, h("table", { class: "table" },
        h("thead", null, h("tr", null, h("th", { text: t("ports.col.name") }), h("th", { text: t("ports.col.address") }), h("th", { text: t("ports.col.state") }), h("th", { text: t("ports.col.agents") }))),
        h("tbody", null, items.map((it) => h("tr", null,
          h("td", { style: { fontWeight: 600 }, text: it.name }),
          h("td", null, h("code", { text: it.address || `${it.host || "127.0.0.1"}:${it.port}` })),
          h("td", null, stateEl(it.state)),
          h("td", null, h("div", { class: "row-flex", style: { gap: "4px" } }, (it.clients || []).map((id) => chip(clientLabel(id), "outline")))))))))
        : h("div", { class: "empty" }, h("div", { class: "empty-art" }, icon("ports")), h("p", { text: t("ports.empty") }))));
}

function renderPortMap() {
  const box = S.el.portMap;
  if (!box || S.view !== "ports") return;
  const p = S.state?.ports || {};
  const mappings = p.stdioMappings || {};
  const names = [...new Set([...(p.stdioServers || []), ...Object.keys(mappings)])].sort((a, b) => a.localeCompare(b));
  const rows = names.map((name) => {
    const saved = mappings[name] ?? "";
    const value = S.portDrafts[name] ?? saved;
    const inp = h("input", { class: "input mono", value, placeholder: t("ports.mappingPh"), spellcheck: false, autocomplete: "off", "aria-label": name });
    const save = btn(t("common.save"), { size: "sm", variant: "primary", disabled: value === saved });
    inp.addEventListener("input", () => { S.portDrafts[name] = inp.value; save.disabled = inp.value === saved; });
    inp.addEventListener("keydown", (e) => { if (e.key === "Enter") save.click(); });
    const pick = pickerButton(t("common.chooseFile"), "fileJson", () => pickFile("json"), (path) => { inp.value = path; S.portDrafts[name] = path; save.disabled = path === saved; }, { size: "sm", iconOnly: true });
    save.addEventListener("click", async () => {
      setBusy(save, true);
      try {
        const v = inp.value.trim();
        const res = await api("PUT", "/api/ports/mapping", { name, value: v });
        delete S.portDrafts[name];
        if (res.ports) S.state.ports = res.ports;
        toast(v ? t("ports.mappingSaved", { name }) : t("ports.mappingCleared", { name }));
        renderPortsStatus();
        renderPortMap();
        if (res.ports?.checking) schedulePortsPoll();
      } catch (e) { toastError(e); setBusy(save, false); }
    });
    return h("div", { class: "field" }, h("div", { class: "field-label", text: name }), h("div", { class: "input-row" }, inp, pick, save));
  });
  box.replaceChildren(h("div", { class: "card" },
    h("div", { class: "card-head" }, h("h3", { class: "card-title", text: t("ports.mapping") })),
    h("div", { class: "card-pad stack" },
      h("div", { class: "hint small muted", text: t("ports.mappingHint") }),
      rows.length ? rows : h("div", { class: "small muted", text: t("ports.noStdio") }))));
}

/* ==========================================================================
   Keyboard & boot
   ========================================================================== */
function isTyping(el) {
  return el && (/^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) || el.isContentEditable);
}

function focusSearch() {
  if (S.modal) return;
  if (S.view !== "servers") setView("servers");
  requestAnimationFrame(() => { S.el.search?.focus(); S.el.search?.select(); });
}

document.addEventListener("keydown", (e) => {
  if (S.stopped) return;
  const key = e.key;
  if ((e.ctrlKey || e.metaKey) && key.toLowerCase() === "k") { e.preventDefault(); focusSearch(); return; }
  if (key === "Escape") {
    if (closeMenu()) { e.preventDefault(); return; }
    if (S.modal) { e.preventDefault(); S.modal.close(); return; }
    if (S.drawer) {
      if (S.drawer.pending) { S.drawer.pending = null; renderDrawerFoot(); return; }
      e.preventDefault(); closeDrawer(); return;
    }
    return;
  }
  if (S.modal && (e.ctrlKey || e.metaKey) && key === "Enter") { e.preventDefault(); S.modal.primary?.(); return; }
  if (isTyping(e.target) || e.ctrlKey || e.metaKey || e.altKey) return;
  if (S.modal) return;
  if (key === "/") { e.preventDefault(); focusSearch(); }
  else if (key === "n" || key === "N") { e.preventDefault(); openAddModal(); }
});

$("#drawer").addEventListener("focusout", () => {
  setTimeout(() => { if (S.drawer?.needsRender && !focusIn($("#drawer"))) renderDrawer(); }, 0);
});

document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") pollTick(); });
window.addEventListener("beforeunload", (e) => {
  if (S.stopped) return;
  if (drawerDirty()) { e.preventDefault(); e.returnValue = ""; }
});

async function boot() {
  try {
    const health = await api("GET", "/api/health");
    setLanguage(health.language);
  } catch { /* state request below reports the problem */ }
  const ok = await loadState();
  if (!ok) return;
  setInterval(pollTick, 10000);
  setInterval(() => { if (!S.offline && S.state) renderSidebar(); }, 30000);
}

boot();
