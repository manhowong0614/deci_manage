(() => {
  let activePanel, dispose;

  function attach(panel) {
    const english = document.documentElement.lang === 'en';
    const t = (zh, en) => english ? en : zh;
    const image = panel.querySelector('#qr-image');
    const placeholder = panel.querySelector('#qr-placeholder');
    const status = panel.querySelector('#qr-status');
    const refresh = panel.querySelector('#qr-refresh');
    const csrf = document.querySelector('meta[name="csrf-token"]').content;
    let generation = 0;
    let timer, request;

    function stop() {
      ++generation;
      clearTimeout(timer);
      request?.abort();
    }

    function showError(message) {
      image.hidden = true;
      placeholder.hidden = false;
      placeholder.textContent = t("请刷新二维码", "Refresh the QR code");
      status.textContent = message;
      refresh.hidden = false;
    }
    async function post(url, signal, fields = {}) {
      const response = await fetch(url, {
        method: 'POST', credentials: 'same-origin', cache: 'no-store',
        headers: {'X-CSRF-Token': csrf}, body: new URLSearchParams(fields),
        signal: AbortSignal.any([signal, AbortSignal.timeout(12000)])
      });
      return response.json();
    }
    function follow(data) {
      if (data.status !== 'authenticated' && data.status !== 'first_login') return false;
      window.location.assign(data.next);
      return true;
    }
    async function start() {
      stop();
      request = new AbortController();
      const signal = request.signal;
      const current = generation;
      refresh.hidden = true;
      image.hidden = true;
      placeholder.hidden = false;
      placeholder.textContent = t("正在申请二维码…", "Requesting a QR code…");
      try {
        const issued = await post(panel.dataset.start, signal);
        if (current !== generation || follow(issued)) return;
        if (!issued.image) return showError((!english && issued.error) || t("暂时无法获取二维码。", "Could not request a QR code."));
        const expires = Date.now() + issued.expires_in * 1000;
        image.onload = () => {
          if (current !== generation) return;
          image.hidden = false;
          placeholder.hidden = true;
        };
        image.onerror = () => {
          if (current !== generation) return;
          stop();
          showError(t("二维码图片加载失败，请刷新重试。", "The QR code image did not load. Refresh to try again."));
        };
        image.src = issued.image;
        status.textContent = t("首次扫码，请在微信中确认关注公众号。已关注可直接扫码。", "Scan with WeChat. If this is your first time, confirm that you want to follow the account.");
        refresh.hidden = false;
        async function poll() {
          if (generation !== current) return;
          if (Date.now() >= expires) return showError(t("二维码已过期。", "The QR code has expired."));
          if (!document.hidden) {
            try {
              const result = await post(panel.dataset.status, signal, {scene: issued.scene});
              if (generation !== current || follow(result)) return;
              if (result.status === 'expired') return showError(t("二维码已失效。", "The QR code is no longer valid."));
              if (result.error) return showError(t(result.error, "WeChat could not verify this sign-in. Refresh the QR code."));
              status.textContent = t("等待微信扫码。首次使用请在微信中确认关注。", "Waiting for your scan. First-time users should confirm in WeChat.");
            } catch {
              if (generation === current) status.textContent = t("正在重新连接，扫码结果会自动更新。", "Reconnecting. This page will update automatically.");
            }
          }
          if (generation === current) timer = setTimeout(poll, 2200);
        }
        timer = setTimeout(poll, 1500);
      } catch {
        if (generation === current) showError(t("暂时无法连接微信，请稍后再试。", "Could not reach WeChat. Try again shortly."));
      }
    }
    refresh.addEventListener('click', start);
    start();
    return () => {
      stop();
      refresh.removeEventListener('click', start);
      image.onload = image.onerror = null;
    };
  }

  function reset() {
    dispose?.();
    activePanel = dispose = null;
  }

  function mount() {
    const panel = document.getElementById('wechat-login');
    if (activePanel === panel) return;
    reset();
    if (panel) {
      activePanel = panel;
      dispose = attach(panel);
    }
  }

  document.addEventListener('deyan:auth-panel', mount);
  window.addEventListener('pagehide', reset);
  window.addEventListener('pageshow', event => { if (event.persisted) mount(); });
  mount();
})();
