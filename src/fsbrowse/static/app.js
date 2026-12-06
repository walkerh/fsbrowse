// fsb single-page app: list view, breadcrumbs, #/path routing, keyboard.
// The file viewers are in viewer.js; the column and tree views in
// columns.js and tree.js, sharing preview.js; the key help in help.js.
//
// File names are untrusted: they are inserted with textContent only.

"use strict";

// Bindings match KeyboardEvent.code (positional: the key's place on the
// keyboard, whatever the layout) or KeyboardEvent.key (mnemonic: the
// character typed). From /api/config: the defaults in keymap.py, merged
// with the user's keys.toml.
let KEYMAP = [];

// Actions that do the same in every view.
const GLOBAL_ACTIONS = {
  filter: () => focusFilter(),
  copyPath: () => copyPath(),
  viewList: () => setView("list"),
  viewColumns: () => setView("columns"),
  viewTree: () => setView("tree"),
  help: () => openHelp(), // help.js
};

const LIST_ACTIONS = {
  up: () => moveSelection(-1),
  down: () => moveSelection(1),
  first: () => selectIndex(0),
  last: () => selectIndex(state.visible.length - 1),
  pageUp: () => moveSelection(-pageSize()),
  pageDown: () => moveSelection(pageSize()),
  parent: goParent,
  open: () => openEntry(state.visible[state.selected]),
  close: clearFilter,
  toggleHidden: () => setShowHidden(!state.showHidden),
  reload: () => route(),
  maximize: () => {}, // the column view's preview only
};

// Inside a viewer, movement keys scroll; A, Esc, and Backspace go back.
const VIEWER_ACTIONS = {
  up: () => scroller().scrollBy({ top: -SCROLL_STEP }),
  down: () => scroller().scrollBy({ top: SCROLL_STEP }),
  first: () => scroller().scrollTo({ top: 0 }),
  last: () => scroller().scrollTo({ top: scroller().scrollHeight }),
  pageUp: () => scroller().scrollBy({ top: -0.85 * scroller().clientHeight }),
  pageDown: () => scroller().scrollBy({ top: 0.85 * scroller().clientHeight }),
  parent: goParent,
  open: () => {},
  close: goParent,
  toggleHidden: () => setShowHidden(!state.showHidden),
  reload: () => route({ keepView: true }),
  maximize: () => {}, // already full-page
};

const COLUMN_ACTIONS = {
  up: () => moveColumnSelection(-1),
  down: () => moveColumnSelection(1),
  first: () => selectColumnIndex(0),
  last: () => selectColumnIndex(Infinity),
  pageUp: () => moveColumnSelection(-columnPageSize()),
  pageDown: () => moveColumnSelection(columnPageSize()),
  parent: columnParent,
  open: columnOpen,
  close: clearFilter,
  toggleHidden: () => setShowHidden(!state.showHidden),
  reload: () => route({ keepView: true }),
  maximize: toggleMaximize,
};

const TREE_ACTIONS = {
  up: () => moveTreeSelection(-1),
  down: () => moveTreeSelection(1),
  first: () => selectTreeIndex(0),
  last: () => selectTreeIndex(Infinity),
  pageUp: () => moveTreeSelection(-treePageSize()),
  pageDown: () => moveTreeSelection(treePageSize()),
  parent: treeParent,
  open: treeOpen,
  close: clearFilter,
  toggleHidden: () => setShowHidden(!state.showHidden),
  reload: () => route({ keepView: true }),
  maximize: toggleMaximize,
};

// The column and tree views' preview scrolls like the viewer; going back
// returns the keys to the columns or tree.
const PREVIEW_ACTIONS = {
  ...VIEWER_ACTIONS,
  parent: () => setPaneFocus("nav"),
  close: () => setPaneFocus("nav"),
  maximize: toggleMaximize,
};

const VIEWS = ["list", "columns", "tree"];
const SCROLL_STEP = 40; // pixels
const scroller = () => viewerScroller() ?? (isSplitMode() ? el.preview : el.main);

