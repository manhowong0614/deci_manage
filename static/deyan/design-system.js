(() => {
  const html = document.documentElement;
  if (html.hasAttribute('data-operator-user')) return;
  const themeKey = 'deyan-public-appearance';
  const appearanceKey = html.dataset.studyUser ? 'deyan-appearance-' + html.dataset.studyUser : themeKey;
  try {
    const saved = localStorage.getItem(appearanceKey);
    if (saved === 'dark' || saved === 'light') html.dataset.studyAppearance = saved;
  } catch {}
  function syncTheme() {
    const dark = html.dataset.studyAppearance === 'dark';
    const english = html.lang === 'en';
    const label = english ? (dark ? 'Switch to light mode' : 'Switch to dark mode') : (dark ? '切换到浅色模式' : '切换到深色模式');
    for (const button of document.querySelectorAll('[data-public-theme]')) {
      button.setAttribute('aria-label', label);
      button.title = label;
      button.setAttribute('aria-pressed', String(dark));
    }
  }
  syncTheme();
  document.addEventListener('deyan:home-rendered', syncTheme);
  document.addEventListener('click', event => {
    if (event.target.closest('[data-public-theme]')) {
      const theme = html.dataset.studyAppearance === 'dark' ? 'light' : 'dark';
      html.dataset.studyAppearance = theme;
      try {
        localStorage.setItem(appearanceKey, theme);
      } catch {}
      syncTheme();
    }
  });
})();
