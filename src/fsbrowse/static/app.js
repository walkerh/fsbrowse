// fsb single-page app: list view, breadcrumbs, #/path routing, keyboard.
//
// File names are untrusted: they are inserted with textContent only.

"use strict";

// Bindings match KeyboardEvent.code (positional: the key's place on the
// keyboard, whatever the layout) or KeyboardEvent.key (mnemonic: the
// character typed). Milestone 6 moves this into a user-configurable keymap.
const KEYMAP = [
  { code: "KeyW", action: "up" },
  { code: "ArrowUp", action: "up" },
  { code: "KeyS", action: "down" },
  { code: "ArrowDown", action: "down" },
  { code: "KeyA", action: "parent" },
  { code: "ArrowLeft", action: "parent" },
  { code: "Backspace", action: "parent" },
  { code: "KeyD", action: "open" },
  { code: "ArrowRight", action: "open" },
  { code: "Enter", action: "open" },
  { code: "NumpadEnter", action: "open" },
  { code: "Home", action: "first" },
  { code: "End", action: "last" },
  { code: "PageUp", action: "pageUp" },
  { code: "PageDown", action: "pageDown" },
  { key: ".", action: "toggleHidden" },
  { key: "r", action: "reload" },
];

const ACTIONS = {
  up: () => moveSelection(-1),
  down: () => moveSelection(1),
  first: () => selectIndex(0),
  last: () => selectIndex(state.visible.length - 1),
  pageUp: () => moveSelection(-pageSize()),
  pageDown: () => moveSelection(pageSize()),
  parent: goParent,
  open: () => openEntry(state.visible[state.selected]),
  toggleHidden: () => setShowHidden(!state.showHidden),
  reload: () => load(state.path, selectedName()),
};

const HIDDEN_LABELS = {
  rule: "hidden by rule",
  gitignore: "gitignored",
  dot: "dot-file",
};

const collator = new Intl.Collator(undefined, {
  numeric: true,
  sensitivity: "base",
});

const state = {
  path: [], // segments of the current directory, decoded
  entries: [], // everything /api/list returned
  visible: [], // entries shown, in display order
  selected: 0, // index into visible
  showHidden: false,
  sort: { key: "name", dir: 1 },
  lastSelected: new Map(), // directory key -> name selected there
  loadSeq: 0, // ignores responses to superseded requests
};

const el = {};

main();

// Entry point

function main() {
  for (const id of ["crumbs", "show-hidden", "theme", "listing", "status"]) {
    el[id] = document.getElementById(id);
  }
  el.tbody = el.listing.tBodies[0];
  initTheme();
  initShowHidden();
  for (const th of el.listing.tHead.rows[0].cells) {
    th.addEventListener("click", () => setSort(th.dataset.key));
  }
  el.tbody.addEventListener("click", onRowClick);
  el.tbody.addEventListener("dblclick", onRowDoubleClick);
  document.addEventListener("keydown", onKeyDown);
  window.addEventListener("hashchange", route);
  route();
}

// Routing

function route() {
  const path = parseHash(location.hash);
  const from = state.path;
  // Coming back up from a child: select the directory we left.
  const isParent =
    from.length === path.length + 1 && path.every((s, i) => s === from[i]);
  load(path, isParent ? from[from.length - 1] : undefined);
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
  if (!entry) return;
  if (isDir(entry)) {
    navigate([...state.path, entry.name]);
  } else if (isOpenableFile(entry)) {
    window.open(rawUrl(entry), "_blank", "noopener");
  }
}

// Loading and rendering

async function load(path, selectName) {
  const seq = ++state.loadSeq;
  if (state.path.length || state.entries.length) {
    state.lastSelected.set(dirKey(state.path), selectedName());
  }
  state.path = path;
  renderCrumbs();
  document.title = "fsb: /" + path.join("/");
  let data;
  try {
    const resp = await fetch("/api/list?path=" + encodeURIComponent(dirKey(path)));
    if (!resp.ok) {
      throw new Error(`${resp.status}: ${(await resp.text()).trim()}`);
    }
    data = await resp.json();
  } catch (err) {
    if (seq !== state.loadSeq) return;
    state.entries = [];
    renderListing();
    el.status.textContent = "Cannot list this directory (" + err.message + ")";
    el.status.classList.add("error");
    return;
  }
  if (seq !== state.loadSeq) return;
  state.entries = data.entries;
  renderListing(selectName ?? state.lastSelected.get(dirKey(path)));
}

function renderListing(selectName) {
  state.visible = sortEntries(
    state.entries.filter((e) => state.showHidden || !e.hidden),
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
  tr.append(nameCell(entry), sizeCell(entry), mtimeCell(entry));
  return tr;
}

function nameCell(entry) {
  const td = document.createElement("td");
  td.className = "name";
  const label = entry.name + (isDir(entry) ? "/" : "");
  let link;
  if (isDir(entry)) {
    link = document.createElement("a");
    link.href = hashFor([...state.path, entry.name]);
  } else if (isOpenableFile(entry)) {
    link = document.createElement("a");
    link.href = rawUrl(entry);
    link.target = "_blank";
    link.rel = "noopener noreferrer";
  } else {
    link = document.createElement("span");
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
  const pane = el.listing.parentElement;
  if (!row) return 1;
  return Math.max(1, Math.floor(pane.clientHeight / row.offsetHeight) - 2);
}

// Event handlers

function onKeyDown(event) {
  if (event.ctrlKey || event.metaKey || event.altKey) return;
  if (event.target.closest?.(
    "input:not([type=checkbox]), select, textarea, [contenteditable]",
  )) {
    return;
  }
  const binding = KEYMAP.find(
    (b) => (b.code && b.code === event.code) || (b.key && b.key === event.key),
  );
  if (!binding) return;
  event.preventDefault();
  ACTIONS[binding.action]();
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

// Settings

function initTheme() {
  el.theme.value = document.documentElement.dataset.theme;
  el.theme.addEventListener("change", () => {
    document.documentElement.dataset.theme = el.theme.value;
    try {
      localStorage.setItem("fsb-theme", el.theme.value);
    } catch {
      // Storage unavailable: the choice lasts for this page only.
    }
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
  renderListing(name);
}

function setSort(key) {
  const name = selectedName();
  const { sort } = state;
  sort.dir = sort.key === key ? -sort.dir : 1;
  sort.key = key;
  renderListing(name);
}

// Sorting

function sortEntries(entries) {
  const { key, dir } = state.sort;
  return entries.slice().sort((a, b) => {
    const folders = Number(isDir(b)) - Number(isDir(a));
    if (folders) return folders; // folders first, whatever the order
    let cmp = 0;
    if (key === "size" && !isDir(a)) cmp = a.size - b.size;
    if (key === "mtime") cmp = a.mtime - b.mtime;
    return dir * (cmp || collator.compare(a.name, b.name));
  });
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

function rawUrl(entry) {
  return "/api/raw?path=" + encodeURIComponent(dirKey([...state.path, entry.name]));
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
