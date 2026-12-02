/* Account-isolated, versioned persistence. No legacy browser state is imported. */
window.DEYAN_BOOTSTRAP = JSON.parse(document.querySelector('#deyan-bootstrap').textContent);
window.DEYAN_INITIAL_ROUTE = JSON.parse(document.querySelector('#deyan-route').textContent);
window.DeyanStore = (() => {
  const boot = window.DEYAN_BOOTSTRAP;
  const key = 'deyan-outbox-' + (boot.user?.id || 'guest');
  const status = document.querySelector('#sync-status');
  const canonical = value => JSON.stringify(normalize(value));
  function normalize(value) {
    if (Array.isArray(value)) return value.map(normalize);
    if (value && typeof value === 'object') return Object.fromEntries(Object.keys(value).sort().map(key => [key, normalize(value[key])]));
    return value;
  }
  let version = boot.version, queued = null, running = null, timer, blocked = false, closing = false;
  let lastSaved = canonical(boot.state), recovered = null;
  function notice(message, error = false) {
    status.hidden = !message; status.dataset.error = String(error); status.textContent = message;
    if (error && queued) {
      const button = document.createElement('button'); button.textContent = '导出未同步记录'; button.className = 'btn tiny';
      button.onclick = () => {
        const url = URL.createObjectURL(new Blob([JSON.stringify(queued.state)], {type: 'application/json'}));
        const a = document.createElement('a'); a.href = url; a.download = 'deyan-unsynced.json'; a.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      };
      status.append(document.createTextNode(' '), button);
      if (blocked) {
        const reload = document.createElement('button'); reload.className = 'btn tiny'; reload.textContent = '载入账号记录';
        reload.onclick = () => {
          if (!confirm('请先导出需要保留的未同步记录。载入账号记录将放弃本页未同步的修改，是否继续？')) return;
          closing = true; queued = null; localStorage.removeItem(key); location.reload();
        };
        status.append(document.createTextNode(' '), reload);
      }
    }
  }
  function cache() { try { localStorage.setItem(key, JSON.stringify(queued)); } catch (_) {} }
  try {
    const pending = JSON.parse(localStorage.getItem(key) || 'null');
    if (boot.user && pending?.state && typeof pending.state === 'object') {
      queued = pending;
      if (pending.version === version) recovered = pending.state;
      else if (canonical(pending.state) === lastSaved) { queued = null; localStorage.removeItem(key); }
      else { recovered = pending.state; blocked = true; notice('有未同步的旧记录，请导出备份后再继续。', true); }
    }
  } catch (_) {}
  async function send() {
    if (running) return running;
    if (!queued || !boot.user) return true;
    if (blocked) return false;
    running = (async () => {
      while (queued) {
        const sending = queued;
        notice('正在保存学习记录…');
        try {
          const response = await fetch('/api/workspace', {
            method: 'PUT', headers: {'Content-Type': 'application/json', 'X-CSRF-Token': boot.csrf},
            body: JSON.stringify({state: sending.state, version}),
          });
          const result = await response.json();
          if (!response.ok) {
            if ([400, 401, 409, 413].includes(response.status)) blocked = true;
            throw new Error(result.error || '暂时无法保存，请检查网络后重试。');
          }
          version = result.version; lastSaved = canonical(sending.state);
          if (queued === sending) { queued = null; try { localStorage.removeItem(key); } catch (_) {} }
          else { queued.version = version; cache(); }
        } catch (error) {
          notice(error.message || '网络异常，学习记录尚未同步。', true);
          return false;
        }
      }
      notice('已保存到账号');
      setTimeout(() => { if (!queued) notice(''); }, 2200);
      return true;
    })();
    try { return await running; } finally { running = null; }
  }
  const api = {
    initialState() { return recovered || {...boot.state, profile: boot.state.profile || {name: boot.user?.name || '学习者', emoji: '🌿'}}; },
    save(state) {
      if (!boot.user || closing) return;
      const serialized = canonical(state);
      if (serialized === lastSaved && !queued) return;
      queued = {state: JSON.parse(serialized), version}; cache();
      clearTimeout(timer); if (!blocked) timer = setTimeout(send, 650);
    },
    async flush() { clearTimeout(timer); return send(); },
    async logout() {
      if (!await api.flush()) { notice('请先导出未同步记录并解决保存问题，再退出账号。', true); return; }
      try {
        const response = await fetch('/logout', {method: 'POST', headers: {'X-CSRF-Token': boot.csrf}});
        if (!response.ok) throw new Error();
        closing = true;
        localStorage.removeItem('deyan-workspace-' + boot.user.id);
        location.assign('/');
      } catch (_) { notice('退出未完成，请重试。', true); }
    },
  };
  window.addEventListener('online', () => { if (!blocked) send(); });
  window.addEventListener('beforeunload', event => { if (queued) { event.preventDefault(); event.returnValue = ''; } });
  document.addEventListener('visibilitychange', () => { if (document.hidden && queued) send(); });
  if (recovered) setTimeout(send, 1000);
  return api;
})();
