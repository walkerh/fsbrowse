// Preferences, and applying the theme before first paint (this script is
// loaded synchronously in <head>).
//
// Preferences live in cookies, not localStorage: storage is per origin, and
// a server on another port (another host tunnelled in, or a changed port)
// is another origin, while cookies ignore the port.

"use strict";

const PREF_PREFIX = "fsb_pref_";
const THEMES = ["system", "light", "dark"];

function readPref(name, allowed, fallback) {
  for (const part of document.cookie.split(";")) {
    const [key, value] = part.trim().split("=");
    if (key === PREF_PREFIX + name && allowed.includes(value)) return value;
  }
  return fallback;
}

function writePref(name, value) {
  const year = 365 * 24 * 60 * 60;
  document.cookie =
    `${PREF_PREFIX}${name}=${value}; Path=/; Max-Age=${year}; SameSite=Strict`;
}

document.documentElement.dataset.theme = readPref("theme", THEMES, "system");