const HIDDEN_LABELS = {
  rule: "hidden by rule",
  gitignore: "gitignored",
  dot: "dot-file",
};

// Type column labels for highlight.js ids from lang.py. Ids not listed
// fall back to the extension; "xml" and "ini" are left out on purpose,
// since they stand for .html, .svg, .toml, and .cfg too.
const LANG_KINDS = {
  awk: "Awk",
  bash: "Shell",
  c: "C",
  cpp: "C++",
  css: "CSS",
  diff: "Diff",
  dockerfile: "Dockerfile",
  go: "Go",
  java: "Java",
  javascript: "JavaScript",
  json: "JSON",
  makefile: "Makefile",
  markdown: "Markdown",
  perl: "Perl",
  python: "Python",
  r: "R",
  ruby: "Ruby",
  rust: "Rust",
  sql: "SQL",
  typescript: "TypeScript",
  yaml: "YAML",
};

const collator = new Intl.Collator(undefined, {
  numeric: true,
  sensitivity: "base",
});

const state = {
  path: [], // segments of the current directory or file, decoded
  view: "list", // the chosen view: list, columns, or tree
  mode: "list", // what is shown: list, file, columns, or tree
  listPath: null, // key of the directory in entries, or null
  entries: [], // everything /api/list returned
  visible: [], // entries shown, in display order
  selected: 0, // index into visible
  showHidden: false,
  // Names shown must contain text (case-insensitive). scope: what it
  // filters (see filterScope); it clears when that changes.
  filter: { text: "", scope: null },
  root: null, // the root's absolute path as launched, from /api/config
  sort: { key: "name", dir: 1 },
  lastSelected: new Map(), // directory key -> name selected there
  loadSeq: 0, // ignores responses to superseded requests
};

const el = {};

main();

// Entry point

function main() {
  for (const id of [
    "crumbs", "view", "show-hidden", "theme", "main", "list-view", "listing",
    "status", "viewer", "split-view", "columns", "tree", "preview",
    "preview-status", "toggle-max", "help-button", "help", "help-keys",
    "help-close", "copy-path", "toast", "filter",
  ]) {
    el[id] = document.getElementById(id);
  }
  el.tbody = el.listing.tBodies[0];
  initViewer();
  initPane();
  initColumns();
  initTree();
  initHelp();
  initView();
  initTheme();
  initShowHidden();
  initFilter();
  for (const th of el.listing.tHead.rows[0].cells) {
    th.addEventListener("click", () => setSort(th.dataset.key));
  }
  el.tbody.addEventListener("click", onRowClick);
  el.tbody.addEventListener("dblclick", onRowDoubleClick);
  el["copy-path"].addEventListener("click", copyPath);
  document.addEventListener("keydown", onKeyDown);
  window.addEventListener("hashchange", () => route());
  loadConfig();
  route();
}

async function loadConfig() {
  try {
    const config = await getJson("/api/config");
    state.root = config.root;
    KEYMAP = config.keys;
  } catch (err) {
    console.error("Cannot load the config:", err); // the mouse still works
  }
}

// Routing

// Show whatever the hash names: a directory listing or a file viewer, or in
// the column and tree views, the entry it names selected. keepView keeps
// the viewer's toggles and scroll; cached reuses those views' listings.
async function route({ keepView = false, cached = false } = {}) {
  const path = parseHash(location.hash);
  const from = state.path;
  // Coming back up from a child: select the entry we left.
  const isParent =
    from.length === path.length + 1 && path.every((s, i) => s === from[i]);
  if (state.mode === "list" && state.listPath !== null) {
    state.lastSelected.set(state.listPath, selectedName());
  }
  const seq = ++state.loadSeq;
  const isCurrent = () => seq === state.loadSeq;
  const scroll = el.main.scrollTop;
  state.path = path;
  renderCrumbs();
  document.title = "fsb: /" + path.join("/");
  try {
    if (state.view === "columns") {
      await showColumns(path, isCurrent, { keepView, cached });
      return;
    }
    if (state.view === "tree") {
      await showTree(path, isCurrent, { keepView, cached });
      return;
    }
    const entry = await getJson(apiUrl("stat", path));
    if (!isCurrent()) return;
    if (isDir(entry)) {
      const data = await getJson(apiUrl("list", path));
      if (!isCurrent()) return;
      setMode("list");
      state.entries = data.entries;
      state.listPath = dirKey(path);
      renderListing(isParent ? from[from.length - 1] : state.lastSelected.get(dirKey(path)));
    } else {
      await showFile(entry, path, isCurrent, { keepMode: keepView });
      if (!isCurrent()) return;
      setMode("file");
      el.main.scrollTop = keepView ? scroll : 0;
    }
  } catch (err) {
    if (!isCurrent()) return;
    if (state.view !== "list") {
      showSplitError(path, err);
    } else {
      showError(path, err);
    }
  }
}

