import sentences from './sentences.js'
import stages from '../vocabulary.js'
const price=12
function preview(data){
  const stage=stages[data.identity===null?0:data.identity]
  const glossary=new Map(stage.levels.flatMap(l=>l.pairs))
  const unique=new Set(),items=[]
  const rows=Object.values(data.words).filter(w=>w.misses>0&&glossary.get(w.en)===w.zh&&sentences[w.en])
  rows.sort((a,b)=>Number(b.wrong)-Number(a.wrong)||b.misses-a.misses||a.en.localeCompare(b.en))
  for(const w of rows){
    if(unique.has(w.en))continue
    const s=sentences[w.en],sentence=s.chunks.join(' ')
    unique.add(w.en);items.push({en:w.en,zh:w.zh,sentence,translation:s.zh,cloze:sentence.replace(new RegExp('\\b'+w.en+'\\b','i'),'_____')})
    if(items.length===5)break
  }
  if(items.length<3)return null
  return {id:'v1-'+Array.from(unique).sort().join('-'),items}
}
function buy(data,plan){
  const current=preview(data),w=data.wallet
  if(!current||current.id!==plan.id)return false
  w.plans=w.plans||{}
  if(w.plans[plan.id])return true
  if(w.balance<price)return false
  w.balance-=price
  w.plans[plan.id]={...current,at:Date.now(),latest:null}
  w.entries.unshift({id:'plan/'+plan.id,title:'错词处方',amount:-price,at:Date.now(),after:w.balance})
  return true
}
export default {preview,buy,price}
