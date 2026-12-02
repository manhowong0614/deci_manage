(() => {
  const support = document.getElementById('public-support-dialog');
  let opener;

  function closeMenus(except, restoreFocus = false) {
    for (const menu of document.querySelectorAll('[data-public-popover][open]')) {
      if (menu === except) continue;
      menu.open = false;
      if (restoreFocus) menu.querySelector('summary')?.focus();
    }
  }
  document.addEventListener('toggle', event => {
    if (event.target.matches?.('[data-public-popover]') && event.target.open) closeMenus(event.target);
  }, true);
  document.addEventListener('click', event => {
    closeMenus(event.target.closest('[data-public-popover]'));
    const link = event.target.closest('[data-support-open]');
    if (!link || !support?.showModal || event.defaultPrevented || event.button !== 0 ||
        event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    if (!support.open) {
      opener = link;
      support.showModal();
    }
  });
  support?.addEventListener('click', event => { if (event.target === support) support.close(); });
  support?.addEventListener('close', () => {
    opener?.focus({preventScroll:true});
    opener = null;
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !support?.open) closeMenus(null, true);
  });
  document.addEventListener('deyan:course-page', () => {
    closeMenus(null);
    if (support?.open) support.close();
  });
  document.addEventListener('submit', event => {
    const field = event.target.matches('[data-public-language-form]') && event.target.elements.next;
    if (field) field.value = location.pathname + location.search + location.hash;
  });
})();
