(() => {
  const form = document.querySelector('[data-exercise-note]');
  if (!form || !window.fetch) return;
  const body = form.elements.body;
  const panel = form.closest('details');
  const status = form.querySelector('[data-note-status]');
  const skip = form.querySelector('[data-note-skip]');
  const editor = form.querySelector('[data-note-editor]');
  const tools = form.querySelector('[data-note-tools]');
  const scope = form.querySelector('[data-note-scope]');
  const scopePicker = form.querySelector('[data-note-scope-picker]');
  const current = form.querySelector('[data-note-current]');
  const sharing = form.querySelector('[data-note-sharing]');
  const share = form.elements.share;
  const visibility = panel.querySelector('[data-note-visibility]');
  const peers = panel.querySelector('[data-peer-notes]');
  const peerItems = peers.querySelector('[data-peer-items]');
  const peerMore = peers.querySelector('[data-peer-more]');
  const peerObserver = 'IntersectionObserver' in window ? new IntersectionObserver(entries => {
    if (entries.some(entry => entry.isIntersecting) && !peerMore.hidden &&
        !peerMore.disabled && !peerMore.hasAttribute('data-peer-retry')) peerMore.click();
  },{rootMargin:'0px 0px 64px 0px'}) : null;
  const exercise = document.querySelector('[data-exercise]');
  const commands = Array.from(tools.querySelectorAll('[data-note-command]'));
  form.elements.body_format.value = 'html';
  form.querySelector('[data-note-fallback]').hidden = true;
  tools.hidden = editor.hidden = false;
  const sync = () => { body.value = editor.textContent.trim() ? editor.innerHTML : ''; };
  const state = () => JSON.stringify([body.value,share.checked]);
  sync();
  let saved = state(), pending, delay, stale = false, resuming = false, allowLeave = false, deferredSubmit;
  let activeScope = '', switching = false, peerPage;
  const english = document.documentElement.lang === 'en';
  const copy = (zh,en) => english ? en : zh;
  let editorSelection;
  function selection() {
    const selected = window.getSelection();
    return selected?.rangeCount && editor.contains(selected.anchorNode) && editor.contains(selected.focusNode) ? selected : null;
  }
  function updateTools() {
    const selected = selection();
    if (!selected) return;
    editorSelection = selected.getRangeAt(0).cloneRange();
    for (const button of commands) button.setAttribute('aria-pressed',String(document.queryCommandState(button.dataset.noteCommand)));
  }
  document.addEventListener('selectionchange',updateTools);
  tools.addEventListener('mousedown', event => {
    if (event.target.closest('button')) event.preventDefault();
  });
  function format(command,value) {
    editor.focus();
    if (editorSelection && editor.contains(editorSelection.commonAncestorContainer)) {
      const selected = window.getSelection();
      selected.removeAllRanges();
      selected.addRange(editorSelection);
    }
    document.execCommand(command,false,value);
    edit();
    updateTools();
  }
  for (const button of commands) {
    button.addEventListener('click',() => format(button.dataset.noteCommand,null));
  }
  for (const option of tools.querySelectorAll('[data-note-style]')) {
    option.addEventListener('change',() => {
      if (option.value) format(option.dataset.noteStyle,option.value);
      option.value = '';
    });
  }
  editor.addEventListener('paste',event => {
    event.preventDefault();
    document.execCommand('insertText',false,event.clipboardData.getData('text/plain'));
  });
  editor.addEventListener('drop',event => event.preventDefault());
  if (location.hash === '#exercise-notes') panel.open = true;
  for (const link of document.querySelectorAll('[data-open-note]')) {
    link.addEventListener('click', () => { panel.open = true; });
  }
  function save() {
    clearTimeout(delay);
    if (pending) return pending.then(ok => ok && save());
    if (saved === state()) return Promise.resolve(true);
    if (stale) return Promise.resolve(false);
    const text = body.value;
    const snapshot = state();
    const data = new FormData(form);
    status.textContent = '正在保存…';
    pending = fetch(form.action,{method:'POST',body:data,headers:{Accept:'application/json'},keepalive:true})
      .then(async response => {
        const payload = await response.json();
        if (!response.ok || !payload.revision) {
          stale = response.status === 409;
          throw new Error(payload.error || '保存失败，请重试。');
        }
        form.elements.revision.value = payload.revision;
        if (state()===snapshot && share.checked!==payload.shared) share.checked = !!payload.shared;
        saved = JSON.stringify([text,!!payload.shared]);
        visibility.textContent = payload.shared ? copy('已公开至本题','Shared on this question') : copy('仅自己可见','Only you can see this');
        skip.hidden = true;
        status.textContent = saved === state() ? (text ? '已保存' : '已清空') : '等待保存…';
        return true;
      }).catch(error => {
        status.textContent = error instanceof SyntaxError || error instanceof TypeError ? '未能保存，请重试。' : error.message;
        return false;
      }).finally(() => { pending = null; });
    return pending;
  }
  function edit() {
    sync();
    if (stale) return;
    clearTimeout(delay);
    status.textContent = '等待保存…';
    delay = setTimeout(save,800);
  }
  editor.addEventListener('input',edit);
  share.addEventListener('change',() => {
    if (share.checked && !body.value) {
      share.checked = false;
      status.textContent = '请先写下笔记，再公开。';
      return;
    }
    save();
  });
  form.addEventListener('submit', event => { event.preventDefault(); save(); });
  function showPeers(notes, nextPage, append=false) {
    if (!append) peerItems.replaceChildren();
    if (!notes.length && !append) {
      const empty = document.createElement('p');
      empty.textContent = '这道题还没有公开笔记。';
      peerItems.append(empty);
    }
    for (const note of notes) {
      const row = document.createElement('article');
      const name = document.createElement('strong');
      name.textContent = note.name;
      const text = document.createElement('div');
      text.className = 'note-shared-content';
      text.innerHTML = note.html; // note_view returns allowlisted markup only.
      row.append(name,text);
      peerItems.append(row);
    }
    peerPage = nextPage;
    peerMore.hidden = !peerPage;
    peerObserver?.unobserve(peerMore);
    peerMore.removeAttribute('data-peer-retry');
    peerMore.textContent = '加载更多笔记';
    if (peerPage) peerObserver?.observe(peerMore);
  }
  peerMore.addEventListener('click',async () => {
    if (!peerPage || peerMore.disabled) return;
    const target = new URL(form.action);
    target.searchParams.set('page',peerPage);
    const from = activeScope;
    peerObserver?.unobserve(peerMore);
    peerMore.classList.add('paging-spin');
    peerMore.textContent = '正在加载笔记…';
    peerMore.disabled = true;
    peerItems.setAttribute('aria-busy','true');
    try {
      const response = await fetch(target,{headers:{Accept:'application/json'},cache:'no-store'});
      if (!response.ok) throw new Error();
      const note = await response.json();
      if (activeScope===from) showPeers(note.peers,note.next_page,true);
    } catch {
      if (activeScope===from) {
        peerMore.setAttribute('data-peer-retry','');
        peerMore.textContent = '加载失败，点击重试';
      }
    } finally {
      peerMore.disabled = false;
      peerMore.classList.remove('paging-spin');
      peerItems.removeAttribute('aria-busy');
      if (peerPage && !peerMore.hasAttribute('data-peer-retry')) peerObserver?.observe(peerMore);
    }
  });
  async function switchScope(value) {
    if (!scope || value===activeScope || switching) return;
    const option = Array.from(scope.options).find(item=>item.value===value);
    if (!option) return;
    switching = true;
    form.inert = true;
    try {
      if (!(await save())) return;
      status.textContent = '正在加载笔记…';
      const response = await fetch(option.dataset.url,{headers:{Accept:'application/json'},cache:'no-store'});
      if (!response.ok) throw new Error();
      const note = await response.json();
      form.action = option.dataset.url;
      form.elements.revision.value = note.revision;
      editor.innerHTML = note.html; // note_view returns allowlisted markup only.
      editorSelection = null;
      share.disabled = !note.can_share;
      share.checked = note.shared;
      sharing.hidden = peers.hidden = !note.can_share;
      if (!peers.hidden) showPeers(note.peers,note.next_page);
      visibility.textContent = note.shared ? copy('已公开至本题','Shared on this question') : copy('仅自己可见','Only you can see this');
      sync();
      saved = state();
      stale = false;
      activeScope = value;
      status.textContent = body.value ? copy('已保存','Saved') : copy('自动保存','Auto-save');
    } catch {
      status.textContent = '无法加载这道题的笔记，请重试。';
    } finally {
      scope.value = activeScope;
      switching = false;
      form.inert = false;
      updateCurrent();
    }
  }
  function updateCurrent() {
    if (!current) return;
    const number = exercise?.dataset.currentQuestion;
    const here = !!number && number === activeScope;
    current.textContent = here ? copy('正在记这题','Noting this question') : copy('记当前题','Note this question');
    current.disabled = !number || here;
  }
  if (scope) {
    scopePicker.hidden = false;
    updateCurrent();
    exercise?.addEventListener('deyan-question-changed',updateCurrent);
    scope.addEventListener('change',() => switchScope(scope.value));
    current.addEventListener('click',() => switchScope(exercise.dataset.currentQuestion));
  }
  function resume(exercise,button) {
    resuming = true;
    exercise.requestSubmit(button || undefined);
    resuming = false;
  }
  skip.addEventListener('click',() => {
    if (!deferredSubmit) return;
    allowLeave = true;
    resume(...deferredSubmit);
  });
  document.querySelector('[data-exercise]')?.addEventListener('submit', event => {
    if (event.defaultPrevented || resuming || saved === state()) return;
    const exercise = event.currentTarget;
    const button = event.submitter;
    event.preventDefault();
    save().then(ok => {
      if (!ok) {
        deferredSubmit = [exercise,button];
        skip.hidden = false;
        panel.open = true;
        editor.focus();
        return;
      }
      resume(exercise,button);
    });
  });
  window.addEventListener('beforeunload', event => {
    if (!allowLeave && saved !== state()) { event.preventDefault(); event.returnValue=''; }
  });
})();
