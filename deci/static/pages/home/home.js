import R from '../../lib/challenge.js'
import L from '../../lib/learning.js'
import B from '../../lib/books.js'
import C from '../../lib/coins.js'
import checkIn from '../../lib/check-in.js'
import P from '../../lib/progression.js'
import worldsModule from '../../lib/worlds.js'
import appearanceModule from '../../lib/appearance.js'
import web from '../../browser.js'
const {routeMap}=worldsModule
export default appearanceModule.register({
  data:{mode:'clear',tip:L.modes[0].tip,ready:false},
  onLoad(){R.refresh()},
  onShow(){
    const d=L.load(),current=P.route(d)
    if(!current){this.setData({ready:false});return}
    const {stage,level}=current
    const map=routeMap(d,stage)
    const boss=P.bossTrial(d,stage,level)
    const allowed=boss?L.modes.filter(m=>m.id==='gauntlet'):L.modes
    const selected=allowed.find(m=>m.id===this.data.mode)||allowed[0]
    this.navigating=false
    const book=B.selected(d,stage),unit=book?B.unit(d,book):null
    const badge=C.goods.find(g=>g.id===d.wallet.badge)
    this.refreshCheckIn(d)
    const rule=R.snapshot(stage,level)
    this.setData({rule,previewWords:R.pool(stage,rule),book,unit,groups:unit?Array.from({length:Math.ceil(unit.words.length/8)},(_,i)=>'第 '+(i+1)+' 组'):[],part:0,coins:d.wallet.balance,badge:badge?badge.title:'',ready:true,stage,level,...map,modes:allowed,
      mode:selected.id,tip:selected.tip,boss,identity:d.identity===null?'体验航线':L.stages[stage].name+'生',
      wrong:L.wordList(d).filter(w=>w.wrong).length})
    this.showRoutePage(Math.floor(level/4))
  },
  showRoutePage(page){
    const stops=this.data.stops
    this.setData({routePage:page,pageCount:Math.ceil(stops.length/4),visibleStops:stops.slice(page*4,page*4+4)})
  },
  turnRoute(e){
    const page=this.data.routePage+Number(e.currentTarget.dataset.delta)
    if(page>=0 && page<this.data.pageCount)this.showRoutePage(page)
  },
  refreshCheckIn(d){
    const now=Date.now()
    this.setData({checkIn:checkIn.dailyCheckIn(d,now),coins:d.wallet.balance,growth:P.overview(d.bests,d.checkInXp)})
    clearTimeout(this.dayTimer)
    this.dayTimer=setTimeout(()=>this.refreshCheckIn(L.load()),checkIn.untilTomorrow(now))
  },
  onHide(){clearTimeout(this.dayTimer)},
  onUnload(){clearTimeout(this.dayTimer)},
  dailyTap(){
    const d=L.load(),status=checkIn.dailyCheckIn(d)
    if(status.state==='pending'){
      this.openMode(this.data.modes[0])
      return
    }
    let earned=0
    if(status.state==='ready')L.write(data=>{earned=checkIn.claimCheckIn(data)})
    this.refreshCheckIn(L.load())
    if(earned)web.showToast({title:'打卡成功，+'+earned+' 经验值',icon:'none'})
  },
  showRoute(e){
    if(this.navigating)return
    this.navigating=true
    const level=e.currentTarget.dataset.i
    const url='/deci/route'+(level===undefined?'':'?level='+level)
    web.navigateTo({url,fail:()=>{this.navigating=false;web.showToast({title:'路线图打开失败，请重试',icon:'none'})}})
  },
  settings(){web.navigateTo({url:'/deci/settings'})},
  navigate(url){
    if(this.navigating)return
    this.navigating=true
    web.showLoading({title:'正在准备词卡',mask:true})
    web.navigateTo({url,fail:()=>{this.navigating=false;web.showToast({title:'打开失败，请重试',icon:'none'})},complete:()=>web.hideLoading()})
  },
  modeTap(e){
    this.openMode(this.data.modes[Number(e.currentTarget.dataset.i)])
  },
  openMode(m){
    const page=m.id==='pair'?'game':'play'
    this.navigate('/deci/'+page+'?mode='+m.id+'&level='+this.data.level)
  },
  chooseUnit(e){
    const b=this.data.book,u=b.units[Number(e.detail.value)]
    L.write(d=>{d.bookUnits=d.bookUnits||{};d.bookUnits[b.id]=u.id});this.onShow()
  },
  group(e){this.setData({part:Number(e.detail.value)})},
  bookPlay(){this.navigate('/deci/book?part='+this.data.part)},
  shop(){web.navigateTo({url:'/deci/shop'})},
  review(){web.navigateTo({url:'/deci/play?mode=review'})}
})
