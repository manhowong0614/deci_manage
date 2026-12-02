import L from '../../lib/learning.js'
import appearanceModule from '../../lib/appearance.js'
import web from '../../browser.js'
export default appearanceModule.register({
  data:{guide:'读英文句子，结合中文提示，在输入框中写出句子缺少的英文单词。点「核对」查看正确拼写和完整例句。完成整组练习后，可以查看这次写错了哪些词。',index:0,checked:false,input:'',done:false},
  onLoad(q){
    const plans=L.load().wallet.plans||{}
    const plan=Object.hasOwn(plans,q.id) && plans[q.id]
    if(!plan){web.navigateBack();return}
    this.plan=plan;this.missed=[]
    this.setData({total:plan.items.length,last:plan.latest})
    this.question()
  },
  question(){this.setData({word:this.plan.items[this.data.index],input:'',checked:false})},
  type(e){this.setData({input:e.detail.value})},
  check(){
    if(this.data.checked||!this.data.input.trim())return
    const w=this.data.word,correct=this.data.input.trim().toLowerCase()===w.en.toLowerCase()
    if(!correct)this.missed.push(w.en)
    L.answer(w,correct,false)
    this.setData({checked:true,correct})
  },
  next(){
    if(!this.data.checked||this.data.done)return
    const i=this.data.index+1
    if(i<this.plan.items.length){this.setData({index:i});this.question();return}
    const report={correct:i-this.missed.length,total:i,missed:this.missed.join('、'),at:Date.now()}
    L.write(d=>{d.wallet.plans[this.plan.id].latest=report})
    this.setData({done:true,report})
  },
  back(){web.navigateBack()}
})
