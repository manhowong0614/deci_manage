import progressionModule from './progression.js'
import rules from './challenge.js'
const worlds = [
  { name: '风车原野', image: '/deci/static/assets/atlas/world-0.png' },
  { name: '云帆空港', image: '/deci/static/assets/atlas/world-1.png' },
  { name: '星轨天文台', image: '/deci/static/assets/atlas/world-2.png' }
]

// Self-rated cards and personalised review decks do not award map stars.
const {eligible,openLevel} = progressionModule
function starsFor(round) {
  if (!eligible(round)) return 0
  if (round.rule) return rules.tier(round).stars
  if (round.correct === 8) return 3
  return round.correct >= 6 ? 2 : 1
}
function recordStars(map, round) {
  const stars = starsFor(round)
  const key=round.rule && round.rule.progressKey || round.theme
  if (stars) map[key] = Math.max(map[key] || 0, stars)
  return stars
}
function starLabel(n) { return '★'.repeat(n) + '☆'.repeat(3 - n) }
function routeMap(data,stage) {
  const chapters=rules.chapters(stage)
  const stops=chapters.map((chapter,index)=>{
    const earned=data.stars[chapter.progressKey]||0
    const passed=!!data.passed[chapter.progressKey]
    const locked=!openLevel(data,stage,index,chapters)
    return {...chapter,n:index+1,earned,stars:starLabel(earned),passed,locked,
      status:passed?'已通关':locked?'待解锁':'可挑战'}
  })
  return {world:worlds[stage],stops,totalStars:stops.reduce((sum,s)=>sum+s.earned,0),
    maxStars:stops.reduce((sum,s)=>sum+Math.max(s.earned,s.maxStars),0)}
}
export default {worlds, recordStars, starLabel, routeMap}
