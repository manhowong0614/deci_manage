import R from '../../lib/challenge.js'
import L from '../../lib/learning.js'
import worldsModule from '../../lib/worlds.js'
import P from '../../lib/progression.js'
import stages from '../../vocabulary.js'
import appearanceModule from '../../lib/appearance.js'
import web from '../../browser.js'
const {worlds,starLabel} = worldsModule
const sides = ['en', 'zh']

function shuffled(values) {
  const result = values.slice()
  for (let i = result.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1))
    const temp = result[i]
    result[i] = result[j]
    result[j] = temp
  }
  return result
}

function columnsFor(pairs) {
  return sides.map(side => ({
    side,
    cards: shuffled(pairs).map(pair => ({
      id: pair.id, text: pair[side], long: pair[side].length > 11, state: ''
    }))
  }))
}

function read(key, fallback) {
  try { return web.getStorageSync(key) || fallback } catch (e) { return fallback }
}
function save(key, value) {
  try { web.setStorageSync(key, value) } catch (e) { /* Storage may be full. */ }
}

export default appearanceModule.register({
  data: {
    guide:L.modeTip('pair'),
    stageNames: stages.map(stage => stage.name),
    stage: 0, level: 0, columns: [], sheet: '', sound: false,
    hints: 3, score: 0, matches: 0, combo: 0, time: '00:00'
  },

  onLoad(q = {}) {
    this.visible = true
    this.setData({ sound: read('quest.sound', false) })
    const route=P.route(L.load(),q.level)
    if(!route){web.redirectTo({url:'/deci/settings'});return}
    if(P.bossTrial(L.load(),route.stage,route.level)){web.redirectTo({url:'/deci/play?mode=gauntlet&level='+route.level});return}
    this.startRound(route.stage,route.level)
  },
  onShow() {
    this.visible = true
    this.resumeClock()
  },
  onHide() {
    this.visible = false
    this.pauseClock()
    if (this.audio) this.audio.stop()
  },
  shop(){web.navigateTo({url:'/deci/shop'})},
  onUnload() {
    clearTimeout(this.feedbackTimer)
    clearInterval(this.clockTimer)
    if (this.audio) this.audio.destroy()
  },
  resumeClock() {
    if (!this.visible || !this.started || this.data.sheet || this.data.matches === this.data.total || this.clockTimer) return
    this.since = Date.now()
    this.clockTimer = setInterval(() => this.displayTime(), 500)
  },
  pauseClock() {
    if (!this.clockTimer) return
    clearInterval(this.clockTimer)
    this.clockTimer = null
    this.elapsed += Date.now() - this.since
    this.displayTime()
  },
  displayTime() {
    const ms = this.elapsed + (this.clockTimer ? Date.now() - this.since : 0)
    const seconds = Math.floor(ms / 1000)
    const format = n => n < 10 ? '0' + n : String(n)
    const time = format(Math.floor(seconds / 60)) + ':' + format(seconds % 60)
    if (time !== this.data.time) this.setData({ time })
  },

  startRound(stage, level) {
    clearTimeout(this.feedbackTimer)
    this.pauseClock()
    this.elapsed = 0
    this.started = false
    this.selected = null
    this.rule=R.snapshot(stage,level)
    const pairs=shuffled(R.pool(stage,this.rule)).slice(0,this.rule.count).map((w,id)=>({...w,id}))
    this.roundId = L.sessionId()
    this.missed = new Set()
    this.deck = shuffled(pairs)
    this.bestKey = 'quest.best.' + stage + '.' + level
    this.setData({
      total:pairs.length,stage, level, world: worlds[stage], stageName: stages[stage].name, theme: this.rule.name,
      columns: columnsFor(this.deck.slice(0, 4)), review: pairs,
      hasPicked:false, hints: 3, score: 0, combo: 0, matches: 0, best: read(this.bestKey, 0),
      time: '00:00', sheet: '', locked: false, message: '',
      nextLabel:'返回航线'
    })
  },

  mark(side, id, state) {
    this.data.columns[sides.indexOf(side)].cards.find(card => card.id === id).state = state
  },
  clearMarks() {
    this.data.columns.forEach(column => column.cards.forEach(card => {
      if (card.state !== 'gone') card.state = ''
    }))
    this.selected = null
  },
  pick(event) {
    if (this.data.locked || this.data.sheet || this.data.matches === this.data.total) return
    const { side } = event.currentTarget.dataset
    const id = Number(event.currentTarget.dataset.id)
    const card = this.data.columns[sides.indexOf(side)].cards.find(item => item.id === id)
    if (!card || card.state === 'gone') return
    if(!this.data.hasPicked)this.setData({hasPicked:true})
    this.started = true
    this.resumeClock()
    const previous = this.selected
    this.clearMarks()
    if (!previous || previous.side === side) {
      const deselect = previous && previous.id === id
      if (!deselect) {
        this.selected = { side, id }
        this.mark(side, id, 'selected')
      }
      this.setData({ columns: this.data.columns, message: deselect ? '' : '已选「' + card.text + '」，请在另一列找搭档。' })
      return
    }
    const correct = previous.id === id
    const target = this.data.review[previous.id]
    L.answer(target, correct, false)
    if (!correct) this.missed.add(target.en)
    const state = correct ? 'good' : 'bad'
    this.mark(side, id, state)
    this.mark(previous.side, previous.id, state)
    const combo = correct ? this.data.combo + 1 : 0
    const points = correct ? 100 + (combo - 1) * 20 : 0
    const matches = this.data.matches + Number(correct)
    this.playSound(correct)
    this.setData({
      columns: this.data.columns, locked: true, combo, matches,
      score: this.data.score + points,
      message: correct ? this.data.review[id].en + ' · ' + this.data.review[id].zh + '　+' + points : '这两张意思不同，再试一次。'
    })
    if (matches === this.data.total) {
      this.pauseClock()
      const reward = L.finish({id:this.roundId,mode:'pair',theme:this.data.theme,total:this.data.total,rule:this.rule,correct:this.data.total-this.missed.size,score:this.data.score})
      const nextOpen=P.openLevel(L.load(),this.data.stage,this.data.level+1)
      this.setData({reward,stars:starLabel(reward.stars),nextOpen,nextLabel:nextOpen?'前往下一关':'返回航线'})
    }
    this.feedbackTimer = setTimeout(() => {
      this.mark(side, id, correct ? 'gone' : '')
      this.mark(previous.side, previous.id, correct ? 'gone' : '')
      const next = { columns: this.data.columns, locked: false }
      if (correct && matches%4===0 && matches<this.data.total) {
        next.columns = columnsFor(this.deck.slice(matches,matches+4))
        next.message = '本组完成，继续配对下一组词卡。'
      }
      if (matches === this.data.total) {
        next.sheet = 'result'
        next.best = Math.max(this.data.best, this.data.score)
        save(this.bestKey, next.best)
      }
      this.setData(next)
    }, correct ? 350 : 600)
  },

  hint() {
    if (this.data.locked || this.data.sheet || !this.data.hints || this.data.matches === this.data.total) return
    if(!this.data.hasPicked)this.setData({hasPicked:true})
    this.started = true
    this.resumeClock()
    const live = this.data.columns[0].cards.filter(card => card.state !== 'gone')
    const id = this.selected ? this.selected.id : shuffled(live)[0].id
    this.clearMarks()
    this.missed.add(this.data.review[id].en)
    sides.forEach(side => this.mark(side, id, 'hinted'))
    this.setData({ columns: this.data.columns, hints: this.data.hints - 1, message: '试试金色虚线标出的这两个词。' })
  },
  shuffle() {
    if (this.data.locked || this.data.sheet || this.data.matches === this.data.total) return
    this.clearMarks()
    const columns = this.data.columns.map(column => ({ side: column.side, cards: shuffled(column.cards) }))
    this.setData({ columns, message: '词卡已重新排列。' })
  },
  openMenu() {
    if(this.data.locked || this.data.sheet)return
    this.pauseClock()
    this.setData({sheet:'menu'})
  },
  closeMenu() {
    this.setData({ sheet: '' })
    this.resumeClock()
  },
  nextRound() {
    if(this.data.nextOpen)L.write(d=>{d.level=this.data.level+1})
    web.navigateTo({url:'/deci'})
  },
  library() { web.navigateTo({url:'/deci/library'}) },
  replay() {
    this.startRound(this.data.stage, this.data.level)
  },
  toggleSound() {
    const sound = !this.data.sound
    this.setData({ sound })
    save('quest.sound', sound)
    if (sound) this.playSound(true)
    else if (this.audio) this.audio.stop()
  },
  playSound(correct) {
    if (!this.data.sound) return
    if (!this.audio) this.audio = web.createInnerAudioContext()
    this.audio.stop()
    this.audio.src = '/deci/static/assets/' + (correct ? 'match' : 'retry') + '.wav'
    this.audio.play()
  },
  noop() {}
})
