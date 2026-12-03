import {createApp} from '../../vendor/vue-3.5.22.js'

const base = '/deci/v1/daily'
const csrf = document.querySelector('meta[name="csrf-token"]').content
const local = ['127.0.0.1', 'localhost', '[::1]'].includes(location.hostname)
const tokenKey = 'deci.daily.devToken'
let token = local ? sessionStorage.getItem(tokenKey) || '' : ''
const cachedAudio = new Map()
let activeAudio
let clockOrigin = 0
const id = () => crypto.randomUUID()

class ApiFailure extends Error {
  constructor(response, payload) {
    super(payload.message || '服务器暂时无法处理，请重试。')
    this.status = response.status
    this.code = payload.code
  }
}

async function api(path = '', body, key) {
  const headers = {Accept: 'application/json', 'X-CSRF-Token': csrf}
  if (token) headers.Authorization = 'Bearer ' + token
  const options = {headers, cache: 'no-store'}
  if (body !== undefined) {
    options.method = 'POST'
    options.body = JSON.stringify(body)
    headers['Content-Type'] = 'application/json'
    headers['Idempotency-Key'] = key
  }
  const response = await fetch(base + path, options)
  const result = await response.json().catch(() => ({}))
  if (!response.ok) throw new ApiFailure(response, result)
  return result
}

function wipeAudio() {
  activeAudio?.pause()
  activeAudio = null
}

async function fetchAudio({id, url}) {
  const audio = new Audio()
  audio.preload = 'auto'
  await new Promise((resolve, reject) => {
    const done = (err) => {
      clearTimeout(timeout)
      audio.oncanplay = audio.onerror = null
      err ? reject(new Error('音频未加载，请重试。未正式开局时不消耗今日机会。')) : resolve()
    }
    const timeout = setTimeout(() => done(true), 12000)
    audio.oncanplay = () => done(false)
    audio.onerror = () => done(true)
    audio.src = url
    audio.load()
  })
  cachedAudio.set(url, audio)
  return id
}

