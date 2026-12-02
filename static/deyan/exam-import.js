(() => {
  const form = document.querySelector('[data-exam-import]');
  if (!form || !window.XMLHttpRequest || !window.FormData) return;
  const progress = form.querySelector('[data-import-progress]');
  const bar = form.querySelector('[data-import-bar]');
  const message = form.querySelector('[data-import-message]');
  const percent = form.querySelector('[data-import-percent]');
  const error = form.querySelector('[data-import-error]');
  const submit = form.querySelector('button[type=submit]');
  const item = form.dataset.importItem || '原卷';
  const processing = form.dataset.importProcess || '正在读取原卷并拆分题型…';
  let busy = false;
  function stop() {
    busy = false;
    submit.disabled = false;
    progress.hidden = true;
    form.removeAttribute('aria-busy');
  }
  window.addEventListener('pageshow', stop);
  form.addEventListener('submit', event => {
    event.preventDefault();
    if (busy) return;
    const xhr = new XMLHttpRequest();
    const body = new FormData(form);
    const fail = text => {
      stop();
      error.textContent = text;
      error.hidden = false;
      error.focus();
    };
    busy = true;
    error.hidden = true;
    submit.disabled = true;
    progress.hidden = false;
    bar.value = 0;
    percent.textContent = '0%';
    message.textContent = '正在上传' + item + '…';
    xhr.open('POST', form.action);
    xhr.setRequestHeader('Accept', 'application/json');
    xhr.responseType = 'json';
    xhr.timeout = 120000;
    xhr.upload.onprogress = ({lengthComputable, loaded, total}) => {
      if (lengthComputable && total) {
        bar.value = Math.round(loaded / total * 100);
        percent.textContent = bar.value + '%';
      } else {
        bar.removeAttribute('value');
        percent.textContent = '';
      }
    };
    xhr.upload.onload = () => {
      bar.removeAttribute('value');
      percent.textContent = '';
      message.textContent = '上传完成，' + processing;
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300 && xhr.response?.preview) {
        bar.value = 100;
        percent.textContent = '100%';
        message.textContent = '识别成功，正在打开预览…';
        location.assign(xhr.response.preview);
        return;
      }
      const fallback = xhr.status === 413 ? '文件过大，请缩小附件后重试。' :
        xhr.status === 403 ? '登录已过期，请刷新页面后重试。' : '导入失败，请检查文件后重试。';
      fail(xhr.response?.error || fallback);
    };
    xhr.onerror = () => fail('连接中断，请重试。');
    xhr.ontimeout = () => fail('等待导入超时，请重试。同一文件若已识别，会打开已有草稿。');
    xhr.onabort = stop;
    xhr.send(body);
  });
})();
