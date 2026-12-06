// Apply the saved theme before first paint (loaded synchronously in <head>).

"use strict";

try {
  const saved = localStorage.getItem("fsb-theme");
  if (["light", "dark", "system"].includes(saved)) {
    document.documentElement.dataset.theme = saved;
  }
} catch {
  // Storage unavailable: keep the default (system).
}
