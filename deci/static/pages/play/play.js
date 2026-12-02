import R from '../../lib/challenge.js'
import L from '../../lib/learning.js'
import worldsModule from '../../lib/worlds.js'
import P from '../../lib/progression.js'
import sentences from '../../lib/sentences.js'
import articles from '../../lib/articles.js'
import appearanceModule from '../../lib/appearance.js'
import web from '../../browser.js'
const {worlds,starLabel} = worldsModule
const allWords = [].concat(...L.stages.map(s=>[].concat(...s.levels.map(l=>l.pairs.map(([en,zh])=>({en,zh}))))))

function board(words) {
  return L.shuffle([].concat(...words.map(w=>['en','zh'].map(side=>({
    key:w.en+'-'+side, word:w.en, text:w[side], state:''
  })))))
}
function fragments(text, words) {
  return text.match(/[A-Za-z]+|[^A-Za-z]+/g).map((text,i)=>{
    const word=words.find(w=>w.en===text.toLowerCase())
    return {id:i,text,en:word ? word.en : ''}
  })
}

export default appearanceModule.register({
  data:{phase:'',message:'',selected:'',answerText:'',detail:null},
  onLoad(q){
    const d=L.load(), current=P.route(d,q.level)
    if(!current){web.redirectTo({url:'/deci/settings'});return}
    const {stage,level}=current
    if (q.source && !['saved','weak'].includes(q.source)) delete q.source
    if (q.source === 'weak') q.mode = 'review'
    if (q.mode !== 'review' && !L.modes.some(mode => mode.id === q.mode)) q.mode = 'clear'
    if (q.mode === 'pair') { web.redirectTo({url:'/deci/game?level='+current.level}); return }
    const training=q.mode==='review' || q.source==='saved'
    const boss=P.bossTrial(d,stage,level)
    const mode=training ? (q.source==='saved'?'flash':'review') : boss?'gauntlet':q.mode||'clear'
    this.route=current
    this.training=training
    this.rule=R.snapshot(stage,level)
    let list=R.pool(stage,this.rule)
    this.theme=this.rule.name
    if(q.source || mode==='review'){
      const rows=L.wordList(d)
      if(q.source==='weak' && !L.member(d)){web.navigateBack();return}
      if(q.source==='saved') list=rows.filter(w=>w.saved)
      else if(q.source==='weak') list=rows.filter(w=>w.misses).sort((a,b)=>b.misses-a.misses).slice(0,8)
      else list=rows.filter(w=>w.wrong)
      this.theme=q.source==='saved'?'收藏词库':q.source==='weak'?'薄弱词专练':'错题本'
    }
    this.words=L.shuffle(list).slice(0,training?8:this.rule.count)
    this.missed=new Set()
    this.roundId=L.sessionId()
    const title=L.modeName(mode)
    web.setNavigationBarTitle({title})
    this.setData({guide:L.modeTip(mode),previewWords:this.words,world:worlds[stage],icon:mode==='review'?'library':mode,mode,title,theme:this.theme,total:this.words.length,count:0,score:0})
    if(!this.words.length){this.setData({phase:'empty'});return}
    if(mode==='article'){
      this.setData({phase:'read',tokens:fragments(this.rule.pool.map(i=>articles[stage][i]).join(' '),list)})
    }else if(mode==='clear'){
      this.setData({phase:'clear',cards:board(this.words.slice(0,4))})
    }else this.question()
  },
  onHide(){if(this.audio)this.audio.stop()},
  shop(){web.navigateTo({url:'/deci/shop'})},
  onUnload(){clearTimeout(this.feedback);if(this.audio)this.audio.destroy()},
  bookmark(){
    const word=this.data.detail || this.data.current
    if(!word)return
    this.setData({saved:L.bookmark(word)})
  },
  inspect(e){
    const word=this.words.find(w=>w.en===e.currentTarget.dataset.en)
    if(word)this.setData({detail:word,saved:!!(L.load().words[word.sense_id||word.en]||{}).saved})
  },
  question(){
    if(this.data.count>=this.words.length){this.complete();return}
    const word=this.words[this.data.count]
    const kind=this.data.mode==='gauntlet'?['listen','context','spell','order'][this.data.count%4]:this.data.mode
    const sentence=sentences[word.en]
    let pieces=[]
    if(kind==='order'){
      pieces=L.shuffle(sentence.chunks.map((text,id)=>({text,id,used:false})))
      if(pieces.every((p,i)=>p.id===i))pieces.push(pieces.shift())
    }
    const full=sentence?sentence.chunks.join(' '):''
    const cloze=kind==='context'?full.replace(new RegExp('\\b'+word.en+'\\b','i'),'_____'):''
    const n=Math.max(1,Math.floor(word.en.length/3)), start=Math.max(1,Math.floor((word.en.length-n)/2))
    this.letters=word.en.slice(start,start+n)
    const source=this.words.length>=4 ? this.words : allWords
    const pool=source.filter(w=>w.en!==word.en)
    const wanted=new Set([word.zh]), distractors=[]
    for(const w of L.shuffle(pool.concat(allWords))){
      if(w.en===word.en||wanted.has(w.zh)||distractors.some(x=>x.en===w.en))continue
      wanted.add(w.zh);distractors.push(w);if(distractors.length===3)break
    }
    const choices=L.shuffle([word,...distractors]).map(w=>({id:w.en,text:['listen','context'].includes(kind)?w.en:w.zh}))
    let guide=L.modeTip(kind==='article'?'articleQuiz':kind)
    if(this.data.mode==='gauntlet' && this.data.count===0){
      guide=L.modeTip('gauntlet')+'达到 '+this.rule.passStars+' 星即可通关。'+guide
    }
    const guideLabel=this.data.mode==='gauntlet'?'本题 · '+L.modeName(kind):'本关玩法'
    this.setData({phase:'question',kind,guide,guideLabel,sentence:full,translation:sentence?sentence.zh:'',cloze,pieces,built:[],current:word,detail:null,choices,answered:false,flipped:false,selected:'',message:'',answerText:'',mask:word.en.slice(0,start)+'_'.repeat(n)+word.en.slice(start+n),saved:!!(L.load().words[word.sense_id||word.en]||{}).saved})
  },
  piece(e){
    if(this.data.answered)return
    const id=Number(e.currentTarget.dataset.id),pieces=this.data.pieces
    const p=pieces.find(x=>x.id===id)
    if(!p || p.used)return
    p.used=true
    this.setData({pieces,built:this.data.built.concat(p)})
  },
  undo(){
    if(this.data.answered||!this.data.built.length)return
    const built=this.data.built.slice(),id=built.pop().id,pieces=this.data.pieces
    pieces.find(p=>p.id===id).used=false
    this.setData({built,pieces})
  },
  checkOrder(){
    if(this.data.built.length===this.data.pieces.length)this.grade(this.data.built.every((p,i)=>p.id===i))
  },
  pronounce(){
    if(!this.audio){
      this.audio=web.createInnerAudioContext()
      this.audio.onError(()=>web.showToast({title:'播放失败，请重试',icon:'none'}))
    }
    this.audio.stop()
    this.audio.src='/deci/static/assets/voice/'+this.data.current.en+'.wav'
    this.audio.play()
  },
  flip(){this.setData({flipped:true})},
  type(e){this.setData({answerText:e.detail.value})},
  submit(){
    const value=this.data.answerText.trim().toLowerCase()
    if(!value){web.showToast({title:'先输入缺少的字母',icon:'none'});return}
    this.grade(value===this.letters||value===this.data.current.en)
  },
  choice(e){const id=e.currentTarget.dataset.id;if(this.data.answered)return;this.setData({selected:id});this.grade(id===this.data.current.en)},
  selfRate(e){this.grade(e.currentTarget.dataset.grade==='yes')},
  grade(correct){
    if(this.data.answered || this.data.phase!=='question')return
    const w=this.data.current
    L.answer(w,correct,this.data.mode==='review')
    if(!correct)this.missed.add(w.sense_id||w.en)
    this.setData({answerCorrect:correct,answered:true,score:this.data.score+(correct?100:0),message:(correct?'记对了':'再记一遍')+' · '+w.en+'　'+w.zh})
  },
  advance(){
    if(!this.data.answered)return
    this.setData({count:this.data.count+1})
    this.question()
  },
  pick(e){
    if(this.busy || this.data.phase!=='clear')return
    const cards=this.data.cards, card=cards[e.currentTarget.dataset.i]
    if(card.state==='gone')return
    const a=cards.find(c=>c.state==='selected')
    if(!a){card.state='selected';this.setData({cards});return}
    if(a===card){a.state='';this.setData({cards});return}
    this.busy=true
    const ok=a.word===card.word
    const target=this.words.find(w=>w.en===a.word)
    if(!ok)this.missed.add(a.word)
    L.answer(target,ok,false)
    a.state=card.state=ok?'good':'bad'
    this.setData({cards,message:ok?target.en+' · '+target.zh:'意思不同，再找找。'})
    this.feedback=setTimeout(()=>{
      this.busy=false
      a.state=card.state=ok?'gone':''
      const count=this.data.count+Number(ok)
      this.setData({count,score:this.data.score+(ok&&!this.missed.has(a.word)?100:0),cards:ok && count%4===0 && count<this.words.length?board(this.words.slice(count,count+4)):cards})
      if(count===this.words.length)this.complete()
    },420)
  },
  complete(){
    const {score,total,mode}=this.data
    const reward=L.finish({rule:this.training?undefined:this.rule,id:this.roundId,mode,theme:this.theme,score,total,correct:total-this.missed.size})
    const updated=L.load(),stored=updated.words
    const {stage,level}=this.route
    const next=level+1
    const nextOpen=!this.training && mode!=='flash' && P.openLevel(updated,stage,next)
    this.setData({clearedFinal:level===R.chapters(stage).length-1&&mode==='gauntlet'&&reward.stars>=this.rule.passStars,reward,nextOpen,nextTitle:nextOpen?R.chapters(stage)[next].name:''})
    this.setData({phase:'result',stars:reward.stars?starLabel(reward.stars):'',firstCorrect:total-this.missed.size,reviewWords:this.words.map(w=>({sense_id:w.sense_id||w.en,en:w.en,zh:w.zh,missed:this.missed.has(w.sense_id||w.en),saved:!!(stored[w.sense_id||w.en]||{}).saved})),wrong:L.wordList(L.load()).filter(w=>w.wrong).length})
  },
  next(){
    if(!this.data.nextOpen)return
    L.write(d=>{d.level=this.route.level+1})
    web.navigateTo({url:'/deci'})
  },
  resultSave(e){
    const i=Number(e.currentTarget.dataset.i),rows=this.data.reviewWords.slice()
    rows[i]=Object.assign({},rows[i],{saved:L.bookmark(rows[i])})
    this.setData({reviewWords:rows})
  },
  home(){web.navigateTo({url:'/deci'})},
  review(){web.redirectTo({url:'/deci/play?mode=review'})}
})
