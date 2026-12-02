import L from '../../lib/learning.js'
import B from '../../lib/books.js'
import appearanceModule from '../../lib/appearance.js'
import web from '../../browser.js'
export default appearanceModule.register({
  data:{guide:L.modeTip('book'),index:0,done:false,checked:false,correct:0},
  onLoad(q){
    const d=L.load(),stage=d.identity===null?0:d.identity
    this.book=B.selected(d,stage)
    if(!this.book){web.navigateTo({url:'/deci'});return}
    this.unit=B.unit(d,this.book)
    const sets=Math.ceil(this.unit.words.length/8)
    this.part=Math.min(sets-1,Math.max(0,Math.trunc(Number(q.part))||0))
    this.words=L.shuffle(this.unit.words.slice(this.part*8,this.part*8+8)).map(w=>Object.assign({},w,{sense_id:[this.book.id,this.unit.id,w.en,w.zh].join('/')}))
    this.roundId=L.sessionId()
    this.setData({previewWords:this.words,title:this.unit.name,edition:this.book.edition,volume:this.book.volume,total:this.words.length,part:this.part+1})
    this.question()
  },
  question(){
    const word=this.words[this.data.index]
    const pool=this.unit.words.concat(L.stages.flatMap(s=>s.levels.flatMap(l=>l.pairs.map(([en,zh])=>({en,zh})))))
    const others=[...new Set(pool.filter(w=>w.en!==word.en&&w.zh!==word.zh).map(w=>w.zh))]
    this.setData({word,choices:L.shuffle([word.zh,...L.shuffle(others).slice(0,3)]),checked:false,chosen:''})
  },
  pick(e){
    if(this.data.checked||this.data.done)return
    const chosen=this.data.choices[Number(e.currentTarget.dataset.i)],ok=chosen===this.data.word.zh
    L.answer(this.data.word,ok,false)
    this.setData({checked:true,chosen,correct:this.data.correct+Number(ok)})
  },
  next(){
    if(!this.data.checked||this.data.done)return
    if(this.data.index+1<this.words.length){this.setData({index:this.data.index+1});this.question();return}
    const reward=L.finish({id:this.roundId,mode:'book',theme:this.book.edition+' · '+this.unit.name,coinKey:['book',this.book.id,this.unit.id,this.part].join('/'),total:this.words.length,correct:this.data.correct,score:this.data.correct*100})
    this.setData({done:true,reward})
  },
  shop(){web.navigateTo({url:'/deci/shop'})},
  home(){web.navigateTo({url:'/deci'})}
})
