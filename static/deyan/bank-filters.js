for (const form of document.querySelectorAll('[data-bank-filters]')) {
  const search = form.elements[form.dataset.searchName || 'q'];
  let timer, composing = false;
  const submit = () => {
    clearTimeout(timer);
    form.requestSubmit();
  };
  const queue = () => {
    clearTimeout(timer);
    if (!composing && search.value !== search.defaultValue) timer = setTimeout(submit,600);
  };
  form.addEventListener('submit',() => clearTimeout(timer));
  for (const select of form.querySelectorAll('select')) select.addEventListener('change',submit);
  search.addEventListener('compositionstart',() => { composing = true; clearTimeout(timer); });
  search.addEventListener('compositionend',() => { composing = false; queue(); });
  search.addEventListener('input',queue);
}
