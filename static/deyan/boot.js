/* Restore the requested school section after sign-in. */
(() => {
  function loadStudy() {
    if (window.DEYAN_INITIAL_ROUTE === 'welcome' && !location.hash.startsWith('#/')) return;
    window.removeEventListener('hashchange', loadStudy);
    const section = location.hash.match(/^#\/([A-Za-z0-9_-]+(?:\/[A-Za-z0-9_-]+)*)$/)?.[1];
    if (!window.DEYAN_BOOTSTRAP.user && section && section.length <= 250 && !['welcome','login','home'].includes(section)) {
      location.replace('/login?' + new URLSearchParams({section}));
      return;
    }
    const script = document.createElement('script');
    script.src = '/static/deyan/learning.js?v=6';
    script.onerror = () => {
      document.querySelector('#main').insertAdjacentHTML('afterbegin', '<p role="alert">学习页面载入失败，请刷新重试。</p>');
    };
    document.body.append(script);
  }
  window.addEventListener('hashchange', loadStudy);
  loadStudy();
})();
