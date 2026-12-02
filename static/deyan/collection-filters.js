document.addEventListener('change', event => {
  if (event.target.matches('[data-collection-filter] select')) event.target.form.requestSubmit();
});
