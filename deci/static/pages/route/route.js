import learning from '../../lib/learning.js'
import progression from '../../lib/progression.js'
import rules from '../../lib/challenge.js'
import worldsModule from '../../lib/worlds.js'
import appearanceModule from '../../lib/appearance.js'
import web from '../../browser.js'
const {routeMap}=worldsModule

export default appearanceModule.register({
  data:{stops:[],selected:-1,detail:null,rewardsOpen:false},
  onLoad(query){
    this.initialLevel=query.level===undefined?-1:Number(query.level)
  },
  onShow(){
    const data=learning.load()
    const {stage,level}=progression.route(data)
    const map=routeMap(data,stage)
    const requested=this.initialLevel===undefined?this.data.selected:this.initialLevel
    this.initialLevel=undefined
    this.setData({...map,stage,level,passedCount:map.stops.filter(s=>s.passed).length})
    this.select(requested,false)
  },
  onReady(){
    if(this.data.selected>=0)this.scrollToChapter()
  },
  scrollToChapter(){
    web.pageScrollTo({selector:'#chapter-'+this.data.selected,duration:this.data.motion==='quiet'?0:180})
  },
  select(index,scroll){
    const {stage,stops}=this.data
    const stop=stops[index]
    if(!stop){
      this.setData({selected:-1,detail:null,rewardsOpen:false})
      return
    }
    const rule=rules.snapshot(stage,index)
    const words=rules.pool(stage,rule)
    const previous=stops[index-1]
    const unlock=previous?'在「'+previous.name+'」取得 '+previous.passStars+' 星后解锁。':'首关已开放，可直接挑战。'
    const pass=rule.tiers.find(t=>t.stars>=rule.passStars)
    const boss=stop.boss&&!stop.passed
    const modes=boss?'首领试炼（听音、语境、拼写、组句）':learning.modes.map(m=>m.name).join('、')
    this.setData({selected:index,rewardsOpen:false,detail:{words,rule,unlock,modes,boss,
      passCount:pass.min,examples:words.slice(0,3).map(w=>w.en+'（'+w.zh+'）').join('、')}},
      ()=>{if(scroll)this.scrollToChapter()})
  },
  toggle(e){
    const index=Number(e.currentTarget.dataset.i)
    this.select(this.data.selected===index?-1:index,true)
  },
  toggleRewards(){this.setData({rewardsOpen:!this.data.rewardsOpen})},
  choose(){
    const {selected,stage}=this.data
    const data=learning.load()
    if(progression.route(data).stage!==stage || !progression.openLevel(data,stage,selected))return
    learning.write(d=>{d.level=selected})
    web.navigateTo({url:'/deci'})
  }
})
