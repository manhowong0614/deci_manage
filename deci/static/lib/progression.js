import rules from './challenge.js'
const tiers = ['得词旅人','词迹侦探','语境领航员','故事织匠','词境制图师']
const objectives = ['clear','pair','spell','listen','article','context','order','gauntlet']
function eligible(round) {
  return round.total === (round.rule?round.rule.count:8) && objectives.includes(round.mode)
}
function xpFrom(bests) {
  return Object.values(bests).reduce((sum, best) => sum + (typeof best==='number'?best*10:best.xp), 0)
}
function titleAt(level) {
  return tiers[Math.min(tiers.length - 1, Math.floor((level - 1) / 3))]
}
function overview(bests, checkInXp = {}) {
  const attendance = Object.values(checkInXp).reduce((sum, xp) => sum + xp, 0)
  const xp = xpFrom(bests) + attendance, level = Math.floor(xp / 100) + 1
  return {xp, level, rank:titleAt(level), within:xp%100, need:100-xp%100}
}
function credit(bests, round) {
  if (!eligible(round)) return 0
  const key = (round.rule && round.rule.progressKey || round.theme) + '/' + round.mode
  const previous=bests[key]||0
  const credited=typeof previous==='number'?previous*10:previous.xp
  const target=round.rule?rules.tier(round).xp:round.correct*10
  bests[key]={xp:Math.max(credited,target)}
  return Math.max(0,target-credited)
}
function openLevel(data, stage, level, levels = rules.chapters(stage)) {
  return !!levels && Number.isInteger(level) && level>=0 && level<levels.length &&
    (level===0 || (data.stars[levels[level].progressKey]||0)>0 || (data.passed?data.passed[levels[level-1].progressKey]:(data.stars[levels[level-1].progressKey]||0)>=2))
}
function bossTrial(data, stage, level) {
  const levels = rules.chapters(stage)
  return levels[level].boss && !(data.passed?data.passed[levels[level].progressKey]:(data.stars[levels[level].progressKey]||0)>=2)
}
function route(data, requested) {
  const stage = data.identity === null ? 0 : data.identity
  const l = requested === undefined ? data.level : Number(requested)
  const level = openLevel(data,stage,l) ? l : 0
  return {stage, level}
}
export default {titleAt, eligible, overview, credit, openLevel, bossTrial, route}
