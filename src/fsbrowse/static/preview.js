// What the column and tree views share: the split view's preview pane
// (holding the viewer from viewer.js), which side has the keys, maximize,
// the listing cache, and selecting by hash. The hash names the selected
// entry; each view decides which moves replace the history entry.
//
// File names are untrusted: they are inserted with textContent only.

"use strict";

const PREVIEW_DELAY = 120; // ms the selection must settle before a preview loads
const NAME_SORT = { key: "name", dir: 1 };

const pane = {
  listings: new Map(), // directory key -> entries, reused on cached routes
  entry: null, // the selected entry, from its folder's listing
  focus: "nav", // where the keys go: nav (columns or tree) or preview
  maximized: false, // the preview fills the view while it has the keys
};

// Entry points (called from app.js, columns.js, tree.js)

function initPane() {
  pane.maximized = readPref("maximize", ["0", "1"], "0") === "1"; // prefs.js
  el.preview.addEventListener("mousedown", () => setPaneFocus("preview"));
  el["toggle-max"].addEventListener("click", toggleMaximize);
  window.addEventListener("resize", () => {
    if (isSplitMode()) applyPaneLayout();
  });
}

// Start a split-view route: reuse the listings only on cached routes.
function beginSplit(mode, cached) {
  if (!cached) pane.listings.clear();
  setMode(mode);
}

// The viewer, after the selection has settled. The previous file stays
// shown, dimmed, meanwhile.
async function showPreview(entry, path, isCurrent, keepView) {
  el.preview.hidden = false;
  el["preview-status"].hidden = true;
  el.preview.classList.add("stale");
  applyPaneLayout();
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
  applyPaneLayout();
}

function showSplitError(path, err) {
  setMode(state.view);
  pane.entry = null;
  setPaneFocus("nav");
  clearColumns();
  clearTree();
  el.preview.hidden = false;
  el.preview.classList.remove("stale");
  el.viewer.hidden = true;
  el["preview-status"].hidden = false;
  el["preview-status"].textContent = `Cannot open /${path.join("/")} (${err.message})`;
}

function setPaneFocus(focus) {
  pane.focus = focus;
  el["split-view"].classList.toggle("preview-focus", focus === "preview");
  applyPaneLayout();
}

// Maximizing also gives the preview the keys, so it shows at once.
function toggleMaximize() {
  if (!pane.entry || isDir(pane.entry)) return; // no file selected
  pane.maximized = !pane.maximized;
  writePref("maximize", pane.maximized ? "1" : "0");
  setPaneFocus(pane.maximized ? "preview" : pane.focus);
}

// Hide the columns or tree while the maximized preview has the keys.
function applyPaneLayout() {
  el["toggle-max"].setAttribute("aria-pressed", String(pane.maximized));
  const full = pane.maximized && pane.focus === "preview" && !el.preview.hidden;
  el["split-view"].classList.toggle("maximized", full);
  if (!full && state.mode === "columns") fitColumns();
}

// Select an entry by changing the hash. replace: no new history entry,
// and the listings already fetched are reused.
function selectPath(path, { replace = false } = {}) {
  const hash = hashFor(path);
  if (replace) {
    history.replaceState(null, "", hash);
    route({ cached: true });
  } else {
    navigate(path);
  }
}

// Helpers

function isSplitMode() {
  return state.mode === "columns" || state.mode === "tree";
}

async function listing(path) {
  const key = dirKey(path);
  if (!pane.listings.has(key)) {
    const data = await getJson(apiUrl("list", path));
    pane.listings.set(key, data.entries);
  }
  return pane.listings.get(key);
}

// Hidden entries are left out unless shown, but the selection always shows.
function visibleEntries(entries, selectedName) {
  return entries.filter((e) => state.showHidden || !e.hidden || e.name === selectedName);
}

// Sorted as both views show them: folders first, then by name.
function sortedVisible(entries, selectedName) {
  return sortEntries(visibleEntries(entries, selectedName), NAME_SORT);
}

// A row's classes and link, shared by columns and tree. The href is for
// opening in a new tab; a plain click selects instead.
function makeEntryRow(entry, path) {
  const li = document.createElement("li");
  li.classList.add("type-" + entry.type);
  if (isDir(entry)) li.classList.add("is-dir");
  if (entry.hidden) li.classList.add("hidden");
  if (entry.collapsed) li.classList.add("stub");
  if (entry.blocked) li.classList.add("blocked");
  if (entry.exec) li.classList.add("exec");
  const a = document.createElement("a");
  a.href = hashFor(path);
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

// Rows in a page of a scrolling container, for PgUp and PgDn.
function pageRows(container, row) {
  if (!container || !row) return 1;
  return Math.max(1, Math.floor(container.clientHeight / row.offsetHeight) - 2);
}

// A plain left click, which the views take over from the link.
function isPlainClick(event) {
  return event.button === 0 && !event.metaKey && !event.ctrlKey && !event.shiftKey;
}
