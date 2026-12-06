// File viewers: source (highlight.js), Markdown (markdown-it), images, and
// a metadata panel for everything else.
//
// File content is untrusted. It reaches the DOM only as textContent or as
// HTML produced by highlight.js and markdown-it, which escape their input
// (markdown-it runs with html: false). Every link and image URL in rendered
// Markdown is rewritten here: http, https, and mailto open in a new tab,
// relative paths resolve within the root, and anything else is dropped.

"use strict";

const IMAGE_EXTS = new Set([
  ".apng", ".avif", ".bmp", ".gif", ".ico", ".jpeg", ".jpg", ".png", ".webp",
]);
const EXTERNAL_SCHEMES = ["http", "https", "mailto"];
// Opened as a page in its own tab (sandboxed, no script; see server.py).
const PAGE_EXTS = new Set([".htm", ".html", ".xhtml"]);
// Highlighting a few MB of text locks up the page; past this, show plain.
const HIGHLIGHT_LIMIT = 1_000_000; // characters

const viewer = {
  entry: null, // /api/stat result for the file shown
  path: [], // its segments
  kind: "", // source, markdown, image, or meta
  text: "",
  shown: 0, // bytes fetched
  size: 0, // bytes in the file
  truncated: false,
  full: false, // fetched with no byte cap
  source: false, // Markdown shown as source
  wrap: false,
};
const vel = {};
let markdown = null; // markdown-it instance, made on first use

// Entry points (called from app.js)

function initViewer() {
  for (const id of [
    "viewer", "viewer-info", "viewer-body", "toggle-wrap", "toggle-source",
    "open-page", "open-raw", "download", "notice", "notice-text", "load-all",
  ]) {
    vel[id] = document.getElementById(id);
  }
  viewer.wrap = readPref("wrap", ["0", "1"], "0") === "1";
  vel["toggle-wrap"].addEventListener("click", toggleWrap);
  vel["toggle-source"].addEventListener("click", toggleSource);
  vel["load-all"].addEventListener("click", loadAll);
  vel["viewer-body"].addEventListener("click", onBodyClick);
}

// Show a file. isCurrent() turns false if the user has moved on meanwhile.
// Throws on a failed fetch; the caller reports it.
async function showFile(entry, path, isCurrent, { keepMode = false } = {}) {
  const samePath = dirKey(path) === dirKey(viewer.path);
  viewer.entry = entry;
  viewer.path = path;
  viewer.kind = fileKind(entry);
  if (!(keepMode && samePath)) {
    viewer.full = false;
    viewer.source = false;
  }
  let text = { text: "", shown: 0, size: entry.size, truncated: false };
  if (viewer.kind === "source" || viewer.kind === "markdown") {
    text = await fetchText(path, viewer.full);
    if (!isCurrent()) return;
  }
  Object.assign(viewer, text);
  renderViewer();
}

function toggleWrap() {
  viewer.wrap = !viewer.wrap;
  writePref("wrap", viewer.wrap ? "1" : "0");
  vel["toggle-wrap"].setAttribute("aria-pressed", String(viewer.wrap));
  vel["viewer-body"].querySelector(".code")?.classList.toggle("wrap", viewer.wrap);
}

function toggleSource() {
  if (viewer.kind !== "markdown") return;
  viewer.source = !viewer.source;
  renderViewer();
}

// Rendering

function renderViewer() {
  const { entry, kind } = viewer;
  const isText = kind === "source" || kind === "markdown";
  const showingCode = kind === "source" || (kind === "markdown" && viewer.source);
  vel["toggle-wrap"].hidden = !showingCode;
  vel["toggle-wrap"].setAttribute("aria-pressed", String(viewer.wrap));
  vel["toggle-source"].hidden = kind !== "markdown";
  vel["toggle-source"].setAttribute("aria-pressed", String(viewer.source));
  const openable = kind !== "meta" || isOpenableFile(entry);
  vel["open-page"].hidden = kind !== "source" || !PAGE_EXTS.has(entry.ext);
  vel["open-page"].href = apiUrl("page", viewer.path);
  vel["open-raw"].hidden = kind === "meta";
  vel["open-raw"].href = rawUrlFor(viewer.path);
  vel.download.hidden = !openable;
  vel.download.href = rawUrlFor(viewer.path) + "&download=1";

  let body;
  let tooBig = false;
  if (kind === "markdown" && !viewer.source) {
    body = renderMarkdown(viewer.text, viewer.path);
  } else if (isText) {
    tooBig = viewer.text.length > HIGHLIGHT_LIMIT;
    const lang = kind === "markdown" ? "markdown" : entry.lang;
    body = renderSource(viewer.text, tooBig ? null : lang);
  } else if (kind === "image") {
    body = renderImage(viewer.path);
  } else {
    body = renderMeta(entry, viewer.path);
  }
  vel["viewer-body"].replaceChildren(body);
  renderInfo(body);
  renderNotice(tooBig);
}

