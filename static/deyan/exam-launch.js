(() => {
  let launching = false;
  let wanted = document.body.classList.contains('exam-immersive');
  let native = Boolean(document.fullscreenElement);
  const startForm = document.querySelector('[data-exam-start]');
  const problem = /^#question-(\d+)$/.exec(location.hash);
  if (startForm && problem) startForm.elements.question.value = problem[1];

  function presentation(immersive) {
    wanted = immersive;
    if (!document.body.classList.contains('exam-paper')) return;
    document.body.classList.toggle('exam-immersive',immersive);
    for (const button of document.querySelectorAll('[data-exam-fullscreen]')) {
      button.hidden = false;
      button.textContent = immersive ? '退出全屏' : '进入全屏';
      button.setAttribute('aria-pressed',String(immersive));
    }
  }
  function tryFullscreen() {
    if (!document.fullscreenElement && document.fullscreenEnabled) {
      document.documentElement.requestFullscreen?.().catch(()=>{});
    }
  }
  document.addEventListener('fullscreenchange',() => {
    const previous = native;
    native = Boolean(document.fullscreenElement);
    if (native || previous) presentation(native);
  });
  presentation(wanted || native);

  function loadStyle(url) {
    if ([...document.querySelectorAll('link[rel=stylesheet]')].some(link=>link.href===url)) return Promise.resolve();
    return new Promise((resolve,reject)=>{
      const link = document.createElement('link');
      link.rel = 'stylesheet';
      link.href = url;
      link.onload = resolve;
      link.onerror = reject;
      document.head.append(link);
    });
  }
  function loadScript(url) {
    return new Promise((resolve,reject)=>{
      const script = document.createElement('script');
      script.src = url;
      script.onload = resolve;
      script.onerror = reject;
      document.head.append(script);
    });
  }

  async function launch(url, data, trigger, fallback) {
    launching = true;
    presentation(true);
    // The request must happen inside the original click or submit gesture.
    // Keeping this document alive preserves fullscreen while the server opens the sitting.
    tryFullscreen();
    trigger.setAttribute('aria-busy','true');
    let target = fallback;
    try {
      const response = await fetch(url,data ? {method:'POST',body:data} : {});
      const received = performance.now();
      if (!response.ok || new URL(response.url).origin!==location.origin) throw new Error();
      target = response.url;
      const parsed = new DOMParser().parseFromString(await response.text(),'text/html');
      const main = parsed.querySelector('#main');
      if (!main?.querySelector('[data-exercise]') || !parsed.body.classList.contains('exam-paper') ||
          parsed.documentElement.dataset.studyUser!==document.documentElement.dataset.studyUser) throw new Error();
      const assets = (selector,attribute) => Array.from(parsed.querySelectorAll(selector),el=>{
        const asset = new URL(el.getAttribute(attribute),target);
        if (asset.origin!==location.origin) throw new Error();
        return asset.href;
      });
      await Promise.all(assets('[data-paper-style]','href').map(loadStyle));
      const requested = data?.get('question');
      const next = new URL(target);
      if (requested && /^\d+$/.test(requested)) next.hash = 'question-'+requested;
      else if (new URL(fallback,location.href).hash.match(/^#question-\d+$/)) next.hash = new URL(fallback,location.href).hash;
      history.pushState(null,'',next);
      document.title = parsed.title;
      document.getElementById('main').replaceWith(main);
      document.body.classList.add('exam-paper');
      document.body.classList.toggle('timed-study',parsed.body.classList.contains('timed-study'));
      presentation(wanted);
      window.scrollTo(0,0);
      const timed = main.querySelector('[data-timed-exam]');
      if (timed) timed.dataset.remaining = Math.max(0,Number(timed.dataset.remaining)-(performance.now()-received));
      for (const script of assets('[data-paper-script]','src')) await loadScript(script);
      const heading = main.querySelector('h1');
      if (heading) {
        heading.tabIndex = -1;
        heading.focus({preventScroll:true});
      }
      window.addEventListener('popstate',event=>{
        if (location.pathname===next.pathname) return;
        event.stopImmediatePropagation();
        location.reload();
      },{capture:true});
    } catch {
      // The regular URL resumes any server-side sitting already created.
      location.assign(target);
    } finally {
      launching = false;
      trigger.removeAttribute('aria-busy');
    }
  }

  document.addEventListener('click',event=>{
    if (event.target.closest('[data-exam-fullscreen]')) {
      if (wanted) {
        presentation(false);
        if (document.fullscreenElement) document.exitFullscreen().catch(()=>{});
      } else {
        presentation(true);
        tryFullscreen();
      }
      return;
    }
    const link = event.target.closest('a[data-launch-exam]');
    if (!link || event.defaultPrevented || event.button!==0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    if (launching) return;
    const endpoint = link.dataset.examStartUrl;
    const form = endpoint ? new FormData() : null;
    if (form) form.set('csrf_token',document.querySelector('meta[name=csrf-token]').content);
    launch(endpoint||link.href,form,link,link.href);
  });
  if (startForm) startForm.addEventListener('submit',event=>{
    event.preventDefault();
    if (!launching) launch(startForm.action,new FormData(startForm),event.submitter||startForm,location.href);
  });
  document.addEventListener('keydown',event=>{
    if (event.key==='Escape' && !event.defaultPrevented && wanted && !document.fullscreenElement &&
        document.body.classList.contains('exam-paper') && !document.querySelector('dialog[open]')) presentation(false);
  });
})();
