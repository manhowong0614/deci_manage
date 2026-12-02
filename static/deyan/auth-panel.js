(() => {
  const main = document.querySelector('.account-side > .auth-content');
  if (!main) return;
  const localAuth = url => url.origin === location.origin && ['/login','/register'].includes(url.pathname);
  let pending;

  async function show(url, push) {
    pending?.abort();
    const controller = new AbortController();
    pending = controller;
    main.setAttribute('aria-busy','true');
    try {
      const response = await fetch(url,{headers:{'X-Deyan-Auth-Panel':'1'},cache:'no-store',signal:controller.signal});
      if (controller.signal.aborted) return;
      if (response.redirected) { location.assign(response.url); return; }
      if (!response.ok) throw new Error('Auth panel unavailable');
      const panel = await response.json();
      if (controller.signal.aborted) return;
      if (typeof panel.html !== 'string' || panel.lang !== document.documentElement.lang) throw new Error('Auth panel changed');
      const template = document.createElement('template');
      template.innerHTML = panel.html;
      if (!template.content.querySelector('h1')) throw new Error('Invalid auth panel');
      if (push && url.href !== location.href) history.pushState(null,'',url.href);
      main.replaceChildren(template.content);
      document.title = panel.title;
      document.dispatchEvent(new Event('deyan:auth-panel'));
      const heading = main.querySelector('h1');
      heading.tabIndex = -1;
      heading.focus({preventScroll:true});
      const box = heading.getBoundingClientRect();
      if (box.bottom < 0 || box.top >= innerHeight) heading.scrollIntoView({block:'nearest'});
    } catch {
      if (!controller.signal.aborted) {
        if (push) location.assign(url.href);
        else location.reload();
      }
    } finally {
      if (pending === controller) {
        pending = null;
        main.removeAttribute('aria-busy');
      }
    }
  }

  main.addEventListener('click', event => {
    const link = event.target.closest('a[data-auth-link]');
    if (!link || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const url = new URL(link.href);
    if (!localAuth(url)) return;
    event.preventDefault();
    show(url,true);
  });
  addEventListener('popstate', () => {
    const url = new URL(location.href);
    if (localAuth(url)) show(url,false);
  });
})();