function navigate(path) {
  const hash = hashFor(path);
  if (location.hash === hash) {
    route();
  } else {
    location.hash = hash;
  }
}

function goParent() {
  if (state.path.length) navigate(state.path.slice(0, -1));
}

function openEntry(entry) {
  if (entry && !entry.blocked) navigate([...state.path, entry.name]);
}

// Rendering

// The viewer lives in the main area, or in the column and tree views'
// preview pane, where preview.js decides when it shows.
function setMode(mode) {
  state.mode = mode;
  const split = isSplitMode();
  el["list-view"].hidden = mode !== "list";
  el["split-view"].hidden = !split;
  el.columns.hidden = mode !== "columns";
  el.tree.hidden = mode !== "tree";
  el.main.classList.toggle("split-mode", split);
  const home = split ? el.preview : el.main;
  if (el.viewer.parentElement !== home) home.append(el.viewer);
  if (!split) el.viewer.hidden = mode !== "file";
  el.filter.hidden = mode === "file"; // a full-page file has no listing
}

function showError(path, err) {
  setMode("list");
  state.entries = [];
  state.listPath = null;
  renderListing();
  el.status.textContent = `Cannot open /${path.join("/")} (${err.message})`;
  el.status.classList.add("error");
}

function renderListing(selectName) {
  const text = activeFilter();
  state.visible = sortEntries(
    state.entries.filter(
      (e) => (state.showHidden || !e.hidden) && matchesFilter(e.name, text),
    ),
  );
  el.tbody.replaceChildren(...state.visible.map(makeRow));
  renderSortIndicator();
  renderStatus();
  const found = state.visible.findIndex((e) => e.name === selectName);
  selectIndex(Math.max(found, 0));
}

function renderCrumbs() {
  const parts = [makeCrumb("/", [])];
  state.path.forEach((name, i) => {
    if (i) parts.push(document.createTextNode(" / "));
    parts.push(makeCrumb(name, state.path.slice(0, i + 1)));
  });
  el.crumbs.replaceChildren(...parts);
  el.crumbs.lastElementChild.setAttribute("aria-current", "page");
}

function makeCrumb(label, path) {
  const a = document.createElement("a");
  a.textContent = label;
  a.href = hashFor(path);
  return a;
}

function makeRow(entry, index) {
  const tr = document.createElement("tr");
  tr.dataset.index = index;
  tr.classList.add("type-" + entry.type);
  if (isDir(entry)) tr.classList.add("is-dir");
  if (entry.hidden) {
    tr.classList.add("hidden");
    tr.title = HIDDEN_LABELS[entry.hidden] || "hidden";
  }
  if (entry.collapsed) tr.classList.add("stub");
  if (entry.blocked) tr.classList.add("blocked");
  if (entry.exec) tr.classList.add("exec");
  tr.append(nameCell(entry), kindCell(entry), sizeCell(entry), mtimeCell(entry));
  return tr;
}

function nameCell(entry) {
  const td = document.createElement("td");
  td.className = "name";
  const label = entry.name + (isDir(entry) ? "/" : "");
  let link;
  if (entry.blocked) {
    link = document.createElement("span");
  } else {
    link = document.createElement("a");
    link.href = hashFor([...state.path, entry.name]);
  }
  link.textContent = label;
  td.append(link);
  if (entry.type === "symlink") {
    const target = document.createElement("span");
    target.className = "target";
    target.textContent = " → " + (entry.target ?? "?");
    td.append(target);
  }
  return td;
}

