import stages from '../vocabulary.js'
import worldsModule from './worlds.js'
import P from './progression.js'
import coins from './coins.js'
import web from '../browser.js'
const modes = [
  {id:'clear', name:'单词消消乐', icon:'🃏', tip:'在混排的词卡中，依次点选一个英文单词和它的中文释义，例如 tree 和「树」。配对正确的两张卡会消除，配错的卡会留在原处，可以重新选择。消除所有词卡即可完成本局。'},
  {id:'pair', name:'单词配对', icon:'🔗', tip:'左边是英文单词，右边是中文释义。左右各选一张，意思相同就能配对消除。连续配对正确可获得连击加分，配错后连击会重新计算。配完所有词卡即可查看成绩。'},
  {id:'spell', name:'单词填空', icon:'✏️', tip:'先看中文释义和已经给出的字母，想一想完整单词该怎么拼。在输入框填入缺少的字母，也可以写出整个单词。点「核对答案」查看正确拼写，再继续下一题。'},
  {id:'listen', name:'听音选词', icon:'🎧', tip:'点「播放发音」，听清后从选项中选出你听到的英文单词。没听清可以再播放一次。点选就会提交答案，随后可以核对这个词的拼写和中文意思。'},
  {id:'flash', name:'背单词', icon:'📖', tip:'先看英文单词，试着自己说出中文意思，再点「翻看释义」核对。能独立想出就选「记住了」，还需要提示就选「还不熟」。看完本组词卡后，可以查看自己的记忆情况。'},
  {id:'article', name:'文章拆词', icon:'📑', tip:'先通读短文，遇到不熟悉的下划线词，可以点开查看释义。读完后点「开始短文词义挑战」，根据刚读过的内容，为每个英文单词选择中文释义。'},
  {id:'context', name:'语境侦探', icon:'article', tip:'先读含有空格的英文句子，结合中文提示判断这里要表达的意思，再选出最适合填入的单词。提交后读一遍完整例句，看看这个词在句中是怎么用的。'},
  {id:'order', name:'句子拼图', icon:'spell', tip:'先读中文句意，再按英文语序依次点选短语，拼成完整句子。顺序有误时，点「撤回上一块」调整。用完所有短语后，点「核对句序」对照完整例句。'},
  {id:'gauntlet', name:'首领试炼', icon:'rank', tip:'本关依次轮换听音、语境选词、拼写和组句四种题型。'}
]
const {recordStars} = worldsModule
const KEY = 'quest.learning.v1'
function load() {
  const data = web.getStorageSync(KEY) || {}
  const result = Object.assign({words:{}, rounds:[], trial:0, stage:0, level:0},data)
  if (!result.stars) {
    result.stars = {}
    result.rounds.forEach(round => recordStars(result.stars, round))
  }
  if(!result.passed)result.passed=Object.fromEntries(Object.entries(result.stars).filter(([,n])=>n>=2).map(([name])=>[name,true]))
  if (result.identity === undefined) {
    result.identity = Number.isInteger(data.stage) && stages[data.stage] ? data.stage : null
  }
  if (!result.bests) {
    result.bests = {}
    result.rounds.forEach(round => P.credit(result.bests, round))
  }
  coins.wallet(result)
  return result
}
function write(fn) {
  const data = load()
  fn(data)
  web.setStorageSync(KEY,data)
}
function row(data, word) {
  const key=word.sense_id || word.en
  if (!data.words[key]) data.words[key] = {sense_id:word.sense_id||word.en,en:word.en,zh:word.zh,seen:0,misses:0,wrong:false,streak:0,saved:false}
  return data.words[key]
}
function answer(word, correct, review) {
  write(data => {
    const item = row(data,word)
    item.seen++
    if (!correct) {
      item.wrong = true
      item.misses++
      item.streak = 0
    } else if (review && item.wrong) {
      item.streak++
      if (item.streak >= 2) item.wrong = false
    }
  })
}
function bookmark(word) {
  let saved
  write(data => { const item = row(data,word); saved = item.saved = !item.saved })
  return saved
}
function finish(round) {
  let reward
  write(data => {
    const existing = data.rounds.find(r => r.id === round.id)
    if (existing && existing.reward) {
      reward = existing.reward
      reward.rank = P.titleAt(reward.level)
      return
    }
    const before = P.overview(data.bests,data.checkInXp)
    const stars = recordStars(data.stars, round)
    if(P.eligible(round)&&stars>=(round.rule?round.rule.passStars:2))data.passed[round.rule && round.rule.progressKey || round.theme]=true
    const gain = existing ? 0 : P.credit(data.bests,round)
    const after = P.overview(data.bests,data.checkInXp)
    reward = {coins:existing?0:coins.award(data,round),stars,gain,level:after.level,rank:after.rank,promoted:before.rank!==after.rank,levelUp:after.level>before.level}
    if (existing) { existing.reward = reward; return }
    data.rounds.unshift(Object.assign({at:Date.now(), reward}, round))
    data.rounds = data.rounds.slice(0,500)
  })
  return reward
}
function shuffle(items) {
  const copy = items.slice()
  for(let i=copy.length-1;i>0;i--){const j=Math.floor(Math.random()*(i+1));const a=copy[i];copy[i]=copy[j];copy[j]=a}
  return copy
}
function themeWords(s,l) {return stages[s].levels[l].pairs.map(([en,zh])=>({en,zh}))}
function sessionId(){return Date.now().toString(36)+'-'+Math.random().toString(36).slice(2)}
function member(d){return d.trial > 0 && Date.now() < d.trial + 7*86400000}
function wordList(d){return Object.keys(d.words).map(key=>Object.assign({sense_id:key},d.words[key]))}
function modeName(id){const mode=modes.find(m=>m.id===id);return mode ? mode.name : id==='book'?'教材挑战':'错词复习'}
function modeTip(id) {
  const mode=modes.find(item=>item.id===id)
  if(mode)return mode.tip
  if(id==='book')return '本组单词来自你选定的教材单元。读英文单词，从选项中选出对应的中文释义。每题只能提交一次，核对后再做下一词。答完整组即可查看成绩。'
  if(id==='articleQuiz')return '回想这个单词在短文里表达的意思，从选项中选出对应的中文释义。点选后核对答案，再继续下一词。答完本局所有单词，即可查看哪些词还需要巩固。'
  return '逐个复习本组单词。先看英文回想词义，再从选项中选出对应的中文释义。点选后可以核对答案，答完整组后查看哪些词还需要练习。'
}
export default {stages,modes,modeTip,load,write,answer,bookmark,finish,shuffle,themeWords,sessionId,member,wordList,modeName}
