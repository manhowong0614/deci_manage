(() => {
  if (!window.HTMLDialogElement || !HTMLDialogElement.prototype.showModal) return;
  let dialog, body, title, opener, pending;

  function mount() {
    dialog = document.createElement('dialog');
    dialog.className = 'exam-board-dialog';
    dialog.setAttribute('aria-labelledby','exam-board-title');
    dialog.innerHTML = '<div class="exam-board-bar"><strong id="exam-board-title" tabindex="-1"></strong><button type="button" class="exam-board-close" aria-label="关闭排行榜"><svg viewBox="0 0 20 20" width="19" height="19" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true"><path d="m5 5 10 10M15 5 5 15"/></svg></button></div><div class="exam-board-body"></div>';
    body = dialog.querySelector('.exam-board-body');
    title = dialog.querySelector('#exam-board-title');
    dialog.querySelector('button').addEventListener('click',()=>dialog.close());
    dialog.addEventListener('click',event=>{ if (event.target===dialog) dialog.close(); });
    dialog.addEventListener('close',()=>{
      pending?.abort();
      if (opener?.isConnected) opener.focus({preventScroll:true});
    });
    document.body.append(dialog);
  }

  async function show(href) {
    pending?.abort();
    const request = pending = new AbortController();
    const status = document.createElement('p');
    status.setAttribute('role','status');
    status.textContent = '正在加载排行榜…';
    body.replaceChildren(status);
    body.setAttribute('aria-busy','true');
    if (!dialog.open) dialog.showModal();
    const url = new URL(href,location.href);
    url.searchParams.set('panel','1');
    try {
      const response = await fetch(url,{signal:request.signal,cache:'no-store'});
      if (!response.ok || response.redirected) throw new Error();
      const page = new DOMParser().parseFromString(await response.text(),'text/html');
      const panel = page.querySelector('[data-exam-board-panel]');
      if (!panel) throw new Error();
      if (request.signal.aborted) return;
      title.textContent = panel.dataset.examBoardPanel;
      body.replaceChildren(panel);
      body.scrollTop = 0;
      title.focus({preventScroll:true});
    } catch (error) {
      if (request.signal.aborted) return;
      status.textContent = '暂时无法加载排行榜。';
      const retry = document.createElement('button');
      retry.type='button';
      retry.className='button secondary';
      retry.textContent='重试';
      retry.addEventListener('click',()=>show(href));
      body.append(retry);
      retry.focus();
    } finally {
      if (pending===request) body.removeAttribute('aria-busy');
    }
  }

  document.addEventListener('click',event=>{
    const link = event.target.closest('a[data-exam-board],a[data-exam-board-page]');
    if (!link || event.defaultPrevented || event.button!==0 || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
    const paging = link.hasAttribute('data-exam-board-page');
    if (paging && !(dialog?.open && dialog.contains(link))) return;
    if (new URL(link.href).origin!==location.origin) return;
    event.preventDefault();
    if (!dialog) mount();
    if (!paging) {
      opener = link;
      title.textContent = link.dataset.examBoard;
    }
    show(link.href);
  });
})();
