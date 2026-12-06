// Apply the saved theme before first paint (loaded synchronously in <head>).
//
// The theme lives in a cookie, not localStorage: storage is per origin, and
// fsb picks a new port (so a new origin) on each launch, while cookies
// ignore the port.

"use strict";

const THEME_COOKIE = "fsb_theme";
const THEMES = ["system", "light", "dark"];

function savedTheme() {
  for (const part of document.cookie.split(";")) {
    const [name, value] = part.trim().split("=");
    if (name === THEME_COOKIE && THEMES.includes(value)) return value;
  }
  return "system";
}

function saveTheme(theme) {
  const year = 365 * 24 * 60 * 60;
  document.cookie =
    `${THEME_COOKIE}=${theme}; Path=/; Max-Age=${year}; SameSite=Strict`;
}

document.documentElement.dataset.theme = savedTheme();