function renderInfo(body) {
  const { entry, kind } = viewer;
  const parts = [];
  parts.push(formatSize(viewer.size));
  if (kind === "source" || kind === "markdown") {
    parts.push(entry.lang || "plain text");
    parts.push(countLines(viewer.text).toLocaleString() + " lines");
  }
  if (entry.exec) parts.push("executable");
  vel["viewer-info"].textContent = parts.join(" · ");
  const img = body.querySelector?.("img.image-view");
  img?.addEventListener("load", () => {
    vel["viewer-info"].textContent +=
      ` · ${img.naturalWidth} × ${img.naturalHeight}`;
  });
}

function renderNotice(tooBig) {
  const messages = [];
  if (viewer.truncated) {
    messages.push(
      `Showing the first ${formatSize(viewer.shown)} of ` +
        `${formatSize(viewer.size)}.`,
    );
  }
  if (tooBig) messages.push("Too large to highlight; shown as plain text.");
  vel.notice.hidden = !messages.length;
  vel["notice-text"].textContent = messages.join(" ");
  vel["load-all"].hidden = !viewer.truncated;
}

// Source: highlighted HTML split into one element per line, so line numbers
// (a CSS counter) stay aligned when long lines wrap.
function renderSource(text, lang) {
  const html = highlightHtml(text, lang);
  const lines = splitLines(html);
  if (text.endsWith("\n")) lines.pop();
  const code = document.createElement("div");
  code.className = "code";
  code.classList.toggle("wrap", viewer.wrap);
  code.style.setProperty("--digits", String(String(lines.length).length));
  code.innerHTML = lines
    .map((line) => `<div class="line"><span class="lc">${line}</span></div>`)
    .join("");
  return code;
}

function renderMarkdown(text, filePath) {
  const { frontMatter, body } = splitFrontMatter(text);
  // A <template> parses inertly: no image loads before URLs are rewritten.
  const template = document.createElement("template");
  template.innerHTML = markdownRenderer().render(body);
  const dir = filePath.slice(0, -1);
  rewriteLinks(template.content, dir, filePath);
  rewriteImages(template.content, dir);
  addHeadingIds(template.content);
  addTaskCheckboxes(template.content);
  const div = document.createElement("div");
  div.className = "markdown";
  if (frontMatter !== null) div.append(renderFrontMatter(frontMatter));
  div.append(template.content);
  return div;
}

// YAML front matter (Jekyll, Hugo, Obsidian properties), shown as a
// collapsible highlighted block rather than run into the first paragraph.
function renderFrontMatter(yaml) {
  const details = document.createElement("details");
  details.className = "front-matter";
  details.open = true;
  const summary = document.createElement("summary");
  summary.textContent = "Front matter";
  const pre = document.createElement("pre");
  const code = document.createElement("code");
  code.innerHTML = highlightHtml(yaml, "yaml");
  pre.append(code);
  details.append(summary, pre);
  return details;
}

function renderImage(path) {
  const img = document.createElement("img");
  img.className = "image-view";
  img.src = rawUrlFor(path);
  img.alt = path[path.length - 1] ?? "";
  return img;
}

