// Placeholder: list the directory named in the URL hash (#/path/to/dir).
// Replaced by the real single-page app in milestone 2.

"use strict";

async function show() {
  const rel = decodeURIComponent(location.hash.replace(/^#\/?/, ""));
  document.getElementById("path").textContent = "/" + rel;
  const list = document.getElementById("entries");
  list.replaceChildren();
  const resp = await fetch("/api/list?path=" + encodeURIComponent(rel));
  if (!resp.ok) {
    list.textContent = await resp.text();
    return;
  }
  const data = await resp.json();
  for (const e of data.entries) {
    if (e.hidden) continue;
    const item = document.createElement("li");
    const child = rel ? rel + "/" + e.name : e.name;
    const isDir = e.type === "dir" || e.target_type === "dir";
    const link = document.createElement("a");
    link.textContent = e.name + (isDir ? "/" : "");
    link.href = isDir
      ? "#/" + child
      : "/api/raw?path=" + encodeURIComponent(child);
    item.append(link);
    list.append(item);
  }
}

window.addEventListener("hashchange", show);
show();
