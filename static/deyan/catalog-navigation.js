(() => {
  const view = '[data-catalog-view]';
  const catalogPath = /^\/learn\/banks\/(specials|papers|words)$/;
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  const railLinks = '.study-links a[data-study-nav]';
  const parts = ['[data-catalog-header]', '[data-catalog-featured]', '[data-catalog-tools]', '[data-catalog-results]'];
  const cache = new Map();
  let pending, typing, retry;

  const key = url => url.origin + url.pathname + url.search;
  const eligible = url => url.origin === location.origin && catalogPath.test(url.pathname);
  const bounds = root => new Map(Array.from(root.querySelectorAll('[data-catalog-group]'),nav => [
    nav.dataset.catalogGroup, nav.querySelector('[aria-current]')?.getBoundingClientRect()
  ]));

  function indicators(root, before = new Map()) {
    for (const nav of root.querySelectorAll('[data-catalog-group]:is(.segmented-control,.catalog-mode-tabs)')) {
      const active = nav.querySelector('[aria-current]');
      if (!active) continue;
      let pill = active.querySelector('.catalog-indicator');
      if (!pill) {
        pill = document.createElement('i');
        pill.className = 'catalog-indicator';
        pill.setAttribute('aria-hidden','true');
        active.prepend(pill);
      }
      pill.getAnimations?.().forEach(animation => animation.cancel());
      const previous = before.get(nav.dataset.catalogGroup);
      const next = active.getBoundingClientRect();
      if (motion.matches || !pill.animate || !previous?.width || !next.width ||
          (Math.abs(previous.x-next.x)<2 && Math.abs(previous.y-next.y)<2 && Math.abs(previous.width-next.width)<2)) continue;
      pill.animate([
        {transform:`translate(${previous.x-next.x}px,${previous.y-next.y}px) scale(${previous.width/next.width},${previous.height/next.height})`},
        {transform:'none'}
      ],{duration:245,easing:'cubic-bezier(.22,1,.36,1)'});
    }
  }

  function snapshot(root, doc, copy = false) {
    return {
      stage:root.dataset.stage, layout:root.dataset.catalogLayout, title:doc.title, top:0,
      parts:parts.map(selector => {
        const node = root.querySelector(selector);
        return copy && node ? document.importNode(node,true) : node;
      }),
      nav:Array.from(doc.querySelectorAll(railLinks), link => ({
        key:link.dataset.studyNav, href:link.getAttribute('href'), current:link.getAttribute('aria-current')
      }))
    };
  }

  function retain(root) {
    const url = root.dataset.catalogUrl;
    if (!url) return;
    const state = snapshot(root,document);
    state.top = scrollY;
    cache.delete(url);
    cache.set(url,state);
    if (cache.size>5) cache.delete(cache.keys().next().value);
  }

  function feedback(root, text = '', busy = false) {
    const status = root.querySelector('[data-catalog-status]');
    status.classList.toggle('paging-spin',busy);
    status.textContent = text;
    root.toggleAttribute('data-catalog-loading',busy);
    root.querySelector('[data-catalog-retry]').hidden = busy || !text;
    root.querySelector('[data-catalog-results]')?.toggleAttribute('data-catalog-busy',busy);
    if (!busy) root.querySelectorAll('[data-filter-pending]').forEach(button=>button.removeAttribute('data-filter-pending'));
  }

  function apply(root, next, url, options) {
    const before = bounds(root);
    const previousSearch = root.querySelector('[data-catalog-search] input[type=search]');
    const restoreSearch = previousSearch && (document.activeElement === previousSearch || options.source==='search');
    const caret = restoreSearch ? [previousSearch.selectionStart,previousSearch.selectionEnd] : [];
    const paperFilter = !options.pop && options.source==='paper-type';
    if (paperFilter) before.delete('type');
    if (!paperFilter) retain(root);
    for (const [index,selector] of parts.entries()) {
      const current = root.querySelector(selector);
      const incoming = next.parts[index];
      if (paperFilter && index<2) continue;
      if (paperFilter && selector==='[data-catalog-tools]') {
        const active = incoming.querySelector('[data-catalog-paper-filter] [aria-current]');
        for (const button of current.querySelectorAll('[data-catalog-paper-filter] button')) {
          if (button.value === active?.value) button.setAttribute('aria-current','true');
          else {button.removeAttribute('aria-current');button.querySelector('.catalog-indicator')?.remove();}
        }
        for (const selector of ['[data-catalog-search]','[data-catalog-filter]','[data-catalog-paper-filter]']) {
          const form = current.querySelector(selector);
          if (!form) continue;
          form.querySelectorAll('input[type=hidden]').forEach(input=>input.remove());
          form.prepend(...incoming.querySelectorAll(`${selector} input[type=hidden]`));
        }
        const count = current.querySelector('.exam-count strong');
        count.textContent = incoming.querySelector('.exam-count strong').textContent;
        const sortLinks = incoming.querySelectorAll('.sort-options a');
        current.querySelectorAll('.sort-options a').forEach((link,i)=>{link.href=sortLinks[i].href;});
        const reset = current.querySelector('.catalog-reset');
        const nextReset = incoming.querySelector('.catalog-reset');
        if (reset && nextReset) reset.href=nextReset.href;
        else if (reset) reset.remove();
        else if (nextReset) current.querySelector('.catalog-refine').append(nextReset);
      } else {
        if (paperFilter && selector==='[data-catalog-results]') {
          const remaining = Math.ceil(document.documentElement.clientHeight - current.getBoundingClientRect().top);
          if (remaining > 0) incoming.style.minBlockSize = remaining + 'px';
        }
        current.replaceWith(incoming);
      }
    }
    root.dataset.stage = next.stage;
    root.dataset.catalogLayout = next.layout;
    root.toggleAttribute('data-vocabulary-catalog',url.pathname.endsWith('/words'));
    root.dataset.catalogUrl = key(url);
    document.title = next.title;
    const links = new Map(next.nav.map(link=>[link.key,link]));
    for (const item of document.querySelectorAll(railLinks)) {
      const state = links.get(item.dataset.studyNav);
      if (!state) continue;
      item.setAttribute('href',state.href);
      if (state.current) item.setAttribute('aria-current',state.current);
      else item.removeAttribute('aria-current');
    }
    if (!options.pop && key(new URL(location.href)) !== key(url)) {
      if (paperFilter) history.replaceState(history.state,'',url.href);
      else history.pushState(null,'',url.href);
    }
    if (options.pop) scrollTo({top:next.top,behavior:'instant'});
    else if (!paperFilter && root.getBoundingClientRect().top<0) scrollTo({top:scrollY+root.getBoundingClientRect().top-16,behavior:'instant'});
    document.dispatchEvent(new Event('deyan:course-page'));
    indicators(root,before);
    const results = root.querySelector('[data-catalog-results]');
    const narrow = matchMedia('(max-width: 640px)').matches;
    if (!motion.matches) {
      if (paperFilter) {
        results.animate?.([{opacity:0},{opacity:1}],{duration:155,easing:'ease-out'});
      } else results.animate?.([
        {opacity:.42,transform:narrow ? 'translateY(7px)' : `translateX(${options.direction * 28}px)`},
        {opacity:1,transform:'none'}
      ],{duration:245,easing:'cubic-bezier(.22,1,.36,1)'});
    }
    if (restoreSearch && !options.pop) {
      const search = root.querySelector('[data-catalog-search] input[type=search]');
      search?.focus({preventScroll:true});
      if (caret[0]!==null) search?.setSelectionRange(...caret);
    } else if (options.group && !options.pop) {
      root.querySelector(`[data-catalog-group="${options.group}"] [aria-current]`)?.focus({preventScroll:true});
    } else if (options.source==='sort') root.querySelector('.catalog-sort summary')?.focus({preventScroll:true});
    else if (options.source==='filter') root.querySelector('.catalog-filter summary')?.focus({preventScroll:true});
  }

  async function load(root, url, options = {}) {
    if (!root?.isConnected || !eligible(url)) return;
    clearTimeout(typing);
    pending?.controller.abort();
    pending = null;
    retry = null;
    if (root.dataset.catalogUrl === key(url)) {feedback(root);return;}
    const controller = new AbortController();
    const job = pending = {controller,root,source:options.source,url:key(url)};
    const settings = {direction:1,...options};
    root.toggleAttribute('data-paper-filtering',options.source==='paper-type');
    root.querySelectorAll('[data-catalog-paper-filter] button').forEach(button=>
      button.toggleAttribute('data-filter-pending',options.source==='paper-type' && button.value===(url.searchParams.get('type')||'')));
    feedback(root,document.documentElement.lang==='en'?'Updating…':'正在更新…',true);
    const timer = setTimeout(()=>controller.abort('timeout'),9000);
    try {
      const saved = options.pop && cache.get(key(url));
      let next = saved;
      if (!next) {
        const response = await fetch(url,{cache:'no-store',signal:controller.signal,headers:{Accept:'text/html'}});
        if (response.redirected) {
          if (pending===job) location.assign(response.url);
          return;
        }
        if (!response.ok) throw new Error('Catalog unavailable');
        const doc = new DOMParser().parseFromString(await response.text(),'text/html');
        const incoming = doc.querySelector(view);
        if (!incoming || doc.documentElement.dataset.studyUser !== document.documentElement.dataset.studyUser) throw new Error('Catalog missing');
        next = snapshot(incoming,doc,true);
        if (!next.parts.every(Boolean)) throw new Error('Catalog parts missing');
      }
      if (!root.isConnected || pending!==job || controller.signal.aborted) return;
      if (settings.source==='paper-type' && !motion.matches) {
        const list = root.querySelector('[data-catalog-results]');
        list.getAnimations?.().forEach(animation=>animation.cancel());
        const fade = list.animate?.([{opacity:1},{opacity:0}],{duration:115,fill:'forwards',easing:'ease-in'});
        if (fade) {
          const cancel = () => fade.cancel();
          controller.signal.addEventListener('abort',cancel,{once:true});
          await fade.finished.catch(()=>{});
          controller.signal.removeEventListener('abort',cancel);
          if (!root.isConnected || pending!==job || controller.signal.aborted) {fade.cancel();return;}
        }
      }
      // Clear before mounting because the shared course-page event can run synchronously.
      pending = null;
      feedback(root);
      apply(root,next,url,settings);
    } catch {
      if (!root.isConnected || (pending && pending!==job) ||
          (controller.signal.aborted && controller.signal.reason!=='timeout')) return;
      retry = () => load(root,url,options);
      feedback(root,document.documentElement.lang==='en'?'Update failed. Showing the previous results.':'更新失败，仍显示上一次结果。');
    } finally {
      clearTimeout(timer);
      if (pending===job) pending = null;
    }
  }

  function start(root) {
    if (!root || root.dataset.catalogUrl) return;
    root.dataset.catalogUrl = key(new URL(location.href));
    root.classList.add('catalog-enhanced');
    indicators(root);
  }
  function reconcile() {
    const root = document.querySelector(view);
    const url = new URL(location.href);
    if (pending && !pending.root.isConnected) {
      pending.controller.abort();
      pending = null;
    }
    if (!root || !eligible(url)) return;
    start(root);
    if (root.dataset.catalogUrl !== key(url)) {
      if (pending?.url!==key(url)) load(root,url,{pop:true,direction:-1});
    } else if (pending?.root===root && pending.url!==key(url)) {
      pending.controller.abort();
      pending = null;
      feedback(root);
    }
  }

  function submit(form, source, submitter) {
    const root = form.closest(view);
    if (!root) return;
    const url = new URL(form.action);
    const data = new FormData(form);
    if (submitter?.name) data.set(submitter.name,submitter.value);
    if (source==='paper-type') {
      const search = root.querySelector('[data-catalog-search] input[type=search]');
      if (search) data.set('q',search.value);
    }
    for (const [name,value] of data) {
      const cleaned = name==='q' ? value.trim() : value;
      if (cleaned && !(name==='scope' && cleaned==='public')) url.searchParams.set(name,cleaned);
    }
    if (submitter && source==='search' && form.dataset.searchTrack && url.searchParams.has('q')) {
      fetch(form.dataset.searchTrack,{method:'POST',headers:{'X-CSRF-Token':form.dataset.csrf},
        body:new URLSearchParams({q:url.searchParams.get('q'),stage:data.get('stage')}),keepalive:true}).catch(()=>{});
    }
    const buttons = source==='paper-type' ? [...form.querySelectorAll('button')] : [];
    const direction = buttons.length ? Math.sign(buttons.indexOf(submitter)-buttons.indexOf(form.querySelector('[aria-current]'))) : 0;
    load(root,url,{source,direction,group:form.dataset.catalogGroup});
  }

  document.addEventListener('click',event => {
    if (event.defaultPrevented || event.button!==0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const root = document.querySelector(view);
    if (!root) return;
    if (event.target.closest('[data-catalog-retry]')) {retry?.();return;}
    const link = event.target.closest('a[data-catalog-link],.study-links a[data-study-nav]');
    if (!link) return;
    const url = new URL(link.href);
    if (!eligible(url)) return;
    event.preventDefault();
    const nav = link.closest('[data-catalog-group]');
    const links = nav && Array.from(nav.querySelectorAll('a'));
    const direction = nav ? Math.sign(links.indexOf(link)-links.indexOf(nav.querySelector('[aria-current]'))) : 0;
    const source = link.closest('.catalog-sort') ? 'sort' : 'link';
    load(root,url,{direction,source,group:nav?.dataset.catalogGroup});
  });
  document.addEventListener('submit',event => {
    const form = event.target;
    if (!form.matches('[data-catalog-search],[data-catalog-filter],[data-catalog-paper-filter]')) return;
    event.preventDefault();
    if (form.matches('[data-catalog-paper-filter]')) {
      submit(form,'paper-type',event.submitter);
      return;
    }
    submit(form,form.matches('[data-catalog-search]') ? 'search' : 'filter',event.submitter || form.querySelector('button[type=submit]'));
  });
  function queueSearch(event) {
    const input = event.target;
    if (!input.matches('[data-catalog-search] input[type=search]')) return;
    clearTimeout(typing);
    if (pending?.source==='search') {
      pending.controller.abort();
      pending = null;
      feedback(input.closest(view));
    }
    if (!event.isComposing) typing = setTimeout(()=>{if (input.isConnected) submit(input.form,'search');},320);
  }
  document.addEventListener('input',queueSearch);
  document.addEventListener('compositionend',queueSearch);
  document.addEventListener('change',event => {
    const select = event.target;
    if (select.matches('[data-catalog-filter] select')) submit(select.form,'filter');
  });
  document.addEventListener('deyan:course-page',reconcile);
  addEventListener('popstate',reconcile);
  start(document.querySelector(view));
})();

(() => {
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  const state = new WeakMap();
  function hints(advance=false) {
    for (const form of document.querySelectorAll('[data-search-hints]')) {
      const input = form.querySelector('[type=search]');
      if (!input || input.value || document.activeElement===input || !form.getClientRects().length) continue;
      if (!state.has(form)) state.set(form,{entries:JSON.parse(form.dataset.searchHints),index:0});
      const data = state.get(form);
      if (!data.entries.length) continue;
      if (advance && !motion.matches) data.index = (data.index+1)%data.entries.length;
      const word = data.entries[data.index];
      input.placeholder = (word.popular?form.dataset.searchPopular:form.dataset.searchSuggest)+word.text;
    }
  }
  document.addEventListener('deyan:course-page',()=>hints());
  document.addEventListener('focusout',event=>{if(event.target.matches('[data-search-hints] input[type=search]')) queueMicrotask(()=>hints());});
  hints();
  setInterval(()=>{if (!document.hidden) hints(true);},3600);
})();

(() => {
  let pending;
  async function showPage(dialog, href) {
    const body = dialog.querySelector('[data-monthly-body]');
    pending?.abort();
    const controller = pending = new AbortController();
    const url = new URL(href, location.href);
    if (url.origin !== location.origin) return;
    url.searchParams.set('fragment','1');
    body.textContent = body.dataset.loading;
    body.setAttribute('aria-busy','true');
    try {
      const response = await fetch(url,{signal:controller.signal});
      if (!response.ok) throw new Error('Rankings unavailable');
      const doc = new DOMParser().parseFromString(await response.text(),'text/html');
      const fragment = doc.querySelector('[data-monthly-fragment]');
      if (!fragment) throw new Error('Rankings missing');
      if (!controller.signal.aborted) {
        body.replaceChildren(document.importNode(fragment,true));
        body.scrollTop = 0;
        dialog.querySelector('header button').focus();
      }
    } catch {
      if (!controller.signal.aborted) body.textContent = body.dataset.error;
    } finally {
      if (pending===controller) {
        body.removeAttribute('aria-busy');
        pending = null;
      }
    }
  }
  document.addEventListener('click',event => {
    if (event.defaultPrevented || event.button!==0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const trigger = event.target.closest('[data-monthly-open]');
    const dialog = document.getElementById('monthly-rankings');
    if (!dialog?.showModal) return;
    if (trigger) {
      event.preventDefault();
      if (!dialog.open) dialog.showModal();
      dialog.onclose = () => {pending?.abort();if(trigger.isConnected) trigger.focus({preventScroll:true});};
      showPage(dialog,trigger.href);
    } else if (dialog.open && event.target===dialog) {
      const bounds = dialog.getBoundingClientRect();
      if (event.clientX<bounds.left || event.clientX>bounds.right || event.clientY<bounds.top || event.clientY>bounds.bottom) dialog.close();
    }
  });
})();
