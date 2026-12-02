(() => {
  const main = document.getElementById('main');
  if (!main || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const workspace = path => /^\/learn(?:\/|\/(?:mine|notes|records|courses|banks\/(?:specials|papers|words)))?\/?$/.test(path);
  function arrive() {
    main.classList.add('study-page-arriving');
    main.addEventListener('animationend', () => main.classList.remove('study-page-arriving'), {once:true});
  }
  if (document.referrer) {
    const referrer = new URL(document.referrer);
    if (referrer.origin === location.origin && workspace(referrer.pathname) &&
        workspace(location.pathname) && referrer.pathname !== location.pathname) arrive();
  }
  addEventListener('pageshow', event => { if (event.persisted && workspace(location.pathname)) arrive(); });
})();
