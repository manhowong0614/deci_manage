// The learning rules and screens share a small browser platform interface.
const storagePrefix = 'deci.' + document.body.dataset.owner + '.'
let noticeTimer
let leaving = false

function navigate({url, complete}, replace = false) {
  leaving = true
  if (replace) location.replace(url)
  else location.assign(url)
  complete?.()
}

function showToast({title}) {
  const notice = document.querySelector('#notice')
  clearTimeout(noticeTimer)
  notice.textContent = title
  noticeTimer = setTimeout(() => { notice.textContent = '' }, 2200)
}

export default {
  get leaving() { return leaving },
  getStorageSync(key) { return JSON.parse(localStorage.getItem(storagePrefix + key)) },
  setStorageSync(key, value) { localStorage.setItem(storagePrefix + key, JSON.stringify(value)) },
  navigateTo: navigate,
  redirectTo(options) { navigate(options, true) },
  navigateBack() {
    leaving = true
    if (document.referrer.startsWith(location.origin + '/deci')) history.back()
    else location.replace('/deci')
  },
  showToast,
  showLoading: showToast,
  hideLoading() { document.querySelector('#notice').textContent = '' },
  showModal({title, content, success}) { success({confirm: window.confirm(title + '\n' + content)}) },
  setNavigationBarTitle({title}) { document.title = title + ' · 得词' },
  setBackgroundColor({backgroundColor}) { document.body.style.backgroundColor = backgroundColor },
  setTabBarStyle({backgroundColor, color, selectedColor}) {
    const root = document.documentElement.style
    root.setProperty('--web-paper', backgroundColor)
    root.setProperty('--web-ink', color)
    root.setProperty('--web-accent', selectedColor)
  },
  pageScrollTo({selector, duration}) {
    document.querySelector(selector)?.scrollIntoView({behavior: duration ? 'smooth' : 'auto'})
  },
  createInnerAudioContext() {
    const audio = new Audio()
    return {
      set src(url) { audio.src = url },
      onError(fn) { audio.onerror = fn },
      play() { audio.play().catch(() => showToast({title: '暂时无法播放，请重试'})) },
      stop() { audio.pause(); audio.currentTime = 0 },
      destroy() { audio.pause(); audio.removeAttribute('src'); audio.load() }
    }
  }
}
