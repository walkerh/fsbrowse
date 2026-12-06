// Tree view: an outline from the root beside the preview pane (preview.js).
// Folders load when opened. Nothing opens by itself except the folders
// holding the selection, so a stub opens only when asked. W/S move by rows
// and replace the history entry; A/D move between levels and add one.
// Opening and closing folders leaves history alone.
//
// File names are untrusted: they are inserted with textContent only.

"use strict";

const tree = {
  expanded: new Set([""]), // keys of open folders ("" is the root, always open)
  rows: [], // rendered rows: { entry, path, depth, open }
  selected: -1, // index into rows
  hiddenCount: 0, // hidden entries left out of the rendered rows
  notice: "", // a folder that failed to open, shown once
};

// Entry points (called from app.js and preview.js)

function initTree() {
  el.tree.addEventListener("click", onTreeClick);
  el.tree.addEventListener("dblclick", onTreeDoubleClick);
}

// Show the tree with a path selected. isCurrent() turns false if the user
// has moved on meanwhile. Throws on a failed fetch; the caller reports it.
async function showTree(path, isCurrent, { keepView = false, cached = false } = {}) {
  beginSplit("tree", cached);
  // Open the selection's folders: an explicit navigation, even into a stub.
  path.forEach((_, i) => tree.expanded.add(dirKey(path.slice(0, i))));
  await loadOpenFolders(path);
  if (!isCurrent()) return;
  if (!path.length) {
    // Nothing selected: select the first entry, if any.
    const first = sortedVisible(pane.listings.get(""), null)[0];
    if (first) {
      selectPath([first.name], { replace: true });
    } else {
      pane.entry = null;
      renderTree(path);
      hidePreview();
      setPaneFocus("nav");
    }
    return;
  }
  const siblings = pane.listings.get(dirKey(path.slice(0, -1)));
  const entry = siblings.find((e) => e.name === path[path.length - 1]);
  if (!entry) throw new Error("404: not found");
  pane.entry = entry;
  if (!keepView || isDir(entry)) setPaneFocus("nav");
  renderTree(path);
  if (isDir(entry)) {
    hidePreview();
    return;
  }
  await showPreview(entry, path, isCurrent, keepView);
}

function clearTree() {
  tree.rows = [];
  tree.selected = -1;
  el.tree.replaceChildren();
}

// Keyboard actions (see TREE_ACTIONS in app.js)

function moveTreeSelection(delta) {
  selectTreeIndex(tree.selected + delta);
}

function selectTreeIndex(index) {
  if (!tree.rows.length) return;
  const i = Math.min(Math.max(index, 0), tree.rows.length - 1);
  if (i !== tree.selected) selectPath(tree.rows[i].path, { replace: true });
}

function treePageSize() {
  return pageRows(el.tree, el.tree.querySelector("li"));
}

// D, →, Enter: open a closed folder, else step into it; for a file, give
// the preview the keys.
function treeOpen() {
  const row = tree.rows[tree.selected];
  if (!row) return;
  if (!isDir(row.entry)) {
    setPaneFocus("preview");
  } else if (!row.open) {
    setFolderOpen(row.path, true);
  } else {
    const child = tree.rows[tree.selected + 1];
    if (child?.depth > row.depth) selectPath(child.path);
  }
}

// A, ←, Backspace: close an open folder, else select the folder holding
// the selection.
function treeParent() {
  const row = tree.rows[tree.selected];
  if (!row) return;
  if (row.open) {
    setFolderOpen(row.path, false);
  } else if (row.path.length > 1) {
    selectPath(row.path.slice(0, -1));
  }
}

// Closing a folder keeps its subfolders' state for when it reopens. If the
// selection was inside, the folder itself becomes the selection.
function setFolderOpen(path, open) {
  const key = dirKey(path);
  if (open) {
    tree.expanded.add(key);
  } else {
    tree.expanded.delete(key);
    if (isInside(state.path, path)) {
      selectPath(path);
      return;
    }
  }
  route({ keepView: true, cached: true });
}

// Loading

// Fetch the open folders that are showing, level by level. A failure on
// the selection's own path is the route's error; elsewhere the folder just
// closes, with a notice.
async function loadOpenFolders(path) {
  const onPath = new Set(path.map((_, i) => dirKey(path.slice(0, i))));
  let level = [[]];
  while (level.length) {
    const results = await Promise.allSettled(level.map(listing));
    const next = [];
    results.forEach((result, i) => {
      const dir = level[i];
      const key = dirKey(dir);
      if (result.status === "rejected") {
        if (onPath.has(key)) throw result.reason;
        tree.expanded.delete(key);
        tree.notice = `Cannot open /${key} (${result.reason.message})`;
        return;
      }
      for (const entry of result.value) {
        const child = [...dir, entry.name];
        const childKey = dirKey(child);
        const shown = state.showHidden || !entry.hidden || onPath.has(childKey) ||
          childKey === dirKey(path);
        if (isDir(entry) && shown && tree.expanded.has(childKey)) next.push(child);
      }
    });
    level = next;
  }
}

