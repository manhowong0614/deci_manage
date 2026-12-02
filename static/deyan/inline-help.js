(() => {
  let open = null;
  function close(restoreFocus = false) {
    if (!open) return;
    open.setAttribute('aria-expanded', 'false');
    if (restoreFocus) open.focus();
    open = null;
  }
  document.addEventListener('click', event => {
    const button = event.target.closest('.inline-help-trigger');
    if (button === open) {
      close();
    } else if (button) {
      close();
      open = button;
      open.setAttribute('aria-expanded', 'true');
      const panel = open.nextElementSibling;
      panel.style.removeProperty('--help-shift');
      const rect = panel.getBoundingClientRect();
      const overflow = rect.right - document.documentElement.clientWidth + 12;
      if (overflow > 0) panel.style.setProperty('--help-shift', `${-overflow}px`);
    } else if (!event.target.closest('[data-inline-help]')) {
      close();
    }
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && open) {
      event.preventDefault();
      close(true);
    }
  });
})();