function kindCell(entry) {
  const td = document.createElement("td");
  td.className = "kind";
  td.textContent = kindOf(entry);
  return td;
}

function sizeCell(entry) {
  const td = document.createElement("td");
  td.className = "size";
  if (entry.type === "file") {
    td.textContent = formatSize(entry.size);
    td.title = entry.size.toLocaleString() + " bytes";
  }
  return td;
}

function mtimeCell(entry) {
  const td = document.createElement("td");
  td.className = "mtime";
  const date = new Date(entry.mtime * 1000);
  td.textContent = formatDate(date);
  td.title = date.toString();
  return td;
}

function renderStatus() {
  const hidden = state.entries.filter((e) => e.hidden).length;
  const parts = [];
  if (!state.entries.length) {
    parts.push("Empty directory.");
  } else if (state.filter.text) {
    const n = state.visible.length;
    parts.push(`${n} ${n === 1 ? "match" : "matches"} for “${state.filter.text}” (Esc clears).`);
  } else if (!state.visible.length) {
    parts.push("No visible entries.");
  }
  if (hidden) {
    const noun = hidden === 1 ? "entry" : "entries";
    parts.push(
      state.showHidden
        ? `${hidden} hidden ${noun} shown dimmed.`
        : `${hidden} hidden ${noun} (press . to show).`,
    );
  }
  el.status.textContent = parts.join(" ");
  el.status.classList.remove("error");
}

function renderSortIndicator() {
  for (const th of el.listing.tHead.rows[0].cells) {
    if (th.dataset.key === state.sort.key) {
      th.setAttribute("aria-sort", state.sort.dir > 0 ? "ascending" : "descending");
    } else {
      th.removeAttribute("aria-sort");
    }
  }
}

// Selection

function selectIndex(index) {
  const rows = el.tbody.rows;
  rows[state.selected]?.classList.remove("selected");
  if (!rows.length) {
    state.selected = 0;
    return;
  }
  state.selected = Math.min(Math.max(index, 0), rows.length - 1);
  const row = rows[state.selected];
  row.classList.add("selected");
  row.scrollIntoView({ block: "nearest" });
}

function moveSelection(delta) {
  selectIndex(state.selected + delta);
}

function selectedName() {
  return state.visible[state.selected]?.name;
}

function pageSize() {
  const row = el.tbody.rows[0];
  if (!row) return 1;
  return Math.max(1, Math.floor(el.main.clientHeight / row.offsetHeight) - 2);
}

// Event handlers

function onKeyDown(event) {
  if (event.ctrlKey || event.metaKey || event.altKey) return;
  if (el.help.open) return; // help.js handles its own keys
  const target = event.target;
  if (target.closest?.(
    "input:not([type=checkbox]), select, textarea, [contenteditable]",
  )) {
    return;
  }
  // Let Enter and Space press a focused button or follow a focused link.
  if ((event.key === "Enter" || event.key === " ") && target.closest?.("button, a")) {
    return;
  }
  const binding = KEYMAP.find(
    (b) => (b.code && b.code === event.code) || (b.key && b.key === event.key),
  );
  if (!binding) return;
  event.preventDefault();
  (GLOBAL_ACTIONS[binding.action] ?? currentActions()[binding.action])();
}

function currentActions() {
  if (isSplitMode() && pane.focus === "preview") return PREVIEW_ACTIONS;
  if (state.mode === "columns") return COLUMN_ACTIONS;
  if (state.mode === "tree") return TREE_ACTIONS;
  return state.mode === "file" ? VIEWER_ACTIONS : LIST_ACTIONS;
}

function onRowClick(event) {
  const row = event.target.closest("tr");
  if (row) selectIndex(Number(row.dataset.index));
}

function onRowDoubleClick(event) {
  if (event.target.closest("a")) return; // the link already opened it
  const row = event.target.closest("tr");
  if (row) openEntry(state.visible[Number(row.dataset.index)]);
}

