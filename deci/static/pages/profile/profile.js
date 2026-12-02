import L from '../../lib/learning.js'
import P from '../../lib/progression.js'
import books from '../../lib/books.js'
import appearance from '../../lib/appearance.js'
import web from '../../browser.js'
export default appearance.register({
  data:{},
  onShow(){
    const d=L.load(), words=L.wordList(d),recent=d.rounds.filter(r=>Date.now()-r.at<7*86400000)
    const quizzes=recent.filter(r=>r.mode!=='flash')
    const total=quizzes.reduce((a,r)=>a+r.total,0),correct=quizzes.reduce((a,r)=>a+r.correct,0)
    const book=books.selected(d,d.identity)
    this.setData({bookName:book?book.edition:'去设置',coins:d.wallet.balance,growth:P.overview(d.bests,d.checkInXp),identity:d.identity===null?'待选择':L.stages[d.identity].name+'生',learned:words.filter(w=>w.seen).length,wrong:words.filter(w=>w.wrong).length,weak:words.some(w=>w.misses),rounds:d.rounds.length,member:L.member(d),used:!!d.trial,days:Math.max(0,Math.ceil((d.trial+7*86400000-Date.now())/86400000)),recent:recent.length,rate:total?Math.round(correct/total*100)+'%':'—'})
  },
  setLight(e){appearance.setPreference(this,'light',e.currentTarget.dataset.value)},
  shop(){web.navigateTo({url:'/deci/shop'})},
  settings(){web.navigateTo({url:'/deci/settings'})},
  activate(){L.write(d=>{if(!d.trial)d.trial=Date.now()});this.onShow()},
  weak(){if(this.data.member&&this.data.weak)web.navigateTo({url:'/deci/play?mode=review&source=weak'})},
  library(){web.navigateTo({url:'/deci/library'})}
})
