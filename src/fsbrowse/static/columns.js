// Column view (Miller columns): one column per directory from the root down
// to the selection, then the selected folder's contents or, for a file, a
// preview pane holding the viewer (viewer.js). The hash names the selected
// entry: moving up and down replaces the history entry, moving between
// columns adds one.
//
// Only the deepest columns that fit are shown, leaving the preview most of
// the width (the breadcrumbs show the whole path). Maximized, the preview
// fills the view whenever it has the keys.
//
// File names are untrusted: they are inserted with textContent only.

"use strict";

const PREVIEW_DELAY = 120; // ms the selection must settle before a preview loads
const PREVIEW_SHARE = 0.6; // of the view's width, kept for the preview
const NAME_SORT = { key: "name", dir: 1 };

const columns = {
  listings: new Map(), // directory key -> entries, reused on up/down moves
  dirs: [], // rendered columns: { path, visible, selected }
  focus: "columns", // where the keys go: columns or preview
  maximized: false, // the preview fills the view while it has the keys
};

// Entry points (called from app.js)

function initColumns() {
  columns.maximized = readPref("maximize", ["0", "1"], "0") === "1"; // prefs.js
  el.columns.addEventListener("click", onColumnClick);
  el.columns.addEventListener("dblclick", onColumnDoubleClick);
  el.preview.addEventListener("mousedown", () => setColumnFocus("preview"));
  el["toggle-max"].addEventListener("click", toggleMaximize);
  window.addEventListener("resize", () => {
    if (state.mode === "columns") applyColumnLayout();
  });
}

// Show the columns for a selected path. isCurrent() turns false if the user
// has moved on meanwhile. Throws on a failed fetch; the caller reports it.
async function showColumns(path, isCurrent, { keepView = false, cached = false } = {}) {
  if (!cached) columns.listings.clear();
  setMode("columns");
  if (!path.length) {
    // Nothing selected: select the root's first entry, if any.
    const root = await listing([]);
    if (!isCurrent()) return;
    const first = sortEntries(visibleEntries(root, null), NAME_SORT)[0];
    if (first) {
      selectPath([first.name], { replace: true });
    } else {
      renderColumns(path, [root], undefined);
      hidePreview();
      setColumnFocus("columns");
    }
    return;
  }
  const lists = await Promise.all(path.map((_, i) => listing(path.slice(0, i))));
  if (!isCurrent()) return;
  const entry = lists[lists.length - 1].find((e) => e.name === path[path.length - 1]);
  if (!entry) throw new Error("404: not found");
  if (!keepView || isDir(entry)) setColumnFocus("columns");
  if (isDir(entry)) {
    // Show the selection at once; the folder's own column follows.
    const key = dirKey(path);
    renderColumns(path, lists, columns.listings.get(key) ?? null);
    hidePreview();
    if (!columns.listings.has(key)) {
      const child = await listing(path);
      if (!isCurrent()) return;
      renderColumns(path, lists, child);
    }
    return;
  }
  renderColumns(path, lists, undefined);
  await showPreview(entry, path, isCurrent, keepView);
}

function showColumnError(path, err) {
  setMode("columns");
  setColumnFocus("columns");
  columns.dirs = [];
  el.columns.replaceChildren();
  el.preview.hidden = false;
  el.preview.classList.remove("stale");
  el.viewer.hidden = true;
  el["preview-status"].hidden = false;
  el["preview-status"].textContent = `Cannot open /${path.join("/")} (${err.message})`;
}

// Keyboard actions (see COLUMN_ACTIONS in app.js)

function moveColumnSelection(delta) {
  const col = focusedColumn();
  if (col) selectColumnIndex(col.selected + delta);
}

function selectColumnIndex(index) {
  const col = focusedColumn();
  if (!col?.visible.length) return;
  const i = Math.min(Math.max(index, 0), col.visible.length - 1);
  if (i !== col.selected) {
    selectPath([...col.path, col.visible[i].name], { replace: true });
  }
}

function columnPageSize() {
  const index = state.path.length - 1;
  const column = el.columns.children[index];
  const row = column?.querySelector("li");
  if (!row) return 1;
  return Math.max(1, Math.floor(column.clientHeight / row.offsetHeight) - 2);
}

