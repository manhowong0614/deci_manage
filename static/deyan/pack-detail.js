(() => {
  const measureIntro = new ResizeObserver(entries => {
    for (const {target} of entries) {
      const group = target.closest('.pack-introduction');
      if (!group || group.hasAttribute('data-expanded')) continue;
      group.querySelector('[data-pack-intro]').hidden = target.scrollHeight <= target.clientHeight + 1;
    }
  });
  function setupIntro() {
    measureIntro.disconnect();
    const group = document.querySelector('.pack-introduction');
    if (!group) return;
    group.setAttribute('data-ready', '');
    measureIntro.observe(group.querySelector('.pack-intro'));
  }
  setupIntro();
  document.addEventListener('deyan:course-page', setupIntro);
  document.addEventListener('input', event => {
    if (!event.target.matches('textarea[data-character-input]')) return;
    const {form, value, maxLength} = event.target;
    form.querySelector('[data-character-count]').value = `${value.length} / ${maxLength}`;
  });
  function updateReviewTagLimit(form) {
    const tags = [...form.querySelectorAll('input[name=tag]')];
    const atLimit = tags.filter(tag => tag.checked).length >= Number(form.dataset.tagLimit);
    tags.forEach(tag => { tag.disabled = atLimit && !tag.checked; });
  }
  document.addEventListener('change', event => {
    if (event.target.matches('[data-review-editor] input[name=tag]')) updateReviewTagLimit(event.target.form);
  });
  document.addEventListener('toggle', event => {
    if (event.target.matches?.('.review-editor[open]')) updateReviewTagLimit(event.target.querySelector('[data-review-editor]'));
  }, true);
  document.addEventListener('submit', async event => {
    const form = event.target;
    if (form.matches('form[data-remove-review]')) {
      if (!window.confirm('删除这条评论及其点赞和回复？')) event.preventDefault();
      return;
    }
    if (!form.matches('form[data-review-like]')) return;
    event.preventDefault();
    const button = form.querySelector('button');
    if (button.disabled) return;
    const feedback = form.closest('.review-entry').querySelector('[data-like-status]');
    button.disabled = true;
    feedback.textContent = '';
    try {
      const response = await fetch(form.action, {method:'POST', body:new FormData(form), headers:{Accept:'application/json'}});
      const {liked, count} = await response.json();
      if (!response.ok || typeof liked !== 'boolean' || !Number.isInteger(count)) throw new Error('Invalid like response');
      button.setAttribute('aria-pressed', String(liked));
      form.elements.liked.value = liked ? '0' : '1';
      button.querySelector('[data-like-label]').textContent = liked ? '已点赞' : '点赞';
      button.querySelector('[data-like-count]').textContent = count;
    } catch {
      feedback.textContent = '点赞状态暂时无法更新，请重试。';
    } finally {
      button.disabled = false;
    }
  });

  function status(dialog, message) {
    dialog.querySelector('.pack-share-status').textContent = message;
  }
  async function copyLink(dialog) {
    const field = dialog.querySelector('#pack-share-address');
    try {
      await navigator.clipboard.writeText(field.value);
      status(dialog, '分享链接已复制。');
      return;
    } catch {}
    field.focus();
    field.select();
    try {
      if (document.execCommand('copy')) {
        status(dialog, '分享链接已复制。');
        return;
      }
    } catch {}
    status(dialog, '已选中链接，请手动复制。');
  }

  function posterTitle(ctx, value) {
    const lines = [];
    let line = '';
    for (const char of value) {
      if (line && ctx.measureText(line + char).width > 700) {
        lines.push(line);
        line = '';
      }
      line += char;
    }
    if (line) lines.push(line);
    const shown = lines.slice(0, 2);
    if (lines.length > 2) shown[1] = shown[1].slice(0,-1) + '…';
    shown.forEach((text, i) => ctx.fillText(text, 48, 166 + i * 47, 700));
  }
  async function savePoster(dialog, button) {
    button.disabled = true;
    status(dialog, '正在生成海报…');
    try {
      const qr = dialog.querySelector('[data-share-qr]');
      const cover = dialog.querySelector('.pack-share-card .pack-cover');
      const style = getComputedStyle(cover);
      const sprite = new Image();
      sprite.src = style.backgroundImage.slice(5,-2);
      await Promise.all([qr.decode(), sprite.decode()]);
      const canvas = document.createElement('canvas');
      canvas.width = 800;
      canvas.height = 540;
      const ctx = canvas.getContext('2d');
      ctx.fillStyle = '#f1f6f2';
      ctx.fillRect(0, 0, 800, 540);
      ctx.fillStyle = '#147a3a';
      ctx.fillRect(0, 0, 800, 12);
      ctx.font = '700 25px "Microsoft YaHei", sans-serif';
      ctx.fillText('得言 DEYAN', 48, 74);
      ctx.fillStyle = '#17261d';
      ctx.font = '700 38px "Microsoft YaHei", sans-serif';
      posterTitle(ctx, dialog.querySelector('[data-share-name]').textContent.trim());
      ctx.fillStyle = '#4b6254';
      ctx.font = '20px "Microsoft YaHei", sans-serif';
      ctx.fillText(dialog.querySelector('[data-share-meta]').textContent.trim(), 48, 250, 700);
      const [left, top] = style.backgroundPosition.split(' ').map(part => parseFloat(part) / 100);
      const width = sprite.naturalWidth / 3, height = sprite.naturalHeight / 3;
      ctx.drawImage(sprite, width * 2 * left, height * 2 * top, width, height, 48, 300, 336, 189);
      ctx.fillStyle = '#fff';
      ctx.fillRect(535, 287, 175, 175);
      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(qr, 535, 287, 175, 175);
      ctx.fillStyle = '#365544';
      ctx.textAlign = 'center';
      ctx.font = '18px "Microsoft YaHei", sans-serif';
      ctx.fillText('扫码打开课程包', 622, 490);
      const file = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
      if (!file) throw new Error('Could not create poster');
      const url = URL.createObjectURL(file);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'deyan-course-poster.png';
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1500);
      status(dialog, '分享海报已生成。');
    } catch {
      status(dialog, '海报暂时无法生成。请重试，或直接复制分享链接。');
    } finally {
      button.disabled = false;
    }
  }

  document.addEventListener('click', event => {
    const trigger = event.target.closest('[data-pack-share]');
    const dialog = event.target.closest('.pack-page')?.querySelector('.pack-share-dialog');
    if (trigger && dialog?.showModal && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) {
      event.preventDefault();
      const qr = dialog.querySelector('[data-share-qr]');
      if (!qr.hasAttribute('src')) qr.src = qr.dataset.src;
      const hostname = new URL(dialog.querySelector('#pack-share-address').value).hostname;
      dialog.querySelector('[data-share-local]').hidden = !['localhost', '127.0.0.1', '[::1]'].includes(hostname);
      status(dialog, '');
      if (!dialog.open) dialog.showModal();
      dialog.querySelector('.pack-dialog-close').focus();
      return;
    }
    const toggle = event.target.closest('[data-pack-intro]');
    if (toggle) {
      const expanded = toggle.closest('.pack-introduction').toggleAttribute('data-expanded');
      toggle.setAttribute('aria-expanded', String(expanded));
      toggle.textContent = expanded ? '收起简介' : '展开简介';
    }
    if (!dialog?.open) return;
    if (event.target.closest('[data-copy-share]')) copyLink(dialog);
    const poster = event.target.closest('[data-share-poster]');
    if (poster) savePoster(dialog, poster);
    if (event.target === dialog) {
      const {left, right, top, bottom} = dialog.getBoundingClientRect();
      if (event.clientX < left || event.clientX > right || event.clientY < top || event.clientY > bottom) dialog.close();
    }
  });
})();