// Filter

function initFilter() {
  el.filter.addEventListener("input", () => {
    state.filter = { text: el.filter.value, scope: filterScope() };
    applyFilter();
  });
  el.filter.addEventListener("keydown", onFilterKey);
}

function focusFilter() {
  if (state.mode === "file") return; // nothing to filter
  if (isSplitMode()) setPaneFocus("nav");
  el.filter.focus();
  el.filter.select();
}

function clearFilter() {
  if (!state.filter.text) return;
  state.filter.text = "";
  el.filter.value = "";
  applyFilter();
}

// In the box, ↑ and ↓ move the selection; Enter hands the keys back to
// the listing, keeping the filter; Esc clears it and hands them back. No
// name holds a "/", so it selects the text to retype, as from the listing.
function onFilterKey(event) {
  if (event.key === "/") {
    event.preventDefault();
    el.filter.select();
  } else if (event.key === "ArrowUp" || event.key === "ArrowDown") {
    event.preventDefault();
    currentActions()[event.key === "ArrowUp" ? "up" : "down"]();
  } else if (event.key === "Enter" || event.key === "Escape") {
    event.preventDefault();
    if (event.key === "Escape") clearFilter();
    el.filter.blur();
  }
}

// Show the listing with the filter applied. If the selection no longer
// matches, select the first entry that does.
async function applyFilter() {
  if (state.mode === "list") {
    renderListing(selectedName());
    return;
  }
  if (!isSplitMode()) return;
  const seq = state.loadSeq;
  await route({ keepView: true, cached: true });
  if (seq + 1 !== state.loadSeq) return; // something else routed meanwhile
  const text = state.filter.text.toLowerCase();
  const name = state.path[state.path.length - 1];
  if (!text || name === undefined || matchesFilter(name, text)) return;
  const first = state.mode === "columns" ? firstColumnMatch(text) : firstTreeMatch(text);
  if (first) selectPath(first, { replace: true });
}

// The filter's text, lowercased, if it applies to what is shown; a filter
// left from another scope is cleared first.
function activeFilter() {
  if (state.filter.text && state.filter.scope !== filterScope()) {
    state.filter.text = "";
    el.filter.value = "";
  }
  return state.filter.text.toLowerCase();
}

// What the filter applies to: the listed folder, the selection's column,
// or (in the tree) every open folder.
function filterScope() {
  if (state.mode === "list") return "list:" + state.listPath;
  if (state.mode === "columns") return "columns:" + dirKey(state.path.slice(0, -1));
  if (state.mode === "tree") return "tree";
  return null;
}

function matchesFilter(name, text) {
  return !text || name.toLowerCase().includes(text);
}

// Copy path

// Copy the selection's absolute path: in the list view the selected entry
// (the directory itself when empty); elsewhere the hash names the
// selection.
async function copyPath() {
  if (state.root === null) {
    showToast("Cannot copy: the root's path has not loaded", true);
    return;
  }
  const name = state.mode === "list" ? selectedName() : undefined;
  const text = absolutePath(name === undefined ? state.path : [...state.path, name]);
  try {
    await navigator.clipboard.writeText(text);
    showToast("Copied " + text);
  } catch (err) {
    showToast(`Cannot copy ${text} (${err.message})`, true);
  }
}

function absolutePath(path) {
  return [state.root.replace(/\/+$/, ""), ...path].join("/") || "/";
}

let toastTimer = 0;

function showToast(message, isError = false) {
  el.toast.textContent = message;
  el.toast.classList.toggle("error", isError);
  el.toast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.toast.hidden = true; }, isError ? 6000 : 2500);
}

// Settings

function initView() {
  state.view = readPref("view", VIEWS, "list"); // from prefs.js
  el.view.value = state.view;
  el.view.addEventListener("change", () => setView(el.view.value));
}

function setView(view) {
  if (view === state.view) return;
  state.view = view;
  el.view.value = view;
  writePref("view", view);
  route({ keepView: true });
}

