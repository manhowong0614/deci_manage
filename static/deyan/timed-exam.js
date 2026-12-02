(() => {
  const form = document.querySelector('[data-timed-exam]');
  if (!form) return;
  const sectionSheet = form.hasAttribute('data-paper-answer-sheet');
  const clock = document.querySelector('[data-exam-clock]');
  const status = document.querySelector('[data-exam-save-status]');
  const workspace = document.querySelector('[data-timed-workspace]');
  const bar = document.querySelector('[data-exam-timebar]');
  const endFromServer = remaining => performance.now() + Math.max(0,remaining);
  let deadline = endFromServer(Number(form.dataset.remaining));
  let pendingSave, timeout, closing = false, finished = false, conflict = false, checking = false;
  const remaining = () => deadline - performance.now();
  const snapshots = () => JSON.stringify(Array.from(new FormData(form)).filter(([key]) => key.startsWith('answer_')));
  let stored = snapshots();

  function label(ms) {
    const total = Math.max(0,Math.ceil(ms/1000));
    const pad = n => String(n).padStart(2,'0');
    return `${pad(Math.floor(total/3600))}:${pad(Math.floor(total/60)%60)}:${pad(total%60)}`;
  }
  function lock(value) {
    for (const area of workspace.querySelectorAll('.answer-desk,[data-question-sheet],.exam-quick-jump')) area.inert = value;
    bar.querySelector('[type="submit"]').disabled = value;
  }
  function updateClock(ms) {
    clock.textContent = label(ms);
    clock.classList.toggle('exam-clock-low',ms<=300000);
  }
  function complete(url) {
    finished = true;
    clearTimeout(timeout);
    if (document.fullscreenElement) document.exitFullscreen().catch(()=>{});
    location.replace(url);
  }
  async function request(url, data, keepalive=false) {
    const response = await fetch(url,{method:'POST',body:data,headers:{Accept:'application/json'},keepalive});
    const reply = await response.json();
    if (reply.result) {
      complete(reply.result);
      return null;
    }
    if (response.status===409 && reply.reload) {
      conflict = true;
      status.textContent = reply.error;
    }
    if (!response.ok) throw new Error(reply.error || '请求失败');
    deadline = endFromServer(reply.remaining_ms);
    return reply;
  }
  function save(background=false) {
    clearTimeout(timeout);
    if (closing || finished || conflict || pendingSave || remaining()<=0) return pendingSave;
    const snapshot = snapshots();
    if (stored===snapshot) return;
    const payload = new FormData(form);
    const keepalive = background && new TextEncoder().encode(snapshot).length < 55000;
    status.textContent = '正在保存答案…';
    pendingSave = request(form.dataset.saveUrl,payload,keepalive).then(reply => {
      if (!reply) return;
      form.elements.exam_revision.value = reply.revision;
      stored = snapshot;
      status.textContent = sectionSheet ? '答案已保存' : '答案已保存 · 可任选题号';
    }).catch(() => {
      if (!conflict) status.textContent = '暂未保存，联网后会自动重试。';
    }).finally(() => {
      pendingSave = undefined;
      if (!closing && !finished && !conflict && stored!==snapshots()) timeout = setTimeout(save,900);
    });
    return pendingSave;
  }
  async function checkDeadline(expired) {
    if (checking || finished || (closing && !expired)) return;
    checking = true;
    if (expired) {
      closing = true;
      lock(true);
      status.textContent = '时间到，正在提交已保存的答案…';
      clearTimeout(timeout);
    }
    const token = new FormData();
    token.set('csrf_token',form.elements.csrf_token.value);
    try {
      const reply = await request(form.dataset.expireUrl,token);
      if (reply && expired) {
        closing = false;
        lock(false);
        status.textContent = sectionSheet ? '作答会自动保存' : '作答会自动保存 · 可任选题号';
        save();
      }
    } catch {
      if (expired) status.textContent = '时间已到，正在等待联网确认自动交卷。';
    } finally {
      checking = false;
    }
  }
  let lastCheck = performance.now();
  let nextExpireCheck = 0;
  function tick() {
    if (finished) return;
    const ms = remaining();
    updateClock(ms);
    const now = performance.now();
    if (ms<=0 && now>=nextExpireCheck) {
      nextExpireCheck = now+2000;
      checkDeadline(true);
    } else if (!document.hidden && now-lastCheck>=15000) {
      lastCheck = now;
      checkDeadline(false);
    }
  }
  form.addEventListener('input',event => {
    if (!event.target.name?.startsWith('answer_')) return;
    clearTimeout(timeout);
    timeout = setTimeout(save,250);
  });
  form.addEventListener('submit',async event => {
    event.preventDefault();
    if (closing || finished || conflict) return;
    if (remaining()<=0) { checkDeadline(true); return; }
    const blanks = form.querySelectorAll('[data-question]').length-Number(form.dataset.answered);
    if (!window.confirm(blanks ? `还有 ${blanks} ${sectionSheet ? '个部分未填写' : '道题未答完'}，确定交卷吗？` : '确定提交这份答卷吗？')) return;
    closing = true;
    lock(true);
    clearTimeout(timeout);
    status.textContent = '正在交卷…';
    if (pendingSave) await pendingSave;
    if (finished) return;
    if (conflict) { closing = false; lock(false); return; }
    try {
      await request(form.action,new FormData(form));
    } catch {
      closing = false;
      lock(false);
      if (!conflict) status.textContent = '交卷暂未成功，联网后可以重试。';
      if (remaining()<=0) checkDeadline(true);
    }
  });
  window.addEventListener('online',() => remaining()<=0 ? checkDeadline(true) : save());
  window.addEventListener('pagehide',() => save(true));
  document.addEventListener('visibilitychange',() => {
    if (document.hidden) save(true);
    else if (remaining()<=0) checkDeadline(true);
    else { checkDeadline(false); save(); }
  });
  setInterval(tick,250);
  tick();

})();
