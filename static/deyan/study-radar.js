(() => {
  const root = document.querySelector('.study-radar');
  if (!root) return;

  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  function countUp(node) {
    const end = Number(node.dataset.radarCount);
    if (motion.matches || !Number.isFinite(end) || end < 1) return;
    const start = performance.now();
    node.textContent = '0';
    function tick(now) {
      const fraction = Math.min(1, (now - start) / 720);
      node.textContent = String(motion.matches ? end : Math.round(end * (1 - (1 - fraction) ** 3)));
      if (!motion.matches && fraction < 1) requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
  }
  if (!motion.matches && 'IntersectionObserver' in window) {
    const observer = new IntersectionObserver(entries => {
      for (const {target, isIntersecting} of entries) {
        if (!isIntersecting) continue;
        observer.unobserve(target);
        target.classList.replace('radar-wait', 'radar-in');
        target.querySelectorAll('[data-radar-count]').forEach(countUp);
      }
    }, {threshold: .04});
    root.querySelectorAll('[data-radar-reveal]').forEach(panel => {
      panel.classList.add('radar-wait');
      observer.observe(panel);
    });
  }
  const calendar = root.querySelector('[data-radar-scroll]');
  if (calendar && calendar.scrollWidth > calendar.clientWidth) calendar.scrollLeft = calendar.scrollWidth;

  const feed = root.querySelector('[data-activity-endpoint]');
  if (!feed || !window.fetch) return;
  const status = feed.querySelector('[data-activity-status]');
  let pending;
  function filters(value) {
    for (const item of feed.querySelectorAll('[data-activity-filter]')) {
      if (item.dataset.activityFilter === value) item.setAttribute('aria-current', 'true');
      else item.removeAttribute('aria-current');
    }
  }
  async function load(url, {push = false} = {}) {
    const current = feed.querySelector('[data-activity-content]');
    pending?.abort();
    const controller = new AbortController();
    pending = controller;
    const requestUrl = new URL(feed.dataset.activityEndpoint, location.origin);
    requestUrl.search = url.search;
    current.setAttribute('aria-busy', 'true');
    status.hidden = true;
    try {
      const response = await fetch(requestUrl, {signal: controller.signal, headers: {'Accept': 'text/html'}});
      if (response.redirected) { location.assign(url.href); return; }
      if (!response.ok) throw new Error('Could not load activity');
      const parsed = new DOMParser().parseFromString(await response.text(), 'text/html');
      const incoming = parsed.querySelector('[data-activity-content]');
      if (controller.signal.aborted) return;
      if (!incoming) throw new Error('Activity markup was missing');
      current.replaceWith(incoming);
      filters(incoming.dataset.filter);
      incoming.querySelectorAll('[data-event-key]').forEach(item => item.classList.add('is-new'));
      if (push && url.href !== location.href) history.pushState(null, '', url.href);
    } catch (error) {
      if (controller.signal.aborted) return;
      status.textContent = '学习记录暂时加载失败，请重试。';
      status.hidden = false;
    } finally {
      if (pending === controller) {
        pending = null;
        current.removeAttribute('aria-busy');
      }
    }
  }
  feed.addEventListener('click', event => {
    const link = event.target.closest('[data-activity-filter]');
    if (!link || event.defaultPrevented || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    load(new URL(link.href), {push:true});
  });
  addEventListener('popstate', () => load(new URL(location.href)));
})();
