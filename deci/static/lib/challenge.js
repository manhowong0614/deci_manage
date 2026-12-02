import bundled from './published-rules.js'
import stages from '../vocabulary.js'
import web from '../browser.js'
let current=bundled
// Published chapter keys are stable stage-index pairs. Additional chapters draw
// from the same stage's complete word packs (audio, sentences and articles).
function chapters(stage,release=current){
  if(!stages[stage])return []
  const entries=[]
  for(let i=0;release.chapters[stage+'-'+i];i++){
    const key=stage+'-'+i, r=release.chapters[key]
    const original=stages[stage].levels[i]
    entries.push({key,name:r.name,progressKey:original?original.name:'chapter/'+key,
      boss:r.boss===undefined?i===stages[stage].levels.length-1:r.boss,
      count:r.count,passStars:r.passStars,maxStars:r.tiers[r.tiers.length-1].stars})
  }
  return entries
}
function valid(release){
  if(!release||!Number.isSafeInteger(release.version)||!release.chapters||Array.isArray(release.chapters))return false
  const keys=Object.keys(release.chapters)
  if(!stages.every((s,i)=>s.levels.every((_,j)=>release.chapters[i+'-'+j])))return false
  return keys.every(key=>{
    if(!/^(0|[1-9]\d*)-(0|[1-9]\d*)$/.test(key))return false
    const [i,j]=key.split('-').map(Number), s=stages[i], r=release.chapters[key]
    if(!s || !r || (j>0&&!release.chapters[i+'-'+(j-1)]) || typeof r.name!=='string' || !r.name.trim())return false
    if(r.boss!==undefined&&typeof r.boss!=='boolean')return false
    if(!Array.isArray(r.pool)||!r.pool.length||!r.pool.every(p=>Number.isInteger(p)&&s.levels[p]))return false
    if(s.levels[j]&&!r.pool.includes(j))return false
    const boss=r.boss===undefined?j===s.levels.length-1:r.boss
    const count=new Set(r.pool.flatMap(p=>s.levels[p].pairs.map(pair=>pair[0]))).size
    return Number.isInteger(r.count)&&r.count>=(boss?4:1)&&r.count<=count&&[1,2,3].includes(r.passStars)&&Array.isArray(r.tiers)&&r.tiers.length>0&&r.tiers.every(t=>t&&typeof t==='object')&&r.tiers[0].min===0&&r.tiers[0].coins===0&&r.tiers[0].xp===0&&r.tiers[r.tiers.length-1].stars>=r.passStars&&r.tiers.every((t,k)=>{
      const prev=r.tiers[k-1]
      return ['min','stars','xp','coins'].every(key=>Number.isSafeInteger(t[key])&&t[key]>=0)&&t.min<=r.count&&t.stars<=3&&(!prev||(t.min>prev.min&&t.stars>=prev.stars&&t.xp>=prev.xp&&t.coins>=prev.coins))
    })
  })
}
function activate(r){if(valid(r)&&r.version>current.version)current=r}
function refresh(){
  activate(web.getStorageSync('quest.rule-release'))
}
function snapshot(stage,level){return Object.assign({},current.chapters[stage+'-'+level],{version:current.version,progressKey:chapters(stage)[level].progressKey})}
function tier(round){return round.rule.tiers.filter(t=>t.min<=round.correct).pop()}
function pool(stage,rule){
  const words=new Map()
  for(const index of rule.pool)for(const [en,zh] of stages[stage].levels[index].pairs)words.set(en,{en,zh})
  return [...words.values()]
}
export default {chapters,snapshot,tier,pool,refresh,valid,activate}
