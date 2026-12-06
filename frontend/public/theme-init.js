// Applies the saved colour theme before first paint (loaded synchronously in <head>).
// Keep in sync with src/ui/theme.ts (THEMES, DEFAULT_THEME, STORAGE_KEY).
(function () {
  var KEY = 'bhctf:theme';
  var THEMES = {
    'dark': '#0c1115',
    'classic-light': '#f4eee1'
  };
  var theme = 'dark';
  try {
    var saved = window.localStorage.getItem(KEY);
    if (saved && typeof THEMES[saved] === 'string') theme = saved;
  } catch { /* storage blocked: fall back to the default */ }
  var root = document.documentElement;
  root.setAttribute('data-theme', theme);
  var meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute('content', THEMES[theme]);
})();
