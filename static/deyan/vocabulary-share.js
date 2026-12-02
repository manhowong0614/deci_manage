(() => {
  const dialog = document.querySelector('[data-vocab-share]');
  const toggle = document.querySelector('[data-vocab-share-open]');
  if (!dialog || !toggle) return;
  const field = dialog.querySelector('input');
  const copy = dialog.querySelector('[data-vocab-copy]');
  const status = dialog.querySelector('[data-copy-status]');
  const label = copy.textContent;
  toggle.addEventListener('click', () => {
    copy.textContent = label;
    status.textContent = '';
    dialog.showModal();
    field.select();
  });
  dialog.addEventListener('click', event => { if (event.target === dialog) dialog.close(); });
  copy.addEventListener('click', async () => {
    try {
      await navigator.clipboard.writeText(field.value);
    } catch {
      field.focus();
      field.select();
      if (!document.execCommand('copy')) return;
    }
    copy.textContent = status.textContent = copy.dataset.copied;
  });
})();
