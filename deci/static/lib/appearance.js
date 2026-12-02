import web from '../browser.js'
const themes = [
  {
    id:'green', name:'青芽绿', swatch:'#51ab76', deep:'#234d3f', mid:'#326746',
    day:{bg:'#f2f9ec',ink:'#203329',muted:'#526357',line:'#c6d9c7',tint:'#e1f4d4',accent:'#146d4c'},
    night:{bg:'#14221e',paper:'#20332c',ink:'#f2f8f1',muted:'#bfd0c5',line:'#496356',tint:'#30463d',accent:'#8de3a6'}
  },
  {
    id:'blue', name:'晴空蓝', swatch:'#55a6d9', deep:'#203e59', mid:'#265e83',
    day:{bg:'#eff8ff',ink:'#203544',muted:'#526676',line:'#c3d8e6',tint:'#dceefe',accent:'#15639c'},
    night:{bg:'#14202d',paper:'#1e3040',ink:'#edf6ff',muted:'#b5ccdc',line:'#425a6e',tint:'#283f52',accent:'#90d2ff'}
  },
  {
    id:'orange', name:'朝阳橙', swatch:'#e59a51', deep:'#59392a', mid:'#875031',
    day:{bg:'#fff6eb',ink:'#402f26',muted:'#6f5a4a',line:'#e6cfb9',tint:'#ffe8cc',accent:'#a44b13'},
    night:{bg:'#271e18',paper:'#352920',ink:'#fff3e7',muted:'#ddc7b5',line:'#614d3f',tint:'#493629',accent:'#ffc28a'}
  },
  {
    id:'pink', name:'樱花粉', swatch:'#e078a2', deep:'#58263f', mid:'#894662',
    day:{bg:'#fff4f7',ink:'#412c36',muted:'#765a67',line:'#e7cbd6',tint:'#fbe2eb',accent:'#a33362'},
    night:{bg:'#251a24',paper:'#352632',ink:'#fff2f7',muted:'#d9bdcb',line:'#654756',tint:'#493140',accent:'#ffaacb'}
  }
]
function paint(page,prefs={}) {
  const t=themes.find(x=>x.id===prefs.themeId)||themes[0]
  const night=prefs.light==='night'
  const palette=night?t.night:t.day
  const {bg,accent}=palette
  const paper=palette.paper||'#ffffff'
  const vars={...palette,paper,on:night?bg:'#ffffff',deep:t.deep,mid:t.mid,swatch:t.swatch}
  const colors=Object.keys(vars).map(k=>'--'+k+':'+vars[k]).join(';')
  page.setData({themeId:t.id,light:night?'night':'day',palette:colors,canvas:bg,accent,night,motion:prefs.motion||'full',themeName:t.name})
  if(web.setNavigationBarColor)web.setNavigationBarColor({frontColor:night?'#ffffff':'#000000',backgroundColor:bg})
  if(web.setBackgroundColor)web.setBackgroundColor({backgroundColor:bg})
  if(web.setTabBarStyle)web.setTabBarStyle({backgroundColor:paper,color:vars.muted,selectedColor:accent,borderStyle:night?'white':'black',fail(){}})
}
function setPreference(page,field,value){
  const prefs=Object.assign({},web.getStorageSync('quest.appearance')||{},{[field]:value})
  web.setStorageSync('quest.appearance',prefs)
  paint(page,prefs)
}
function register(config){
  const load=config.onLoad,show=config.onShow,ready=config.onReady,unload=config.onUnload
  config.data=Object.assign({booting:true},config.data)
  config.onLoad=function(q){paint(this,web.getStorageSync('quest.appearance')||{});if(load)load.call(this,q||{})}
  config.onShow=function(){paint(this,web.getStorageSync('quest.appearance')||{});if(show)show.call(this)}
  config.onReady=function(){this.bootTimer=setTimeout(()=>this.setData({booting:false}),160);if(ready)ready.call(this)}
  config.onUnload=function(){clearTimeout(this.bootTimer);if(unload)unload.call(this)}
  return config
}
export default {themes,paint,setPreference,register}
