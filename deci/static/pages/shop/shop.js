import L from '../../lib/learning.js'
import C from '../../lib/coins.js'
import clinic from '../../lib/clinic.js'
import appearanceModule from '../../lib/appearance.js'
import web from '../../browser.js'
export default appearanceModule.register({
  data:{reading:'',feedback:''},
  onShow(){this.refresh()},
  refresh(){
    const d=L.load(),w=d.wallet,plan=clinic.preview(d)
    this.setData({plan,planWords:plan?plan.items.map(i=>i.en).join(' · '):'',planOwned:!!(plan&&(w.plans||{})[plan.id]),plans:Object.values(w.plans||{}).map(p=>({id:p.id,label:p.items.map(i=>i.en).join(' · ')}))})
    this.setData({balance:w.balance,entries:w.entries.slice(0,20),goods:C.goods.map(g=>Object.assign({},g,{owned:!!w.owned[g.id],solved:!!(w.owned[g.id]||{}).solved,worn:w.badge===g.id}))})
  },
  review(){web.navigateTo({url:'/deci/play?mode=review'})},
  study(id){web.navigateTo({url:'/deci/clinic?id='+encodeURIComponent(id)})},
  openPlan(e){this.study(e.currentTarget.dataset.id)},
  getPlan(){
    const plan=this.data.plan
    if(!plan)return
    if(this.data.planOwned){this.study(plan.id);return}
    if(this.data.balance<clinic.price){web.showToast({title:'金币不足，可先做免费回练',icon:'none'});return}
    web.showModal({title:'兑换这组错词练习？',content:'12 金币 · '+this.data.planWords+'。包含语境拼写、答后讲解及免费重测。',success:r=>{
      if(!r.confirm)return
      let ok=false;L.write(d=>{ok=clinic.buy(d,plan)});this.refresh()
      if(ok)this.study(plan.id)
      else web.showToast({title:'词单或余额有变化，请刷新',icon:'none'})
    }})
  },
  item(e){
    const g=this.data.goods[e.currentTarget.dataset.i]
    if(g.owned){this.setData({reading:g.id,story:g,feedback:''});return}
    if(this.data.balance<g.price){web.showToast({title:'金币不足，再挑战一局吧',icon:'none'});return}
    web.showModal({title:'兑换'+g.title,content:'使用 '+g.price+' 金币解锁故事与徽章任务？',success:r=>{
      if(!r.confirm)return
      L.write(d=>C.redeem(d,g.id));this.refresh()
      if(L.load().wallet.owned[g.id])this.setData({reading:g.id,story:g,feedback:''})
    }})
  },
  answer(e){
    const g=this.data.story,ok=Number(e.currentTarget.dataset.i)===g.key
    if(ok)L.write(d=>{if(d.wallet.owned[g.id]){d.wallet.owned[g.id].solved=true;d.wallet.badge=g.id}})
    this.refresh();this.setData({feedback:ok?'答对了！「'+g.title+'」徽章已佩戴。':'再读一次故事，找找依据。'})
  },
  close(){this.setData({reading:'',feedback:''})}
})
