(() => {
  const scope = '[data-paged-list]';
  const localScope = '[data-local-list]';
  const states = new WeakMap();
  const localStates = new WeakMap();
  const owned = (root, selector) => Array.from(root.querySelectorAll(selector)).find(node => node.closest(scope) === root);
  const observer = 'IntersectionObserver' in window ? new IntersectionObserver(entries => {
    for (const {target, isIntersecting} of entries) {
      if (isIntersecting) {
        observer.unobserve(target);
        load(target);
      }
    }
  }, {rootMargin:'0px 0px 84px 0px'}) : null;

  function watch(root) {
    if (!root.isConnected || document.visibilityState === 'hidden') return;
    const link = owned(root,'[data-next-page]');
    if (link && !link.hasAttribute('data-page-retry')) observer?.observe(link);
  }

  async function load(link, manual = false) {
    const root = link.closest(scope);
    if (!root?.isConnected || states.has(root)) return;
    const items = owned(root,'[data-page-items]');
    if (!items) return;
    const url = new URL(link.dataset.pageSource || link.href,location.href);
    if (url.origin !== location.origin) return;
    observer?.unobserve(link);
    link.removeAttribute('data-page-retry');
    const previous = owned(root,'[data-paged-status]');
    const status = previous || document.createElement('p');
    status.className = 'paged-status is-loading';
    status.setAttribute('data-paged-status','');
    status.setAttribute('role','status');
    if (!previous) root.append(status);
    status.textContent = '正在加载更多…';
    status.hidden = false;
    items.setAttribute('aria-busy','true');
    link.setAttribute('aria-disabled','true');
    const controller = new AbortController();
    states.set(root,controller);
    try {
      const response = await fetch(url, {cache:'no-store', signal:AbortSignal.any([controller.signal,AbortSignal.timeout(15000)]),
        headers:{Accept:'text/html'}});
      if (!response.ok || response.redirected) throw new Error('Page unavailable');
      const doc = new DOMParser().parseFromString(await response.text(),'text/html');
      const incoming = Array.from(doc.querySelectorAll(scope)).find(node => node.dataset.pagedList === root.dataset.pagedList);
      const incomingItems = incoming && owned(incoming,'[data-page-items]');
      if (!incomingItems) throw new Error('Missing list');
      if (!root.isConnected || controller.signal.aborted) return;
      const known = new Set(Array.from(items.children).map(node => node.dataset.pageKey || node.id).filter(Boolean));
      const page = Array.from(incomingItems.children).filter(node => !node.matches('[data-page-empty]') &&
        (!(node.dataset.pageKey || node.id) || !known.has(node.dataset.pageKey || node.id)));
      page.forEach(node => node.classList.add('paged-item-in'));
      items.append(...page);
      const next = owned(incoming,'[data-next-page]');
      const here = owned(root,'[data-page-links]');
      if (next && here && new URL(next.getAttribute('href'),location.href).href !== link.href) {
        // Keep the original previous-page link; appended pages do not move the document URL.
        here.querySelector('.page-number')?.remove();
        link.replaceWith(next);
        status.textContent = `已加载 ${page.length} 项`;
        if (manual) next.focus({preventScroll:true});
      } else {
        link.remove();
        here?.querySelector('.page-number')?.remove();
        status.textContent = '已显示全部';
        if (manual) {
          status.tabIndex = -1;
          status.focus({preventScroll:true});
        }
      }
    } catch {
      if (controller.signal.aborted || !root.isConnected) return;
      link.setAttribute('data-page-retry','');
      link.textContent = '重试加载';
      status.textContent = '加载失败，请重试。';
    } finally {
      states.delete(root);
      status.classList.remove('is-loading');
      items.removeAttribute('aria-busy');
      link.removeAttribute('aria-disabled');
      watch(root);
    }
  }

  function discover(node) {
    if (node.nodeType !== 1) return;
    if (node.matches(scope)) watch(node);
    node.querySelectorAll(scope).forEach(watch);
    if (node.matches(localScope)) mountLocal(node);
    node.querySelectorAll(localScope).forEach(mountLocal);
  }
  const localObserver = 'IntersectionObserver' in window ? new IntersectionObserver(entries => {
    for (const {target,isIntersecting} of entries) if (isIntersecting) appendLocal(target);
  },{rootMargin:'0px 0px 84px 0px'}) : null;
  function mountLocal(list) {
    const batch = 15;
    if (list.children.length <= batch || list.hasAttribute('data-local-mounted')) return;
    list.setAttribute('data-local-mounted','');
    const pending = [...list.children].slice(batch);
    pending.forEach(item => item.remove());
    const controls = document.createElement('div');
    controls.className = 'paged-local-controls';
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'page-next';
    button.textContent = '加载更多';
    const status = document.createElement('p');
    status.className = 'paged-status';
    status.setAttribute('role','status');
    status.hidden = true;
    controls.append(button,status);
    (list.closest('table') || list).after(controls);
    localStates.set(button,{list,pending,batch,status});
    button.addEventListener('click',() => appendLocal(button,true));
    localObserver?.observe(button);
  }
  function appendLocal(button,manual=false) {
    const current = localStates.get(button);
    if (!current || !button.isConnected || button.disabled) return;
    const {list,pending,batch,status} = current;
    localObserver?.unobserve(button);
    button.disabled = true;
    status.textContent = '正在加载更多…';
    status.classList.add('is-loading');
    status.hidden = false;
    list.setAttribute('aria-busy','true');
    window.setTimeout(() => {
      if (!button.isConnected) return;
      const page = pending.splice(0,batch);
      page.forEach(node => node.classList.add('paged-item-in'));
      list.append(...page);
      list.removeAttribute('aria-busy');
      status.classList.remove('is-loading');
      status.textContent = pending.length ? `已加载 ${page.length} 项` : '已显示全部';
      button.disabled = false;
      if (pending.length) {
        localObserver?.observe(button);
        if (manual) button.focus({preventScroll:true});
      } else {
        button.hidden = true;
        if (manual) { status.tabIndex = -1; status.focus({preventScroll:true}); }
      }
    },100);
  }
  discover(document.body);
  new MutationObserver(records => {
    for (const {addedNodes, removedNodes} of records) {
      for (const node of addedNodes) discover(node);
      for (const node of removedNodes) {
        if (node.nodeType !== 1 || node.isConnected) continue;
        const dispose = root => { states.get(root)?.abort(); const link = owned(root,'[data-next-page]'); if (link) observer?.unobserve(link); };
        if (node.matches(scope)) dispose(node);
        node.querySelectorAll(scope).forEach(dispose);
        if (localStates.has(node)) localObserver?.unobserve(node);
        node.querySelectorAll('.paged-local-controls .page-next').forEach(button => localObserver?.unobserve(button));
      }
    }
  }).observe(document.body,{childList:true,subtree:true});
  document.addEventListener('visibilitychange',() => document.querySelectorAll(scope).forEach(watch));
  document.addEventListener('click',event => {
    const link = event.target.closest('[data-next-page]');
    if (!link?.closest(scope) || event.defaultPrevented || event.button !== 0 ||
        event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
    event.preventDefault();
    load(link,true);
  });
})();