// Rendering

function renderTree(path) {
  tree.hiddenCount = 0;
  tree.rows = treeRows([], path, activeFilter()); // app.js
  const key = dirKey(path);
  tree.selected = tree.rows.findIndex((row) => dirKey(row.path) === key);
  const items = tree.rows.map(makeTreeRow);
  const selected = items[tree.selected];
  if (selected) {
    selected.classList.add("selected");
    selected.setAttribute("aria-selected", "true");
    state.lastSelected.set(dirKey(path.slice(0, -1)), path[path.length - 1]);
  }
  const scroll = el.tree.scrollTop;
  el.tree.replaceChildren(...items, ...treeNotes());
  el.tree.scrollTop = scroll;
  selected?.scrollIntoView({ block: "nearest" });
  applyPaneLayout();
}

// Rows for a folder's entries, depth first through the open folders. The
// selection and the folders holding it show even when hidden or not
// matching the filter (text, lowercased); otherwise, with a filter, a row
// shows if its name matches or a row inside it shows.
function treeRows(dir, path, text) {
  const entries = pane.listings.get(dirKey(dir));
  if (!entries) return [];
  const depth = dir.length;
  const onPath = path.length > depth && dir.every((name, i) => name === path[i]);
  const visible = sortedVisible(entries, onPath ? path[depth] : null);
  tree.hiddenCount += entries.length - visible.length;
  const rows = [];
  for (const entry of visible) {
    const child = [...dir, entry.name];
    const key = dirKey(child);
    const open = isDir(entry) && tree.expanded.has(key) && pane.listings.has(key);
    const inner = open ? treeRows(child, path, text) : [];
    const holdsSelection = onPath && entry.name === path[depth];
    if (matchesFilter(entry.name, text) || inner.length || holdsSelection) {
      rows.push({ entry, path: child, depth, open }, ...inner);
    }
  }
  return rows;
}

function makeTreeRow(row, index) {
  const li = makeEntryRow(row.entry, row.path);
  li.dataset.index = index;
  li.setAttribute("role", "treeitem");
  li.setAttribute("aria-level", String(row.depth + 1));
  li.style.setProperty("--depth", String(row.depth));
  const twisty = document.createElement("span");
  twisty.className = "twisty";
  if (isDir(row.entry)) {
    twisty.textContent = row.open ? "▾" : "▸";
    li.setAttribute("aria-expanded", String(row.open));
  }
  li.firstChild.prepend(twisty);
  return li;
}

function treeNotes() {
  const notes = [];
  if (tree.notice) notes.push(tree.notice);
  tree.notice = "";
  const text = state.filter.text.toLowerCase();
  if (text && !tree.rows.some((row) => matchesFilter(row.entry.name, text))) {
    notes.push("No matches in open folders.");
  } else if (!tree.rows.length && !tree.hiddenCount) {
    notes.push("Empty folder.");
  }
  if (tree.hiddenCount) {
    const noun = tree.hiddenCount === 1 ? "entry" : "entries";
    notes.push(`${tree.hiddenCount} hidden ${noun} in open folders (press .)`);
  }
  return notes.map((text) => {
    const li = document.createElement("li");
    li.className = "note";
    li.textContent = text;
    return li;
  });
}

// Event handlers

// A click on the arrow opens or closes the folder; elsewhere on the row it
// selects (a row at another level is a move between levels).
function onTreeClick(event) {
  const li = event.target.closest("li[data-index]");
  if (!li || !isPlainClick(event)) return;
  event.preventDefault();
  const row = tree.rows[Number(li.dataset.index)];
  if (!row) return;
  setPaneFocus("nav");
  if (event.target.closest(".twisty") && isDir(row.entry)) {
    setFolderOpen(row.path, !row.open);
    return;
  }
  if (dirKey(row.path) === dirKey(state.path)) return; // already selected
  const sameFolder = dirKey(row.path.slice(0, -1)) === dirKey(state.path.slice(0, -1));
  selectPath(row.path, { replace: sameFolder });
}

// Double-click opens or closes a folder, or gives a file's preview the keys.
function onTreeDoubleClick(event) {
  const li = event.target.closest("li[data-index]");
  if (!li || event.target.closest(".twisty")) return;
  const row = tree.rows[Number(li.dataset.index)];
  if (!row) return;
  if (isDir(row.entry)) {
    setFolderOpen(row.path, !row.open);
  } else {
    setPaneFocus("preview");
  }
}

// Filter (see applyFilter in app.js)

// The first row shown whose own name matches the filter text.
function firstTreeMatch(text) {
  return tree.rows.find((row) => matchesFilter(row.entry.name, text))?.path;
}

// Helpers

// Whether path lies strictly inside the folder dir.
function isInside(path, dir) {
  return path.length > dir.length && dir.every((name, i) => name === path[i]);
}