// Up a column: select the folder holding the selection.
function columnParent() {
  if (state.path.length > 1) selectPath(state.path.slice(0, -1));
}

// Into a folder (its last-selected entry, else its first), or into the
// preview for a file.
function columnOpen() {
  const col = focusedColumn();
  const entry = col?.visible[col.selected];
  if (!entry) return;
  if (!isDir(entry)) {
    setColumnFocus("preview");
    return;
  }
  const child = columns.dirs[state.path.length];
  if (!child?.visible.length) return;
  const remembered = state.lastSelected.get(dirKey(state.path));
  const name = child.visible.some((e) => e.name === remembered)
    ? remembered
    : child.visible[0].name;
  selectPath([...state.path, name]);
}

function setColumnFocus(focus) {
  columns.focus = focus;
  el["column-view"].classList.toggle("preview-focus", columns.focus === "preview");
  applyColumnLayout();
}

// Maximizing also gives the preview the keys, so it shows at once.
function toggleMaximize() {
  const col = focusedColumn();
  const entry = col?.visible[col.selected];
  if (!entry || isDir(entry)) return; // no file selected
  columns.maximized = !columns.maximized;
  writePref("maximize", columns.maximized ? "1" : "0");
  setColumnFocus(columns.maximized ? "preview" : columns.focus);
}

// Rendering

// lists: the listing of each directory on the path, root first. child: the
// selected folder's listing, null while it loads, undefined for a file.
function renderColumns(path, lists, child) {
  const scrolls = new Map(
    columns.dirs.map((col, i) => [dirKey(col.path), el.columns.children[i]?.scrollTop]),
  );
  columns.dirs = [];
  const nodes = lists.map((entries, i) => makeColumn(path.slice(0, i), entries, path[i]));
  if (child !== undefined) nodes.push(makeColumn(path, child, null));
  el.columns.replaceChildren(...nodes);
  nodes[path.length - 1]?.classList.add("focused");
  columns.dirs.forEach((col, i) => {
    if (col.selected >= 0) state.lastSelected.set(dirKey(col.path), col.visible[col.selected].name);
    nodes[i].scrollTop = scrolls.get(dirKey(col.path)) ?? 0;
    nodes[i].querySelector("li.selected")?.scrollIntoView({ block: "nearest" });
  });
  applyColumnLayout();
}

// Hide the columns when the maximized preview has the keys; otherwise show
// the deepest columns that fit beside the preview's share of the width
// (always the selection's column, and a selected folder's own).
function applyColumnLayout() {
  const previewShown = !el.preview.hidden;
  el["toggle-max"].setAttribute("aria-pressed", String(columns.maximized));
  el.columns.hidden = columns.maximized && columns.focus === "preview" && previewShown;
  if (el.columns.hidden) return;
  const nodes = [...el.columns.children];
  for (const node of nodes) node.hidden = false;
  const width = nodes[0]?.offsetWidth;
  if (!width) return;
  const room = el["column-view"].clientWidth * (previewShown ? 1 - PREVIEW_SHARE : 1);
  const least = Math.min(nodes.length, previewShown ? 1 : 2);
  const fit = Math.max(Math.floor(room / width), least);
  for (const node of nodes.slice(0, Math.max(nodes.length - fit, 0))) node.hidden = true;
  scrollColumnsToEnd();
}

// One column. entries is null while the listing loads.
function makeColumn(dirPath, entries, selectedName) {
  const ul = document.createElement("ul");
  ul.className = "column";
  const visible = entries ? sortEntries(visibleEntries(entries, selectedName), NAME_SORT) : [];
  const selected = visible.findIndex((e) => e.name === selectedName);
  columns.dirs.push({ path: dirPath, visible, selected });
  visible.forEach((entry, i) => {
    const li = makeColumnRow(entry, dirPath);
    li.dataset.index = i;
    if (i === selected) li.classList.add("selected");
    ul.append(li);
  });
  const notes = [];
  if (entries === null) {
    notes.push("Loading…");
  } else {
    const hidden = entries.filter((e) => e.hidden).length;
    if (!entries.length) notes.push("Empty folder.");
    else if (!visible.length) notes.push("No visible entries.");
    if (hidden && !state.showHidden) notes.push(`${hidden} hidden (press .)`);
  }
  for (const text of notes) {
    const li = document.createElement("li");
    li.className = "note";
    li.textContent = text;
    ul.append(li);
  }
  return ul;
}