function renderMeta(entry, path) {
  const rows = [
    ["Name", entry.name],
    ["Path", "/" + path.join("/")],
    ["Type", describeType(entry)],
    ["Size", `${formatSize(entry.size)} (${entry.size.toLocaleString()} bytes)`],
    ["Modified", new Date(entry.mtime * 1000).toString()],
  ];
  if (entry.target != null) rows.push(["Link target", entry.target]);
  if (entry.lang) rows.push(["Language", entry.lang]);
  if (entry.exec) rows.push(["Executable", "yes"]);
  if (entry.hidden) rows.push(["Hidden", HIDDEN_LABELS[entry.hidden] ?? entry.hidden]);
  const dl = document.createElement("dl");
  dl.className = "meta";
  for (const [label, value] of rows) {
    const dt = document.createElement("dt");
    dt.textContent = label;
    const dd = document.createElement("dd");
    dd.textContent = value;
    dl.append(dt, dd);
  }
  return dl;
}

// Fetching

async function fetchText(path, full) {
  const url = rawUrlFor(path) + (full ? "&max_bytes=0" : "");
  const resp = await fetch(url);
  if (!resp.ok) {
    throw new Error(`${resp.status}: ${(await resp.text()).trim()}`);
  }
  const bytes = await resp.arrayBuffer();
  const text = new TextDecoder().decode(bytes).replace(/\r\n/g, "\n");
  return {
    text,
    shown: bytes.byteLength,
    size: Number(resp.headers.get("X-Fsb-Size")),
    truncated: resp.headers.get("X-Fsb-Truncated") === "1",
  };
}

async function loadAll() {
  const { entry } = viewer;
  vel["load-all"].disabled = true;
  try {
    const text = await fetchText(viewer.path, true);
    if (viewer.entry !== entry) return;
    Object.assign(viewer, text, { full: true });
    renderViewer();
  } catch (err) {
    vel["notice-text"].textContent = "Cannot load the file (" + err.message + ")";
  } finally {
    vel["load-all"].disabled = false;
  }
}

// Markdown

function markdownRenderer() {
  if (!markdown) {
    markdown = window.markdownit({
      html: false, // raw HTML in a file shows as text
      linkify: true,
      highlight: (code, lang) =>
        lang && hljs.getLanguage(lang)
          ? hljs.highlight(code, { language: lang, ignoreIllegals: true }).value
          : "", // markdown-it escapes it
    });
    markdown.validateLink = (url) => {
      const scheme = urlScheme(url);
      return scheme === null || EXTERNAL_SCHEMES.includes(scheme);
    };
  }
  return markdown;
}

function rewriteLinks(root, dir, filePath) {
  for (const a of root.querySelectorAll("a[href]")) {
    const href = a.getAttribute("href");
    const scheme = urlScheme(href);
    if (href.startsWith("#")) {
      a.dataset.fragment = safeDecode(href.slice(1));
      a.setAttribute("href", hashFor(filePath));
    } else if (EXTERNAL_SCHEMES.includes(scheme)) {
      a.target = "_blank";
      a.rel = "noopener noreferrer";
    } else if (scheme === null) {
      const target = resolveRelative(dir, href);
      if (target) {
        a.setAttribute("href", hashFor(target));
      } else {
        a.removeAttribute("href");
      }
    } else {
      a.removeAttribute("href");
    }
  }
}

function rewriteImages(root, dir) {
  for (const img of root.querySelectorAll("img")) {
    const src = img.getAttribute("src") ?? "";
    const scheme = urlScheme(src);
    const target = scheme === null && src ? resolveRelative(dir, src) : null;
    if (target) {
      img.setAttribute("src", rawUrlFor(target));
    } else if (scheme === "http" || scheme === "https") {
      // The app CSP blocks remote images (no tracking pixels); link instead.
      const a = document.createElement("a");
      a.href = src;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.className = "remote-image";
      a.textContent = "[image: " + (img.getAttribute("alt") || src) + "]";
      img.replaceWith(a);
    } else {
      img.replaceWith(document.createTextNode(img.getAttribute("alt") ?? ""));
    }
  }
}

