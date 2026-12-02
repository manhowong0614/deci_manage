(() => {
  const html = document.documentElement;
  const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
  const mouse = matchMedia('(hover: hover) and (pointer: fine)');
  const linkSelector = 'a[data-course-link]';
  const navSelector = '.club-nav-links a, .study-links a[data-study-nav]';
  const coursePath = /^(?:\/courses\/(?:junior|senior)|\/learn\/banks\/items\/[0-9]+)$/;
  const homePaths = new Set(['/', '/learn/', '/learn', '/courses']);
  const prefetched = new Map();
  let activeTransition, originPage, detailPage, hoverTimer, busy = false, revision = 0;

  function prepare(url) {
    if (!coursePath.test(new URL(url).pathname)) return Promise.resolve(null);
    const cached = prefetched.get(url);
    if (cached && performance.now() - cached.at < 5000) return cached.pending;
    const pending = fetch(url, {signal: AbortSignal.timeout(2500)}).then(async response => {
      if (!response.ok || response.redirected) return null;
      const page = new DOMParser().parseFromString(await response.text(), 'text/html');
      const destination = new URL(url).pathname.startsWith('/learn/') ? '.pack-page' : '.club-course-overview';
      if (page.documentElement.dataset.studyUser !== html.dataset.studyUser
          || !page.querySelector('#main ' + destination)) return null;
      return page;
    }).catch(() => null);
    prefetched.delete(url);
    if (prefetched.size >= 4) prefetched.delete(prefetched.keys().next().value);
    prefetched.set(url, {at:performance.now(), pending});
    return pending;
  }

  function fromCourseList(link) {
    const url = new URL(link.href);
    const origin = url.searchParams.get('origin');
    const current = location.pathname + location.search;
    // A continuously loaded card may belong to a later server page.
    if (link.closest('[data-paged-list="bank"]') && origin && origin !== current && coursePath.test(url.pathname)) {
      url.searchParams.set('origin',current);
    }
    return url;
  }

  function readPage(doc, url) {
    return {main:doc.querySelector('#main'), title:doc.title, url, top:0,
      navigation:[...doc.querySelectorAll(navSelector)].map(link => ({
        active:link.getAttribute('aria-current'), href:link.getAttribute('href'),
      }))};
  }

  function replacePage(page, restoreFocus) {
    document.getElementById('main').replaceWith(page.main);
    document.title = page.title;
    document.querySelectorAll(navSelector).forEach((link, i) => {
      const state = page.navigation[i];
      if (!state) return;
      link.setAttribute('href', state.href);
      if (state.active) link.setAttribute('aria-current', state.active);
      else link.removeAttribute('aria-current');
    });
    scrollTo({top:page.top, behavior:'instant'});
    const focus = restoreFocus || page.main.querySelector('h1') || page.main;
    if (!restoreFocus) focus.setAttribute('tabindex', '-1');
    focus.focus({preventScroll:true});
    document.dispatchEvent(new Event('deyan:course-page'));
  }

  async function animate(update, opening) {
    activeTransition?.skipTransition();
    if (reducedMotion.matches || !document.startViewTransition) {
      html.removeAttribute('data-course-motion');
      update();
      return;
    }
    html.setAttribute('data-course-motion', opening ? 'open' : 'return');
    const transition = document.startViewTransition(update);
    activeTransition = transition;
    transition.ready.catch(() => {});
    try {
      await transition.updateCallbackDone;
    } finally {
      const clean = () => {
        if (activeTransition !== transition) return;
        activeTransition = null;
        html.removeAttribute('data-course-motion');
      };
      transition.finished.then(clean, clean);
    }
  }

  function courseLink(target) {
    return target.closest(linkSelector);
  }
  function canAnimate() {
    return Boolean(document.startViewTransition && !reducedMotion.matches
      && (homePaths.has(location.pathname) || document.querySelector('#main .pack-catalog'))
      && !location.hash.startsWith('#/'));
  }
  document.addEventListener('pointerover', event => {
    const link = courseLink(event.target);
    if (link && canAnimate() && !link.contains(event.relatedTarget)) {
      clearTimeout(hoverTimer);
      hoverTimer = setTimeout(() => prepare(fromCourseList(link).href), 120);
    }
  });
  document.addEventListener('pointerout', event => {
    const link = courseLink(event.target);
    if (link && !link.contains(event.relatedTarget)) clearTimeout(hoverTimer);
  });
  document.addEventListener('focusin', event => {
    const link = courseLink(event.target);
    if (link && canAnimate()) prepare(fromCourseList(link).href);
  });
  document.addEventListener('pointermove', event => {
    if (event.pointerType !== 'mouse' || reducedMotion.matches || !mouse.matches) return;
    const link = courseLink(event.target);
    if (!link) return;
    const rect = link.getBoundingClientRect();
    const clamp = value => Math.max(0, Math.min(1, value));
    const x = clamp((event.clientX - rect.left) / rect.width);
    const y = clamp((event.clientY - rect.top) / rect.height);
    link.style.setProperty('--light-x', `${x * 100}%`);
    link.style.setProperty('--light-y', `${y * 100}%`);
    link.style.setProperty('--tilt-x', `${(0.5 - y) * 10}deg`);
    link.style.setProperty('--tilt-y', `${(x - 0.5) * 12}deg`);
  });

  document.addEventListener('click', async event => {
    if (event.defaultPrevented || event.button !== 0
        || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const back = event.target.closest('a[data-course-return]');
    if (back && back.href.split('#')[0] === originPage?.url.split('#')[0] && location.href === detailPage?.url) {
      event.preventDefault();
      history.back();
      return;
    }
    const link = courseLink(event.target);
    if (!link || !canAnimate()) return;
    const url = fromCourseList(link);
    if (url.origin !== location.origin || !coursePath.test(url.pathname)) return;
    event.preventDefault();
    if (busy) return;
    busy = true;
    const from = location.href;
    const token = ++revision;
    link.setAttribute('data-course-pressed', '');
    try {
      const page = await prepare(url.href);
      prefetched.delete(url.href);
      if (token !== revision || location.href !== from || !link.isConnected) return;
      if (!page) {
        location.assign(url.href);
        return;
      }
      originPage = readPage(document, from);
      originPage.top = scrollY;
      originPage.trigger = link;
      detailPage = readPage(page, url.href);
      detailPage.main = document.importNode(detailPage.main, true);
      await animate(() => {
        if (token !== revision) return;
        history.scrollRestoration = 'manual';
        history.pushState(null, '', url.href);
        replacePage(detailPage);
      }, true);
    } catch {
      if (token === revision) location.assign(url.href);
    } finally {
      link.removeAttribute('data-course-pressed');
      busy = false;
    }
  });

  window.addEventListener('popstate', () => {
    ++revision;
    if (!originPage) return;
    const base = location.href.split('#')[0];
    const page = [originPage, detailPage].find(candidate => candidate?.url.split('#')[0] === base);
    if (!page) {
      if (coursePath.test(location.pathname) || document.querySelector('.club-course-overview,.pack-page')) location.reload();
      return;
    }
    if (page.main === document.getElementById('main')) return;
    const outgoing = page === originPage ? detailPage : originPage;
    outgoing.top = scrollY;
    const token = revision;
    animate(() => {
      if (token === revision) replacePage(page, page.trigger);
    }, page === detailPage).catch(() => location.reload());
  });
})();
