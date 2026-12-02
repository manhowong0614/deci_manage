import checkinModule from './check-in.js'
import challengeModule from './challenge.js'
const {learningDay}=checkinModule
const goods = [
  {id:'leaf',title:'树梢邮局',price:15,passage:'A bird drops a green leaf on my desk. There is a tiny map on it. The map leads to a nest in the old tree.', question:'地图画在哪里？',choices:['叶子上','书桌上'],key:0},
  {id:'cloud',title:'云港来信',price:30,passage:'Two tickets have the same date. Only one says “island”. Mei checks the destination before she gives the right ticket to a passenger.',question:'小梅凭什么分辨两张船票？',choices:['日期','目的地'],key:1},
  {id:'orbit',title:'星图档案',price:45,passage:'Our first forecast assumed a clear sky. After clouds appeared, the team revised its plan and recorded why the original assumption failed.',question:'团队为何修改观测计划？',choices:['原计划的前提发生变化','记录已经全部完成'],key:0}
]
function wallet(d) {
  if(!d.wallet)d.wallet={balance:0,bests:{},firstDay:'',entries:[],owned:{},badge:''}
  return d.wallet
}
function award(d,round) {
  const w=wallet(d)
  if(['review','flash'].includes(round.mode)||round.correct<=0)return 0
  w.settled=w.settled||{}
  if(Object.prototype.hasOwnProperty.call(w.settled,round.id))return w.settled[round.id]
  const key=round.coinKey || (round.rule && round.rule.progressKey || round.theme)+'/'+round.mode
  const day=learningDay(Date.now())
  const best=w.bests[key]||0
  w.rewardMax=w.rewardMax||{}
  const credited=w.rewardMax[key]===undefined?best*2:w.rewardMax[key]
  const target=round.rule?challengeModule.tier(round).coins:round.correct*2
  const amount=Math.max(0,target-credited)+(w.firstDay===day?0:5)
  w.rewardMax[key]=Math.max(credited,target)
  w.settled[round.id]=amount
  w.firstDay=day
  w.bests[key]=Math.max(best,round.correct)
  if(amount){w.balance+=amount;w.entries.unshift({id:round.id,title:round.theme,amount,at:Date.now(),after:w.balance})}
  return amount
}
function redeem(d,id) {
  const g=goods.find(x=>x.id===id), w=wallet(d)
  if(!g||w.owned[id])return false
  if(w.balance<g.price)return false
  w.balance-=g.price;w.owned[id]={solved:false}
  w.entries.unshift({id:'redeem/'+id,title:g.title,amount:-g.price,at:Date.now(),after:w.balance})
  return true
}
export default {goods,wallet,award,redeem}