// GitHub-style anchors, so in-page links (e.g. a README's contents) work.
// Prefixed so a heading cannot clobber an element id the app uses.
function addHeadingIds(root) {
  const seen = new Map();
  for (const h of root.querySelectorAll("h1, h2, h3, h4, h5, h6")) {
    const base = h.textContent
      .trim()
      .toLowerCase()
      .replace(/[^\p{L}\p{N}\s_-]/gu, "")
      .replace(/\s/g, "-");
    const n = seen.get(base) ?? 0;
    seen.set(base, n + 1);
    h.id = "md-" + (n ? `${base}-${n}` : base);
  }
}

// GFM task lists: "[ ]" or "[x]" at the start of a list item.
function addTaskCheckboxes(root) {
  for (const li of root.querySelectorAll("li")) {
    let node = li.firstChild;
    if (node?.nodeName === "P") node = node.firstChild;
    if (node?.nodeType !== Node.TEXT_NODE) continue;
    const match = /^\[([ xX])\][ \t]/.exec(node.data);
    if (!match) continue;
    const box = document.createElement("input");
    box.type = "checkbox";
    box.disabled = true;
    box.checked = match[1] !== " ";
    node.data = node.data.slice(match[0].length);
    node.before(box, " ");
    li.classList.add("task");
  }
}

function onBodyClick(event) {
  const a = event.target.closest("a[data-fragment]");
  if (!a) return;
  event.preventDefault();
  document.getElementById("md-" + a.dataset.fragment)?.scrollIntoView();
}

// Highlighting

function highlightHtml(text, lang) {
  if (lang && hljs.getLanguage(lang)) {
    return hljs.highlight(text, { language: lang, ignoreIllegals: true }).value;
  }
  return escapeHtml(text);
}

// Split highlighted HTML into lines, closing the spans open at each newline
// and reopening them on the next line. highlight.js output holds only
// <span class="..."> tags and escaped text, so a tokenizer suffices.
function splitLines(html) {
  const lines = [];
  const open = [];
  let line = "";
  for (const [token] of html.matchAll(/<span [^>]*>|<\/span>|\n|[^<\n]+/g)) {
    if (token === "\n") {
      lines.push(line + "</span>".repeat(open.length));
      line = open.join("");
    } else {
      if (token.startsWith("<span")) open.push(token);
      else if (token === "</span>") open.pop();
      line += token;
    }
  }
  lines.push(line);
  return lines;
}

// Utilities

// Front matter: a "---" first line, up to a closing "---" or "..." line.
function splitFrontMatter(text) {
  const match = /^---[ \t]*\n(?:([\s\S]*?)\n)?(?:---|\.\.\.)[ \t]*(?:\n|$)/.exec(text);
  if (!match) return { frontMatter: null, body: text };
  return { frontMatter: match[1] ?? "", body: text.slice(match[0].length) };
}

function fileKind(entry) {
  if (!isOpenableFile(entry)) return "meta";
  if (IMAGE_EXTS.has(entry.ext)) return "image";
  if (entry.binary) return "meta";
  if (entry.lang === "markdown") return "markdown";
  return "source";
}

function describeType(entry) {
  if (entry.type === "symlink") {
    return entry.target_type ? `symlink to ${entry.target_type}` : "symlink (broken or blocked)";
  }
  if (entry.type === "other") return "pipe, socket, or device";
  return entry.binary ? "binary file" : entry.type;
}

// Resolve a relative (or root-relative "/...") link against a directory.
// Null if it climbs out of the root or names nothing.
function resolveRelative(dir, ref) {
  const pathPart = ref.split(/[?#]/)[0];
  if (!pathPart) return null;
  const segments = pathPart.startsWith("/") ? [] : [...dir];
  for (const raw of pathPart.split("/")) {
    const name = safeDecode(raw);
    if (name === "" || name === ".") continue;
    if (name === "..") {
      if (!segments.length) return null;
      segments.pop();
    } else {
      segments.push(name);
    }
  }
  return segments;
}

function urlScheme(url) {
  const match = /^([a-z][a-z0-9+.-]*):/i.exec(url.trim());
  return match ? match[1].toLowerCase() : null;
}

function countLines(text) {
  if (!text) return 0;
  let n = 1;
  for (let i = text.indexOf("\n"); i !== -1; i = text.indexOf("\n", i + 1)) n++;
  return text.endsWith("\n") ? n - 1 : n;
}

function escapeHtml(text) {
  return text.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
}
