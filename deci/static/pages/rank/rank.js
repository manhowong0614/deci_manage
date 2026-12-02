import L from '../../lib/learning.js'
import appearanceModule from '../../lib/appearance.js'
import web from '../../browser.js'
export default appearanceModule.register({
  data:{period:0,filter:0,periods:['近七天','全部'],filters:['全部玩法',...L.modes.filter(m=>m.id!=='flash').map(m=>m.name),'教材挑战','错词复习']},
  onShow(){this.refresh()},
  refresh(){
    const {period,filter,filters}=this.data
    const rows=L.load().rounds.filter(r=>r.mode!=='flash' && (period===1||Date.now()-r.at<7*86400000)&&(!filter||L.modeName(r.mode)===filters[filter]))
      .sort((a,b)=>b.correct/b.total-a.correct/a.total || b.correct-a.correct || b.at-a.at)
      .map(r=>Object.assign({},r,{name:L.modeName(r.mode),rate:Math.round(r.correct/r.total*100),date:(new Date(r.at).getMonth()+1)+'月'+new Date(r.at).getDate()+'日'}))
    this.setData({rows})
  },
  periodTap(e){this.setData({period:Number(e.currentTarget.dataset.i)});this.refresh()},
  filter(e){this.setData({filter:Number(e.detail.value)});this.refresh()},
  home(){web.navigateTo({url:'/deci'})}
})
