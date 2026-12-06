// Key help: a dialog listing the keymap (KEYMAP in app.js, from keymap.py
// and the user's keys.toml), each key shown as labelled on the user's own
// layout where the browser can tell (navigator.keyboard.getLayoutMap,
// Chromium only). Esc, Q, or a help key (?) closes it.

"use strict";

// Display order and descriptions of the keymap's actions.
const ACTION_HELP = [
  ["up", "Move selection up; scroll up in a viewer"],
  ["down", "Move selection down; scroll down in a viewer"],
  ["first", "First entry; top of a file"],
  ["last", "Last entry; end of a file"],
  ["pageUp", "Page up"],
  ["pageDown", "Page down"],
  ["open", "Open folder or file; next column; open or enter a tree folder; into the preview"],
  ["parent", "Go to parent; previous column; close a tree folder; back from a viewer"],
  ["close", "Close viewer; back from the preview; clear the filter"],
  ["filter", "Filter by name (Enter keeps it, Esc clears it)"],
  ["toggleHidden", "Show or hide hidden entries (dot, rule, gitignored)"],
  ["reload", "Reload from disk"],
  ["maximize", "Maximize the column or tree view's preview (toggle)"],
  ["copyPath", "Copy the selection's absolute path"],
  ["viewList", "List view"],
  ["viewColumns", "Column view"],
  ["viewTree", "Tree view"],
  ["help", "Show this help"],
];

// Labels for non-character keys, matched by KeyboardEvent.code or .key.
const KEY_LABELS = {
  ArrowUp: "↑",
  ArrowDown: "↓",
  ArrowLeft: "←",
  ArrowRight: "→",
  Backspace: "Backspace",
  Enter: "Enter",
  NumpadEnter: "Enter (keypad)",
  Escape: "Esc",
  Home: "Home",
  End: "End",
  PageUp: "PgUp",
  PageDown: "PgDn",
};

let layoutMap = null; // KeyboardEvent.code -> character on this layout

// Entry points (called from app.js)

function initHelp() {
  el["help-button"].addEventListener("click", openHelp);
  el["help-close"].addEventListener("click", () => el.help.close());
  // A click on the backdrop lands on the dialog itself.
  el.help.addEventListener("click", (event) => {
    if (event.target === el.help) el.help.close();
  });
  el.help.addEventListener("keydown", onHelpKey);
  navigator.keyboard?.getLayoutMap?.().then(
    (map) => { layoutMap = map; },
    () => {}, // not allowed here: keep the default labels
  );
}

function openHelp() {
  if (el.help.open) return;
  el["help-keys"].replaceChildren(...ACTION_HELP.map(makeHelpRow));
  el.help.showModal();
}

// Rendering

function makeHelpRow([action, text]) {
  const tr = document.createElement("tr");
  const keys = document.createElement("td");
  keys.className = "keys";
  for (const binding of KEYMAP.filter((b) => b.action === action)) {
    const kbd = document.createElement("kbd");
    kbd.textContent = keyLabel(binding);
    if (binding.code) kbd.title = "Positional: this key's place on the keyboard";
    keys.append(kbd, " ");
  }
  const what = document.createElement("td");
  what.textContent = text;
  tr.append(keys, what);
  return tr;
}

// Event handlers

// Esc closes a modal dialog by itself; Q and the help keys close this one too.
function onHelpKey(event) {
  if (event.ctrlKey || event.metaKey || event.altKey) return;
  const isHelpKey = KEYMAP.some(
    (b) => b.action === "help" && (b.code === event.code || b.key === event.key),
  );
  if (event.key === "q" || event.key === "Q" || isHelpKey) {
    event.preventDefault();
    event.stopPropagation(); // else app.js sees the help key and reopens it
    el.help.close();
  }
}

// Helpers

function keyLabel(binding) {
  if (binding.key) return KEY_LABELS[binding.key] ?? binding.key;
  const label = KEY_LABELS[binding.code];
  if (label) return label;
  const char = layoutMap?.get(binding.code);
  if (char) return char.toUpperCase();
  return binding.code.replace(/^(Key|Digit)/, ""); // QWERTY's label
}
