// Column view (Miller columns): one column per directory from the root down
// to the selection, then the selected folder's contents or, for a file, the
// preview pane (preview.js). Moving up and down replaces the history entry;
// moving between columns adds one.
//
// Only the deepest columns that fit are shown, leaving the preview most of
// the width (the breadcrumbs show the whole path).
//
// File names are untrusted: they are inserted with textContent only.

"use strict";

const PREVIEW_SHARE = 0.6; // of the view's width, kept for the preview

const columns = {
  dirs: [], // rendered columns: { path, visible, selected }
};

// Entry points (called from app.js and preview.js)

function initColumns() {
  el.columns.addEventListener("click", onColumnClick);
  el.columns.addEventListener("dblclick", onColumnDoubleClick);
}

// Show the columns for a selected path. isCurrent() turns false if the user
// has moved on meanwhile. Throws on a failed fetch; the caller reports it.
async function showColumns(path, isCurrent, { keepView = false, cached = false } = {}) {
  beginSplit("columns", cached);
  if (!path.length) {
    // Nothing selected: select the root's first entry, if any.
    const root = await listing([]);
    if (!isCurrent()) return;
    const first = sortedVisible(root, null)[0];
    if (first) {
      selectPath([first.name], { replace: true });
    } else {
      pane.entry = null;
      renderColumns(path, [root], undefined);
      hidePreview();
      setPaneFocus("nav");
    }
    return;
  }
  const lists = await Promise.all(path.map((_, i) => listing(path.slice(0, i))));
  if (!isCurrent()) return;
  const entry = lists[lists.length - 1].find((e) => e.name === path[path.length - 1]);
  if (!entry) throw new Error("404: not found");
  pane.entry = entry;
  if (!keepView || isDir(entry)) setPaneFocus("nav");
  if (isDir(entry)) {
    // Show the selection at once; the folder's own column follows.
    const key = dirKey(path);
    renderColumns(path, lists, pane.listings.get(key) ?? null);
    hidePreview();
    if (!pane.listings.has(key)) {
      const child = await listing(path);
      if (!isCurrent()) return;
      renderColumns(path, lists, child);
    }
    return;
  }
  renderColumns(path, lists, undefined);
  await showPreview(entry, path, isCurrent, keepView);
}

function clearColumns() {
  columns.dirs = [];
  el.columns.replaceChildren();
}

// Show the deepest columns that fit beside the preview's share of the
// width (always the selection's column, and a selected folder's own).
function fitColumns() {
  const previewShown = !el.preview.hidden;
  const nodes = [...el.columns.children];
  for (const node of nodes) node.hidden = false;
  const width = nodes[0]?.offsetWidth;
  if (!width) return;
  const room = el["split-view"].clientWidth * (previewShown ? 1 - PREVIEW_SHARE : 1);
  const least = Math.min(nodes.length, previewShown ? 1 : 2);
  const fit = Math.max(Math.floor(room / width), least);
  for (const node of nodes.slice(0, Math.max(nodes.length - fit, 0))) node.hidden = true;
  const view = el["split-view"];
  view.scrollLeft = view.scrollWidth; // a very narrow window still scrolls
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
  const column = el.columns.children[state.path.length - 1];
  return pageRows(column, column?.querySelector("li"));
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
    setPaneFocus("preview");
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

// Rendering

// lists: the listing of each directory on the path, root first. child: the
// selected folder's listing, null while it loads, undefined for a file.
function renderColumns(path, lists, child) {
  const scrolls = new Map(
    columns.dirs.map((col, i) => [dirKey(col.path), el.columns.children[i]?.scrollTop]),
  );
  columns.dirs = [];
  const text = activeFilter(); // app.js; for the selection's column only
  const nodes = lists.map((entries, i) =>
    makeColumn(path.slice(0, i), entries, path[i], i === path.length - 1 ? text : ""),
  );
  if (child !== undefined) nodes.push(makeColumn(path, child, null, ""));
  el.columns.replaceChildren(...nodes);
  nodes[path.length - 1]?.classList.add("focused");
  columns.dirs.forEach((col, i) => {
    if (col.selected >= 0) state.lastSelected.set(dirKey(col.path), col.visible[col.selected].name);
    nodes[i].scrollTop = scrolls.get(dirKey(col.path)) ?? 0;
    nodes[i].querySelector("li.selected")?.scrollIntoView({ block: "nearest" });
  });
  applyPaneLayout();
}

// One column. entries is null while the listing loads. text: the filter,
// lowercased; the selection shows even if it does not match.
function makeColumn(dirPath, entries, selectedName, text) {
  const ul = document.createElement("ul");
  ul.className = "column";
  const visible = (entries ? sortedVisible(entries, selectedName) : []).filter(
    (e) => matchesFilter(e.name, text) || e.name === selectedName,
  );
  const selected = visible.findIndex((e) => e.name === selectedName);
  columns.dirs.push({ path: dirPath, visible, selected });
  visible.forEach((entry, i) => {
    const li = makeEntryRow(entry, [...dirPath, entry.name]);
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
    else if (text && !visible.some((e) => matchesFilter(e.name, text))) {
      notes.push("No matches.");
    } else if (!visible.length) notes.push("No visible entries.");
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

// Event handlers

// A click selects (a row in another column is a move between columns).
function onColumnClick(event) {
  const li = event.target.closest("li[data-index]");
  if (!li || !isPlainClick(event)) return;
  event.preventDefault();
  const colIndex = Array.prototype.indexOf.call(el.columns.children, li.parentElement);
  const col = columns.dirs[colIndex];
  const entry = col?.visible[Number(li.dataset.index)];
  if (!entry) return;
  setPaneFocus("nav");
  const path = [...col.path, entry.name];
  if (dirKey(path) === dirKey(state.path)) return; // already selected
  selectPath(path, { replace: colIndex === state.path.length - 1 });
}

function onColumnDoubleClick(event) {
  const li = event.target.closest("li[data-index]");
  if (li && !li.classList.contains("is-dir")) setPaneFocus("preview");
}

// Filter (see applyFilter in app.js)

// The first entry of the selection's column matching the filter text.
function firstColumnMatch(text) {
  const dir = state.path.slice(0, -1);
  const entries = pane.listings.get(dirKey(dir)) ?? [];
  const first = sortedVisible(entries, null).find((e) => matchesFilter(e.name, text));
  return first && [...dir, first.name];
}

// Helpers

function focusedColumn() {
  return columns.dirs[state.path.length - 1];
}
