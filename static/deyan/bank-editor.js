(() => {
  const form = document.querySelector('#bank-upload');
  const list = document.querySelector('#bank-questions');
  const template = document.querySelector('#bank-template');
  let sequence = list.children.length;
  function refresh() {
    form.querySelector('[data-junior-grade]').hidden = form.elements.track.value !== '初中英语';
    Array.from(list.children).forEach((row, i) => {
      row.querySelector('[data-number]').textContent = i + 1;
      const kind = row.querySelector('[data-type]').value;
      row.querySelector('[data-options]').hidden = kind !== 'choice';
      row.querySelector('[data-key-label]').textContent = {choice:'正确选项字母（可留空）',blank:'可接受答案（多个用 | 分隔）',written:'参考作答（可选）'}[kind];
    });
    const publicItem = !form.elements.visibility || form.elements.visibility.value === 'public';
    const rights = form.elements.rights;
    const exam = form.elements.category.value === 'exam';
    for (const option of rights.options) {
      option.disabled = publicItem && (option.value === 'personal' ||
        (exam && (option.value === 'original' || (!form.elements.visibility && option.value === 'licensed'))));
    }
    if (rights.selectedOptions[0]?.disabled) rights.value = '';
    form.elements.source.required = publicItem;
    form.elements.confirm.required = publicItem;
    form.elements.confirm.closest('label').hidden = !publicItem;
    if (form.elements.rights_reviewed) {
      const paper = Boolean(form.elements.paper.files.length);
      const audio = Boolean(form.elements.audio.files.length);
      form.elements.rights_evidence.required = paper;
      form.elements.audio_evidence.required = audio;
      form.elements.rights_reviewed.required = paper || audio;
    }
  }
  document.querySelector('#bank-add').addEventListener('click', () => {
    if (list.children.length >= 160) return;
    const node = template.content.cloneNode(true);
    sequence++;
    node.querySelectorAll('[name]').forEach(input => {
      input.name = input.name.replace('__ROW__', sequence);
      if (input.name === 'item_row') input.value = sequence;
    });
    list.append(node);
    refresh();
    list.lastElementChild.querySelector('select').focus();
  });
  list.addEventListener('click', e => {
    if (e.target.closest('[data-remove]')) { e.target.closest('fieldset').remove(); refresh(); }
  });
  form.addEventListener('change', refresh);
  refresh();
})();