function makeColumnRow(entry, dirPath) {
  const li = document.createElement("li");
  li.classList.add("type-" + entry.type);
  if (isDir(entry)) li.classList.add("is-dir");
  if (entry.hidden) li.classList.add("hidden");
  if (entry.collapsed) li.classList.add("stub");
  if (entry.blocked) li.classList.add("blocked");
  if (entry.exec) li.classList.add("exec");
  const a = document.createElement("a");
  a.href = hashFor([...dirPath, entry.name]);
  const name = document.createElement("span");
  name.className = "label";
  name.textContent = entry.name;
  a.append(name);
  const tips = [];
  if (entry.type === "symlink") tips.push("→ " + (entry.target ?? "?"));
  if (entry.hidden) tips.push(HIDDEN_LABELS[entry.hidden] || "hidden");
  if (entry.collapsed) tips.push("stub");
  if (tips.length) a.title = tips.join("\n");
  li.append(a);
  return li;
}

// The viewer, after the selection has settled. The previous file stays
// shown, dimmed, meanwhile.
async function showPreview(entry, path, isCurrent, keepView) {
  el.preview.hidden = false;
  el["preview-status"].hidden = true;
  el.preview.classList.add("stale");
  applyColumnLayout();
  const scroll = el.preview.scrollTop;
  await new Promise((resolve) => setTimeout(resolve, PREVIEW_DELAY));
  if (!isCurrent()) return;
  const full = isOpenableFile(entry) ? await getJson(apiUrl("stat", path)) : entry;
  if (!isCurrent()) return;
  await showFile(full, path, isCurrent, { keepMode: keepView });
  if (!isCurrent()) return;
  el.viewer.hidden = false;
  el.preview.classList.remove("stale");
  el.preview.scrollTop = keepView ? scroll : 0;
}

function hidePreview() {
  el.preview.hidden = true;
  el.viewer.hidden = true;
  applyColumnLayout();
}

// Event handlers

// A click selects (a row in another column is a move between columns);
// the href stays for opening in a new tab.
function onColumnClick(event) {
  const li = event.target.closest("li[data-index]");
  if (!li || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey) return;
  event.preventDefault();
  const colIndex = Array.prototype.indexOf.call(el.columns.children, li.parentElement);
  const col = columns.dirs[colIndex];
  const entry = col?.visible[Number(li.dataset.index)];
  if (!entry) return;
  setColumnFocus("columns");
  const path = [...col.path, entry.name];
  if (dirKey(path) === dirKey(state.path)) return; // already selected
  selectPath(path, { replace: colIndex === state.path.length - 1 });
}

function onColumnDoubleClick(event) {
  const li = event.target.closest("li[data-index]");
  if (li && !li.classList.contains("is-dir")) setColumnFocus("preview");
}

// Helpers

function selectPath(path, { replace = false } = {}) {
  const hash = hashFor(path);
  if (replace) {
    history.replaceState(null, "", hash);
    route({ cached: true });
  } else {
    navigate(path);
  }
}

// Keep the selection's column and the preview in sight.
function scrollColumnsToEnd() {
  const view = el["column-view"];
  view.scrollLeft = view.scrollWidth;
}

function focusedColumn() {
  return columns.dirs[state.path.length - 1];
}

async function listing(path) {
  const key = dirKey(path);
  if (!columns.listings.has(key)) {
    const data = await getJson(apiUrl("list", path));
    columns.listings.set(key, data.entries);
  }
  return columns.listings.get(key);
}

// Hidden entries are left out unless shown, but the selection always shows.
function visibleEntries(entries, selectedName) {
  return entries.filter((e) => state.showHidden || !e.hidden || e.name === selectedName);
}
