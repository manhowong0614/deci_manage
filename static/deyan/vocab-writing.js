(() => {
  const root = document.querySelector('[data-vocab-writing]');
  if (!root) return;
  const get = name => root.querySelector(`[data-writing="${name}"]`);
  const config = JSON.parse(get('data').textContent);
  const form = get('form'), input = get('input'), parts = get('parts'), speak = get('speak');
  const chinese = config.mode === 'en-zh', english = config.locale === 'en';
  const label = (zh, en) => english ? en : zh;
  const buttons = [...root.querySelectorAll('button')];
  let view = config.view, cells = [], busy = false, composing = false;
  const feedback = (message = '', error = false) => {
    get('feedback').textContent = message;
    get('feedback').classList.toggle('is-error', error);
  };
  const focus = node => node?.focus({preventScroll: true});
  const answer = () => cells.length ? cells.map(cell => cell.value.trim()).join(chinese ? '' : ' ').trim() : input.value.trim();

  function fillParts(words, from = 0) {
    let last = from;
    while (words.length && last < cells.length) {
      cells[last].value = last === cells.length - 1 ? words.splice(0).join(' ') : words.shift();
      last++;
    }
    return cells[Math.min(last, cells.length - 1)];
  }

  function makeCell(width, index) {
    const cell = document.createElement('input');
    cell.type = 'text';
    cell.style.setProperty('--write-cell', `${width + 1}ch`);
    cell.autocomplete = 'off';
    cell.autocapitalize = 'off';
    cell.spellcheck = false;
    cell.lang = input.lang;
    cell.maxLength = 800;
    cell.enterKeyHint = 'done';
    cell.setAttribute('aria-label', label(`第 ${index + 1} 格`, `Blank ${index + 1}`));
    cell.addEventListener('keydown', event => {
      if (event.isComposing || composing || event.keyCode === 229 || event.ctrlKey || event.altKey || event.metaKey || event.shiftKey) return;
      const atEnd = cell.selectionStart === cell.value.length && cell.selectionEnd === cell.value.length;
      const atStart = cell.selectionStart === 0 && cell.selectionEnd === 0;
      if (!chinese && event.key === ' ' && atEnd && cell.value.trim() && cells[index + 1]) {
        event.preventDefault();
        focus(cells[index + 1]);
      } else if (event.key === 'Backspace' && atStart && !cell.value && cells[index - 1]) {
        event.preventDefault();
        focus(cells[index - 1]);
      }
    });
    if (!chinese) cell.addEventListener('paste', event => {
      const words = (event.clipboardData?.getData('text/plain') || '').trim().split(/\s+/);
      if (words.length < 2) return;
      event.preventDefault();
      focus(fillParts(words, index));
    });
    return cell;
  }

  function resize() {
    if (!input.hidden) {
      input.style.height = 'auto';
      input.style.height = `${input.scrollHeight + 1}px`;
    }
  }

  function render(moveFocus = false, restore = '') {
    get('meter').max = view.total || 1;
    get('meter').value = view.complete;
    get('count').textContent = `${view.complete} / ${view.total}`;
    const done = view.phase === 'done', compare = view.phase === 'compare';
    get('stage').hidden = done;
    get('finish').hidden = !done || !view.total;
    if (get('keys')) get('keys').hidden = done || compare;
    if (done) {
      if (!view.total) return;
      get('results').textContent = label(`已核对 ${view.checked} · 待再练 ${view.again}`, `${view.checked} checked · ${view.again} to practise again`);
      if (moveFocus) focus(get('finish-title'));
      return;
    }
    if (get('prompt')) get('prompt').textContent = view.prompt;
    form.hidden = compare;
    get('compare').hidden = !compare;
    if (compare) {
      get('response-line').hidden = !view.response;
      get('response').textContent = view.response;
      get('reference').textContent = view.reference;
      const accept = root.querySelector('[data-writing-action="accept"]');
      if (accept) accept.hidden = !view.response;
      if (moveFocus) focus(get('reference'));
      return;
    }
    cells = (view.widths || []).map(makeCell);
    parts.replaceChildren(...cells);
    parts.hidden = !cells.length;
    get('tab-hint').hidden = !cells.length;
    input.hidden = !!cells.length;
    input.classList.toggle('is-word', config.layout === 'word');
    input.value = cells.length ? '' : restore;
    if (restore && cells.length) {
      if (chinese) cells[0].value = restore;
      else fillParts(restore.trim().split(/\s+/));
    }
    resize();
    if (moveFocus) focus(cells[0] || input);
  }

  function cancelAudio() { if (speak) window.speechSynthesis?.cancel?.(); }

  function play() {
    if (!speak || !view.audio || view.phase !== 'answer') return;
    if (!window.speechSynthesis || !window.SpeechSynthesisUtterance) {
      feedback(label('当前浏览器不支持语音播放。', 'Audio playback is unavailable in this browser.'), true);
      return;
    }
    cancelAudio();
    const audio = new SpeechSynthesisUtterance(view.audio);
    audio.lang = 'en-US';
    audio.rate = 0.88;
    audio.onstart = () => feedback();
    audio.onerror = event => {
      if (!['canceled', 'interrupted'].includes(event.error)) feedback(label('暂时无法播放，请检查系统是否安装英语语音。', 'Could not play audio. Check that an English voice is installed.'), true);
    };
    window.speechSynthesis.speak(audio);
  }

  async function act(action) {
    if (busy) return;
    const value = !form.hidden ? answer() : '';
    if (action === 'check' && !value) {
      feedback(label('先填写答案。', 'Enter an answer first.'), true);
      focus(cells[0] || input);
      return;
    }
    if (value.length > 800) {
      feedback(label('答案请控制在 800 字符内。', 'Keep your answer within 800 characters.'), true);
      return;
    }
    let nextFocus;
    busy = true;
    buttons.forEach(button => { if (button !== speak) button.disabled = true; });
    try {
      const res = await fetch(window.location.href, {method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRF-Token': root.dataset.csrf}, body: JSON.stringify({action, id: view.id, answer: value})});
      const result = await res.json();
      if ((!res.ok && res.status !== 409) || !result.view) throw new Error('request failed');
      if (res.status === 409 && result.view.id === view.id && result.view.phase === view.phase) {
        feedback(label('暂未保存，请重试。', 'Not saved. Try again.'), true);
        return;
      }
      view = result.view;
      if (result.mismatch) {
        feedback(label('与参考写法不同，可修改或查看参考。', 'This differs from the reference. Edit it or check the reference.'), true);
        return;
      }
      cancelAudio();
      feedback(res.status === 409 ? label('进度已更新。', 'Progress refreshed.') : result.correct ? label('拼写正确。', 'Correct.') : '');
      render(false, result.restore || '');
      nextFocus = view.phase === 'done' ? get('finish-title') : view.phase === 'compare' ? get('reference') : cells[0] || input;
    } catch {
      feedback(label('暂未保存，请重试。', 'Not saved. Try again.'), true);
    } finally {
      busy = false;
      buttons.forEach(button => { button.disabled = false; });
      if (nextFocus) focus(nextFocus);
    }
  }
  form.addEventListener('submit', event => { event.preventDefault(); if (!composing) act('check'); });
  form.addEventListener('compositionstart', () => { composing = true; });
  form.addEventListener('compositionend', () => { composing = false; });
  form.addEventListener('keydown', event => {
    if (event.key !== 'Enter' || event.shiftKey || !event.target.matches('textarea,input')) return;
    if (event.isComposing || composing || event.keyCode === 229) return;
    event.preventDefault();
    act('check');
  });
  input.addEventListener('input', resize);
  root.querySelectorAll('[data-writing-action]').forEach(button => button.addEventListener('click', () => act(button.dataset.writingAction)));
  speak?.addEventListener('click', play);
  if (speak) {
    document.addEventListener('keydown', event => {
      if (!event.isComposing && event.altKey && event.key === 'ArrowDown' && view.phase === 'answer') {
        event.preventDefault();
        play();
      }
    });
    window.addEventListener('pagehide', cancelAudio);
  }
  render(view.phase === 'answer' && window.matchMedia('(pointer: fine)').matches && !speak);
})();