function initTheme() {
  el.theme.value = document.documentElement.dataset.theme;
  el.theme.addEventListener("change", () => {
    document.documentElement.dataset.theme = el.theme.value;
    writePref("theme", el.theme.value); // from prefs.js
  });
}

function initShowHidden() {
  try {
    state.showHidden = sessionStorage.getItem("fsb-show-hidden") === "1";
  } catch {
    // Storage unavailable: default off.
  }
  el["show-hidden"].checked = state.showHidden;
  el["show-hidden"].addEventListener("change", () =>
    setShowHidden(el["show-hidden"].checked),
  );
}

function setShowHidden(on) {
  const name = selectedName();
  state.showHidden = on;
  el["show-hidden"].checked = on;
  try {
    sessionStorage.setItem("fsb-show-hidden", on ? "1" : "0");
  } catch {
    // Storage unavailable: the choice lasts for this page only.
  }
  if (isSplitMode()) {
    route({ keepView: true, cached: true });
  } else {
    renderListing(name);
  }
}

function setSort(key) {
  const name = selectedName();
  const { sort } = state;
  sort.dir = sort.key === key ? -sort.dir : 1;
  sort.key = key;
  renderListing(name);
}

// Sorting

function sortEntries(entries, { key, dir } = state.sort) {
  return entries.slice().sort((a, b) => {
    const folders = Number(isDir(b)) - Number(isDir(a));
    if (folders) return folders; // folders first, whatever the order
    let cmp = 0;
    if (key === "size" && !isDir(a)) cmp = a.size - b.size;
    if (key === "mtime") cmp = a.mtime - b.mtime;
    if (key === "kind") cmp = collator.compare(kindOf(a), kindOf(b));
    return dir * (cmp || collator.compare(a.name, b.name));
  });
}

// Type column: a short kind. A symlink shows its target's kind (the name
// cell already shows the arrow); lang comes from the target too.
function kindOf(entry) {
  if (isDir(entry)) return "Folder";
  if (entry.type === "other") return "Other";
  if (entry.type === "symlink" && entry.target_type !== "file") return "Link";
  if (LANG_KINDS[entry.lang]) return LANG_KINDS[entry.lang];
  if (entry.ext) return entry.ext.slice(1).toUpperCase();
  return "File";
}

// Paths and URLs

function parseHash(hash) {
  const segments = [];
  for (const raw of hash.replace(/^#\/?/, "").split("/")) {
    const name = safeDecode(raw);
    if (name === "" || name === ".") continue;
    if (name === "..") {
      segments.pop();
    } else {
      segments.push(name);
    }
  }
  return segments;
}

function hashFor(path) {
  return "#/" + path.map(encodeURIComponent).join("/");
}

function apiUrl(endpoint, path) {
  return `/api/${endpoint}?path=` + encodeURIComponent(dirKey(path));
}

function rawUrlFor(path) {
  return apiUrl("raw", path);
}

async function getJson(url) {
  const resp = await fetch(url);
  if (!resp.ok) {
    throw new Error(`${resp.status}: ${(await resp.text()).trim()}`);
  }
  return resp.json();
}

function dirKey(path) {
  return path.join("/");
}

function safeDecode(segment) {
  try {
    return decodeURIComponent(segment);
  } catch {
    return segment; // a stray "%" typed into the address bar
  }
}

// Entry predicates

function isDir(entry) {
  return (
    entry.type === "dir" ||
    (entry.type === "symlink" && entry.target_type === "dir" && !entry.blocked)
  );
}

function isOpenableFile(entry) {
  if (entry.blocked) return false;
  return (
    entry.type === "file" ||
    (entry.type === "symlink" && entry.target_type === "file")
  );
}

// Formatting

function formatSize(bytes) {
  const units = ["B", "KiB", "MiB", "GiB", "TiB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return unit ? `${value.toFixed(1)} ${units[unit]}` : `${bytes} B`;
}

function formatDate(date) {
  const pad = (n) => String(n).padStart(2, "0");
  return (
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ` +
    `${pad(date.getHours())}:${pad(date.getMinutes())}`
  );
}
