(() => {
  const html = document.documentElement;
  const profile = html.dataset.operatorUser ? 'operator-' + html.dataset.operatorUser : html.dataset.studyUser;
  const key = 'deyan-appearance-' + profile;
  html.classList.add('study-js');
  let theme = html.dataset.studyAppearance || 'light';
  try { theme = localStorage.getItem(key) || theme; } catch {}
  function setTheme(value) {
    html.dataset.studyAppearance = value === 'dark' ? 'dark' : 'light';
    syncThemeButtons();
    if (document.body?.classList.contains('study-legacy')) document.body.classList.toggle('dark', value === 'dark');
  }
  setTheme(theme);
  function syncThemeButtons() {
    for (const button of document.querySelectorAll('[data-study-theme]')) {
      button.setAttribute('aria-pressed', String(button.dataset.studyTheme === html.dataset.studyAppearance));
    }
  }
  const railKey = 'deyan-rail-collapsed-' + profile;
  try { html.toggleAttribute('data-rail-collapsed', localStorage.getItem(railKey) === 'true'); } catch {}
  const mobileRail = matchMedia('(max-width:780px)');
  const isRailPopup = () => mobileRail.matches || html.hasAttribute('data-rail-collapsed');
  const grouped = new WeakMap();
  function syncNav() {
    const nav = document.querySelector('.study-links-grouped');
    if (!nav) return;
    if (location.pathname==='/study') {
      const [route,branch] = location.hash.slice(2).split('/');
      const key = route==='word-lab' && ['junior','gaokao'].includes(branch) ? (branch==='junior' ? 'word-junior' : 'word-senior') :
        route==='notes' ? 'notes' : ['vocabulary','word-lab','expressions'].includes(route) ? 'vocabulary' :
        ['mistakes','review','collection'].includes(route) || (route==='gaokao' && branch==='review') ? 'mistakes' :
        route==='gaokao' ? 'senior' : 'mine';
      for (const link of nav.querySelectorAll('[data-study-nav]')) {
        if (link.dataset.studyNav===key) link.setAttribute('aria-current','page');
        else link.removeAttribute('aria-current');
      }
    }
    const active = nav.querySelector('[data-study-nav][aria-current]')?.dataset.studyNav;
    const signature = `${active}:${isRailPopup()}`;
    const previous = grouped.get(nav);
    if (previous===signature) return;
    grouped.set(nav,signature);
    if (!previous && isRailPopup()) return;
    for (const group of nav.querySelectorAll('[data-study-nav-group]')) {
      group.open = !isRailPopup() && !!(group.querySelector('[aria-current]') ||
        group.closest('.study-nav-split')?.querySelector(':scope > a[aria-current]'));
    }
  }
  function syncRail() {
    syncThemeButtons();
    syncNav();
    for (const field of document.querySelectorAll('.study-language input[name=next]')) {
      field.value = location.pathname + location.search + location.hash;
    }
    const button = document.querySelector('[data-rail-toggle]');
    if (!button) return;
    const collapsed = html.hasAttribute('data-rail-collapsed');
    const label = html.lang==='en' ? (collapsed ? 'Expand menu' : 'Collapse menu') : (collapsed ? '展开菜单' : '收起菜单');
    button.setAttribute('aria-expanded', String(!collapsed));
    button.setAttribute('aria-label', label);
    button.title = label;
  }
  document.addEventListener('DOMContentLoaded', syncRail);
  document.addEventListener('deyan:course-page',syncRail);
  addEventListener('hashchange',syncRail);
  mobileRail.addEventListener('change',syncNav);
  document.addEventListener('toggle',event=>{
    const group = event.target;
    if (!group.matches?.('[data-study-nav-group]') || !group.open || isRailPopup()) return;
    const last = group.querySelector('.study-nav-submenu')?.lastElementChild;
    const nav = group.closest('.study-links');
    if (last && nav && last.getBoundingClientRect().bottom > nav.getBoundingClientRect().bottom) {
      nav.scrollTop += Math.ceil(last.getBoundingClientRect().bottom - nav.getBoundingClientRect().bottom) + 4;
    }
  },true);

  function setupPersonalForm() {
    const form = document.querySelector('[data-personal-form]');
    if (!form) return;
    const input = form.querySelector('[data-avatar-file]');
    const error = form.querySelector('[data-avatar-file-error]');
    const preview = form.querySelector('.personal-avatar');
    const original = preview.firstElementChild.cloneNode(true);
    const custom = form.querySelector('[data-custom-avatar-choice]');
    const keepCustom = !custom.hidden;
    let objectUrl = '';
    function showAvatar() {
      if (objectUrl) URL.revokeObjectURL(objectUrl);
      objectUrl = '';
      const selected = form.querySelector('input[name=avatar]:checked');
      const preset = selected?.nextElementSibling.querySelector('img');
      if (input.files.length) {
        objectUrl = URL.createObjectURL(input.files[0]);
        const img = document.createElement('img');
        img.className = 'learner-avatar-image';
        img.alt = '';
        img.src = objectUrl;
        preview.replaceChildren(img);
      } else if (preset) {
        preview.replaceChildren(preset.cloneNode());
      } else if (selected?.value === 'custom' && keepCustom) {
        preview.replaceChildren(original.cloneNode(true));
      } else {
        preview.replaceChildren(form.querySelector('[data-default-avatar]').content.cloneNode(true));
      }
    }
    input.addEventListener('change', () => {
      const file = input.files[0];
      if (!file) return;
      const issue = file.size > 1024 * 1024 ? '头像图片不能超过 1 MB。' :
        file.type && !['image/png','image/jpeg','image/webp'].includes(file.type) ? '请选择 PNG、JPEG 或 WEBP 图片。' : '';
      error.textContent = issue;
      error.hidden = !issue;
      if (issue) {
        input.value = '';
        if (!keepCustom && custom.querySelector('input').checked) {
          form.querySelector('input[value=default]').checked = true;
          custom.hidden = true;
        }
      } else {
        custom.hidden = false;
        custom.querySelector('input').checked = true;
      }
      showAvatar();
    });
    form.addEventListener('change', e => {
      if (!e.target.matches('input[name=avatar]') || e.target.value === 'custom') return;
      input.value = '';
      error.hidden = true;
      custom.hidden = !keepCustom;
      showAvatar();
    });
    for (const field of form.querySelectorAll('[data-profile-count]')) {
      const counter = form.querySelector(`output[for=${field.id}]`);
      function count() { counter.value = field.value.length; }
      field.addEventListener('input', count);
      count();
    }
    showAvatar();
  }
  document.addEventListener('DOMContentLoaded', setupPersonalForm);

  function syncAccount(frame) {
    const doc = frame.contentDocument;
    const account = document.querySelector('.account-menu');
    if (!account || !doc) return;
    const role = doc.querySelector('[data-profile-role]')?.dataset.profileRole;
    if (role) account.querySelectorAll('[data-account-role]').forEach(label => { label.textContent = role; });
    const saved = doc.querySelector('[data-personal-saved]');
    const id = saved?.dataset.personalSaved;
    if (id && id === html.dataset.studyUser) {
      const nickname = saved.querySelector('[name=nickname]').value;
      const avatar = saved.querySelector('.personal-avatar');
      document.querySelectorAll(`[data-learner-name="${id}"]`).forEach(node => { node.textContent = nickname; });
      document.querySelectorAll(`[data-avatar-user="${id}"]`).forEach(node => {
        node.replaceChildren(...[...avatar.children].map(child => document.importNode(child, true)));
      });
      for (const [selector, value] of [
        ['[data-personal-handle]', saved.querySelector('[name=username]').value],
        ['[data-personal-bio]', saved.querySelector('[name=bio]').value],
      ]) {
        const node = document.querySelector(selector);
        if (node) {
          node.hidden = !value;
          node.textContent = value && selector === '[data-personal-handle]' ? '@' + value : value;
        }
      }
    }
    account.querySelector('summary').setAttribute('aria-label', '我的账号，' +
      account.querySelector('[data-account-role]').textContent + ' · ' + account.querySelector('header strong').textContent);
  }

  function destination(hash) {
    const [section, id, part] = hash.replace(/^#\/?/, '').split('/');
    if (section === 'today' || section === 'home') return '/learn/';
    if (section === 'review' || section === 'mistakes') return '/learn/records?review=1';
    if (section === 'subjects') {
      const stage = {junior:'junior', gaokao:'senior'}[id];
      return '/learn/banks/specials' + (stage ? '?stage=' + stage : '');
    }
    if (section === 'gaokao' && (!id || id === 'papers' || id === 'paper' || (id === 'special' && !part))) {
      return '/learn/banks/' + (id === 'special' ? 'specials' : 'papers') + '?stage=senior';
    }
    return null;
  }
  window.DeyanStudy = {destination, syncRail};
  function followBookmark() {
    if (!/^\/learn\/?$/.test(location.pathname) || !location.hash.startsWith('#/')) return;
    const target = destination(location.hash);
    if (target === '/learn/') return;
    const section = location.hash.slice(2).split('/')[0];
    const tools = ['workshop','word-lab','expressions','vocabulary','notes','gaokao','welcome','login'];
    location.replace(target || (tools.includes(section) ? '/study' + location.hash : '/learn/banks/specials'));
  }
  followBookmark();
  window.addEventListener('hashchange', followBookmark);
  document.addEventListener('change', e => {
    if (e.target.matches('.stage-picker select')) e.target.form.requestSubmit();
  });
  document.addEventListener('keydown', e => {
    if (e.key !== 'Escape' || document.querySelector('dialog[open]')) return;
    const group = isRailPopup() && document.querySelector('[data-study-nav-group][open]');
    if (group) {
      group.open = false;
      group.querySelector('summary').focus();
    }
    const popup = document.querySelector('[data-study-popup][open]');
    if (popup) {
      popup.open = false;
      popup.querySelector('summary').focus();
    }
  });
  document.addEventListener('click', e => {
    const plainClick = e.button === 0 && !e.ctrlKey && !e.metaKey && !e.shiftKey && !e.altKey;
    if (isRailPopup()) for (const group of document.querySelectorAll('[data-study-nav-group][open]')) {
      if (!group.contains(e.target) || (plainClick && e.target.closest('a[data-study-nav]'))) group.open = false;
    }
    for (const popup of document.querySelectorAll('[data-study-popup][open]')) {
      if (!popup.contains(e.target)) popup.open = false;
    }
    if (e.target.closest('[data-personal-cancel]')) {
      const opened = window.frameElement?.closest('dialog');
      if (opened?.open) {
        e.preventDefault();
        opened.close();
      }
    }
    const settings = e.target.closest('[data-profile-settings],[data-personal-settings]');
    const dialog = document.querySelector('.account-dialog');
    if (settings && dialog && !e.ctrlKey && !e.metaKey && !e.shiftKey && !e.altKey) {
      e.preventDefault();
      const menu = settings.closest('.account-menu');
      if (menu) menu.open = false;
      const frame = dialog.querySelector('iframe');
      const personal = settings.hasAttribute('data-personal-settings');
      dialog.toggleAttribute('data-personal', personal);
      dialog.querySelector('h2').textContent = personal ? '个人资料' : '账号设置';
      dialog.querySelector('header button').setAttribute('aria-label', personal ? '关闭个人资料' : '关闭账号设置');
      frame.title = personal ? '编辑个人资料' : '学习身份与登录方式';
      frame.onload = () => syncAccount(frame);
      const url = new URL(settings.href);
      url.searchParams.set('panel', '1');
      frame.src = url.href;
      dialog.onclose = () => {
        frame.onload = null;
        frame.removeAttribute('src');
        (menu ? menu.querySelector('summary') : settings).focus();
      };
      dialog.showModal();
      return;
    }
    if (e.target === dialog) {
      const rect = dialog.getBoundingClientRect();
      if (e.clientX < rect.left || e.clientX > rect.right || e.clientY < rect.top || e.clientY > rect.bottom) dialog.close();
    }
    if (e.target.closest('[data-rail-toggle]')) {
      const collapsed = html.toggleAttribute('data-rail-collapsed');
      try { localStorage.setItem(railKey, String(collapsed)); } catch {}
      syncRail();
      return;
    }
    const themeButton = e.target.closest('[data-study-theme]');
    if (themeButton) {
      const value = themeButton.dataset.studyTheme;
      setTheme(value);
      try { localStorage.setItem(key, value); } catch {}
    }
    const link = e.target.closest('.study-rail a');
    if (link && document.body.classList.contains('study-legacy') && window.DeyanStore &&
        plainClick && !e.defaultPrevented) {
      e.preventDefault();
      window.DeyanStore.flush().then(ok => { if (ok) location.assign(link.href); });
    }
  });
  document.addEventListener('submit', async e => {
    if (!e.target.matches('.study-logout,.account-pop form') || !document.body.classList.contains('study-legacy') || !window.DeyanStore) return;
    e.preventDefault();
    if (await window.DeyanStore.flush()) e.target.submit();
  });
  window.addEventListener('storage', e => {
    if (e.key === key && e.newValue) setTheme(e.newValue);
    if (e.key === railKey) {
      html.toggleAttribute('data-rail-collapsed', e.newValue === 'true');
      syncRail();
    }
  });
})();