const app = createApp({
  compilerOptions: {delimiters: ['[[', ']]']},
  data: () => ({
    home: null, round: null, panel: 'play', scope: 'day', board: null, history: [], boardDay: '', boardGrade: 1,
    historyMonth: '', letters: [], wrongOnly: false, shareScore: true, shareTime: false, shareText: '',
    grade: 1, needLogin: false, credential: '', local, busy: false, pending: null, error: '', elapsed: 0,
    tabs: [{id: 'play', label: '赛事首页'}, {id: 'boards', label: '竞技榜单'}, {id: 'history', label: '历史战报'}],
  }),
  computed: {
    locked() { return this.busy || Boolean(this.pending) },
    upgrades() {
      const baseGrade = this.home?.grade_change?.grade || this.home?.grade || 9
      return Array.from({length: 9 - baseGrade}, (_, i) => baseGrade + i + 1)
    },
  },
  async mounted() {
    this.timer = setInterval(() => {
      if (this.round?.state !== 'active') return
      const now = clockOrigin + performance.now()
      this.elapsed = Math.max(0, Math.min(this.round.deadline_ms, now) - this.round.started_ms)
      if (now >= this.round.deadline_ms && !this.locked) this.loadRound(this.round.id)
    }, 125)
    await this.run(() => this.refresh())
  },
  unmounted() { clearInterval(this.timer); wipeAudio() },
  methods: {
    gradeName(n) { return ['','一年级','二年级','三年级','四年级','五年级','六年级','初一','初二','初三'][n] },
    seconds(ms) { return (ms / 1000).toFixed(3) },
    phaseName(v) { return v === 'final' ? '决赛周' : '资格期' },
    stateLabel(v) { return ({not_enrolled:'尚未报名',ready:'今日可开始',maintenance:'今日维护',active:'进行中',
      completed:'已完成',abandoned:'已退出',expired:'已到期',cancelled:'已取消'})[v] || v },
    boardState(v) { return ({settled:'已定榜',provisional:'临时',maintenance:'未开放',cancelled:'已取消',
      awaiting_settlement:'待定榜',upcoming:'未开赛'})[v] || v },
    finalLabel(v) { return ({qualified:'已获决赛资格',forfeited:'已放弃原决赛席位',not_qualified:'未入围决赛',
      pending:'决赛名单尚未冻结'})[v] || v },
    questionLabel(v) { return ({meaning:'词义选择',listening:'听音选择',spelling:'字母拼写'})[v] },
    rankReason(v) { return ({below_threshold:'至少答对 8 题才能入榜。',no_completed_score:'本场没有已完成成绩。',
      not_qualified:'该成绩来自普通日赛，没有计入决赛榜。'})[v] || v },
    async run(action) {
      if (this.busy) return
      this.busy = true
      this.error = ''
      try { await action() }
      catch (error) {
        if (error.status === 401) {
          this.needLogin = true
          token = ''
          if (local) sessionStorage.removeItem(tokenKey)
        }
        this.error = error.message || '连接失败，请重试。'
      } finally { this.busy = false }
    },
    async refresh() {
      this.home = await api()
      this.needLogin = false
      this.grade = this.upgrades[0] || this.home.grade || 1
      this.boardDay ||= this.home.day
      this.boardGrade = this.home.grade || this.boardGrade
      this.historyMonth ||= this.home.month
    },
    connect(event) {
      const form = event.currentTarget.closest('form')
      const entered = String(new FormData(form).get('credential') || '').trim()
      return this.run(async () => {
        if (!entered) throw new Error('请输入本地联调令牌。')
        token = entered
        await this.refresh()
        sessionStorage.setItem(tokenKey, token)
        this.credential = ''
      })
    },
    async write(path, body, apply, key = id()) {
      try {
        const result = await api(path, body, key)
        this.pending = null
        await apply(result)
      } catch (error) {
        if (!error.status || error.status >= 500) this.pending ||= {path, body, apply, key}
        else this.pending = null
        throw error
      }
    },
    retry() {
      return this.run(async () => {
        const {path, body, apply, key} = this.pending
        this.pending = null
        await this.write(path, body, apply, key)
      })
    },
    enroll() {
      const {fee, refund_days, refund_possible} = this.home
      const note = fee && !refund_possible ? '\n本月剩余赛日不足 ' + refund_days + ' 天，无法获得报名费返还。' : ''
      const terms = fee ? '，现在扣除 ' + fee + ' 金币？' : '，本赛季免费参加。'
      if (!confirm('报名' + this.gradeName(this.grade) + terms + note)) return
      return this.run(() => this.write('/enroll', {month: this.home.month, grade: this.grade, confirm: true},
        () => this.refresh()))
    },
    upgrade() {
      const stake = this.home.next_grade_change_forfeits
      const note = stake ? '\n原决赛席位将放弃且不递补。' : ''
      if (!confirm('年级将于次日上调至' + this.gradeName(this.grade) + '。' + note)) return
      return this.run(() => this.write('/grade', {month: this.home.month, grade: this.grade, confirm: true,
        accept_forfeit: stake}, () => this.refresh()))
    },
    start() {
      if (!confirm('共 10 题。从首题可作答时开始计时。主动退出用掉本日机会，局内无道具。开始加载题包？')) return
      return this.run(async () => {
        let pack
        try { pack = await api('/preflight') }
        catch (e) {
          if (e.code !== 'DAILY_ALREADY_STARTED') throw e
          await this.refresh()
          if (this.home.round_id) await this.showRound(this.home.round_id)
          return
        }
        cachedAudio.clear()
        const ready = await Promise.all(pack.audio.map(fetchAudio))
        await this.write('/rounds', {day:pack.day, grade:pack.grade, version:pack.version, media_ready:ready},
          (value) => this.afterRound(value))
      })
    },
    applyRound(value) {
      if (this.round?.question?.id !== value.question?.id) { this.letters = []; wipeAudio() }
      this.round = value
      this.panel = 'play'
      clockOrigin = value.server_now_ms - performance.now()
      this.elapsed = value.server_now_ms - value.started_ms
    },
    async afterRound(value) {
      this.applyRound(value)
      if (value.state !== 'active' && !value.review) {
        this.applyRound(await api('/rounds/' + value.id))
      } else if (value.next_pending) {
        await this.write('/rounds/' + value.id + '/ready', {number:value.answered + 1}, v => this.applyRound(v))
      }
    },
    async showRound(rid, wrong = false) {
      this.wrongOnly = wrong
      this.shareText = ''
      await this.afterRound(await api('/rounds/' + rid + (wrong ? '?filter=wrong' : '')))
    },
    loadRound(rid, wrong = false) { return this.run(() => this.showRound(rid, wrong)) },
    listen() {
      return this.run(async () => {
        const q = this.round.question
        wipeAudio()
        const audio = cachedAudio.get(q.audio_url) || new Audio(q.audio_url)
        activeAudio = audio
        audio.currentTime = 0
        try { await audio.play() } catch { throw new Error('词音未成功播放，请重试。') }
        await this.write('/rounds/' + this.round.id + '/played', {question_id:q.id}, v => this.applyRound(v))
      })
    },
    type(key) {
      if (this.locked || this.letters.length >= this.round.question.length) return
      this.letters.push(key)
      if (this.letters.length === this.round.question.length) this.submit({keys:this.letters.map(k => k.id)})
    },
    submit(fields) {
      if (this.locked) return
      return this.run(() => this.write('/rounds/' + this.round.id + '/answers',
        {question_id:this.round.question.id, submission_id:id(), ...fields}, (value) => this.afterRound(value)))
    },
    abandon() {
      if (!confirm('退出会用掉当天机会，本场不计完成、奖励或返还天数。确认放弃？')) return
      wipeAudio()
      return this.run(() => this.write('/rounds/' + this.round.id + '/abandon', {confirm:true},
        (value) => this.afterRound(value)))
    },
    share() {
      return this.run(() => this.write('/rounds/' + this.round.id + '/share', {score:this.shareScore, time:this.shareTime},
        (value) => {
          const parts = [value.title, value.day, this.gradeName(value.grade)]
          if (value.correct !== null) parts.push(value.correct + '／10')
          if (value.elapsed_ms !== null) parts.push(this.seconds(value.elapsed_ms) + ' 秒')
          this.shareText = parts.join(' · ')
        }))
    },
    returnHome() {
      wipeAudio()
      return this.run(async () => { this.round = null; this.panel = 'play'; await this.refresh() })
    },
    navigate(panel) {
      if (this.locked) return
      if (panel === 'play') return this.returnHome()
      wipeAudio()
      this.panel = panel
      if (panel === 'boards') return this.loadBoard()
      return this.loadHistory()
    },
    loadBoard() {
      return this.run(async () => {
        this.board = await api('/boards?' + new URLSearchParams({day:this.boardDay, grade:this.boardGrade, scope:this.scope}))
      })
    },
    loadHistory() {
      return this.run(async () => {
        this.history = (await api('/history?' + new URLSearchParams({month:this.historyMonth}))).items
      })
    },
  },
})
// Use the same runtime compiler as the other Deci pages.
app.config.compilerOptions.delimiters = ['[[', ']]']
app.mount('#daily-app')

