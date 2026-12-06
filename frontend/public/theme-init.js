// Applies the saved colour theme before first paint (loaded synchronously in <head>).
// Keep in sync with src/ui/theme.ts (THEMES, DEFAULT_THEME, STORAGE_KEY).
(function () {
  var KEY = 'bhctf:theme';
  var THEMES = {
    'dark': '#0b0d10',
    'light': '#f3f5f8',
    'dark-pink': '#08060a',
    'classic-light': '#f4eee1',
    'classic-dark': '#0a0c0b'
  };
  var theme = 'dark-pink';
  try {
    var saved = window.localStorage.getItem(KEY);
    if (saved && typeof THEMES[saved] === 'string') theme = saved;
  } catch { /* storage blocked: fall back to the default */ }
  var root = document.documentElement;
  root.setAttribute('data-theme', theme);
  var meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute('content', THEMES[theme]);
})();
