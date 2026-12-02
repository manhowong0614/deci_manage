import L from '../../lib/learning.js'
import P from '../../lib/progression.js'
import B from '../../lib/books.js'
import A from '../../lib/appearance.js'
import web from '../../browser.js'
export default A.register({
  data:{options:L.stages.map(s=>({name:s.name+'生'})),themes:A.themes},
  onLoad(){
    const d=L.load(),prefs=web.getStorageSync('quest.appearance')||{}
    this.selections=Object.assign({},d.books)
    this.setData({themeId:prefs.themeId||'green',light:prefs.light||'day'})
    this.stage(d.identity===null?0:d.identity)
  },
  stage(i){
    const choices=[{id:'',label:'暂不选教材'},...B.available(i).map(b=>({id:b.id,edition:b.edition,grade:b.grade,volume:b.volume}))]
    this.setData({selected:i,books:choices,bookIndex:Math.max(0,choices.findIndex(b=>b.id===this.selections[i]))})
  },
  choose(e){this.stage(Number(e.currentTarget.dataset.i))},
  book(e){
    const i=Number(e.detail.value),selected=this.data.books[i]
    if(!selected)return
    this.selections[this.data.selected]=selected.id
    this.setData({bookIndex:i})
  },
  look(e){
    const {field,value}=e.currentTarget.dataset
    A.setPreference(this,field,value)
  },
  confirm(){
    const stage=this.data.selected
    L.write(d=>{d.positions=d.positions||{};if(d.identity!==null)d.positions[d.identity]=d.level
      d.books=this.selections;d.identity=stage;d.stage=stage
      const saved=d.positions[stage]||0;d.level=P.openLevel(d,stage,saved)?saved:0
    });web.navigateTo({url:'/deci'})
  }
})
