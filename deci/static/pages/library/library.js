import L from '../../lib/learning.js'
import appearanceModule from '../../lib/appearance.js'
import web from '../../browser.js'
export default appearanceModule.register({
  data:{tabs:['学过的词','我的收藏','错题本'],tab:0,query:''},
  onShow(){this.refresh()},
  refresh(){
    const {tab,query}=this.data,rows=L.wordList(L.load())
    const group=rows.filter(w=>tab===2?w.wrong:tab===1?w.saved:w.seen>0)
    this.setData({counts:[rows.filter(w=>w.seen>0).length,rows.filter(w=>w.saved).length,rows.filter(w=>w.wrong).length],size:group.length,rows:group.filter(w=>(w.en+' '+w.zh).includes(query.trim().toLowerCase())).reverse()})
  },
  tabTap(e){this.setData({tab:Number(e.currentTarget.dataset.i),query:''});this.refresh()},
  search(e){this.setData({query:e.detail.value});this.refresh()},
  clearSearch(){this.setData({query:''});this.refresh()},
  save(e){L.bookmark(this.data.rows[e.currentTarget.dataset.i]);this.refresh()},
  train(){web.navigateTo({url:'/deci/play?'+(this.data.tab===2?'mode=review':'mode=flash&source=saved')})},
  home(){web.navigateTo({url:'/deci'})}
})
