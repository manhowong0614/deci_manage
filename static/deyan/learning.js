(() => {
'use strict';
const D=window.EC_DATA, $=(s,r=document)=>r.querySelector(s), $$=(s,r=document)=>[...r.querySelectorAll(s)];
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const icon=(n,cls='')=>`<svg class="icon ${cls}" viewBox="0 0 24 24" aria-hidden="true">${D.icons[n]||D.icons.book}</svg>`;
const btn=(label,action,attrs='',cls='')=>`<button type="button" class="btn ${cls}" data-action="${action}" ${attrs}>${label}</button>`;
const goLink=(label,path,cls='btn')=>`<a class="${cls}" href="${path==='login'?'/login':'#/'+path}">${label}</a>`;
const key='deyan-workspace-'+(window.DEYAN_BOOTSTRAP.user?.id||'guest'), now=()=>new Date().toISOString(), uid=()=>Date.now().toString(36)+Math.random().toString(36).slice(2,7);
const defaults=()=>({profile:{name:'学习者',emoji:'🤠'},theme:'light',drafts:{},history:[],collections:[{id:'review',name:'待复习',description:'需要复习的错题',type:'通用错题',items:[]},{id:'saved',name:'收藏错题',description:'我收藏的重要错题',type:'重要错题',items:[]}],books:[{id:'my',name:'我的生词本',description:'划词添加的生词会保存到这里',words:[]}],wordStatus:{},articles:[],notes:[],folders:[],messages:[],likes:{},comments:{},papers:{}});
let S=defaults(), storageOK=true;
S={...S,...window.DeyanStore.initialState()}; if(window.DEYAN_BOOTSTRAP.user && !S.profile.name) S.profile.name=window.DEYAN_BOOTSTRAP.user.name;
let ui={tab:'school',exam:'junior',year:2025,month:6,set:1,passage:0,fillActive:26,matchActive:36,resourceFilter:'全部类型',bookFilter:'全部',folder:'all',chart:'bar',studyIndex:0,studyReveal:false,studyQueue:null,wordSearch:'',mathType:'quadratic',a:1,b:0,c:0,ink:false,inkColor:'#b10058',resume:null};
let currentPaper=null,saveTimer,clockTimer,audioState=null,practiceAudio=null,inkCanvas=null,inkPaths=[],currentInk=null,route='home';
const persist=()=>{window.DeyanStore.save(S);return true;};
const scheduleSave=()=>{clearTimeout(saveTimer);persist();};
const wordCount=s=>(String(s||'').match(/[A-Za-z]+(?:['’-][A-Za-z]+)*/g)||[]).length;
const fmt=n=>Number(n||0).toFixed(1).replace(/\.0$/,'');
const date=v=>{const d=new Date(v);return Number.isNaN(d.getTime())?'暂无日期':new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'}).format(d);};
const examName=e=>({junior:'初中英语',gaokao:'高中英语',cet4:'英语四级',cet6:'英语六级',tem4:'英语专四',tem8:'英语专八',english1:'考研英语一',english2:'考研英语二'}[e]||'英语练习');
const CET6_BANK_ID = 'cet6-01';
const PG_BANK_ID = 'bank-01';
let courseBankData;
const courseBanks = () => courseBankData ||= JSON.parse($('#deyan-course-banks').textContent);
const isNewCet6 = paper => paper?.exam==='cet6' && paper.bank===CET6_BANK_ID;
const paperBank = (paper=currentPaper) => isNewCet6(paper) ? courseBanks().cet6 : D;

function currentSamplePaper(exam) {
  return {exam:exam==='cet6'?'cet6':'cet4',year:2025,month:6,set:1,
    ...(exam==='cet6'?{bank:CET6_BANK_ID}:{})};
}
function paperFromRoute(parts) {
  const exam = parts[1]==='cet6'?'cet6':'cet4';
  return {exam,year:Number(parts[2])||2025,month:Number(parts[3])||6,set:Number(parts[4])||1,
    ...(exam==='cet6' && parts[6]===CET6_BANK_ID ? {bank:CET6_BANK_ID} : {})};
}
function cetRunPath(paper,mode='training') {
  return ['exam',paper.exam,paper.year,paper.month,paper.set,mode,...(isNewCet6(paper)?[paper.bank]:[])].join('/');
}
const paperTitle = p => p.exam==='cet6'
  ? (isNewCet6(p)?'英语六级 · 原创示例卷':'英语六级 · 旧版示例卷')
  : '英语四级 · 示例卷';

function listeningRanges(paper=currentPaper) {
  if (isNewCet6(paper)) return [[0,8,'长对话'],[8,15,'听力篇章'],[15,25,'讲话、报道与讲座']];
  return [[0,7,paper?.exam==='cet6'?'长对话':'短新闻'],[7,15,'长对话'],[15,25,'听力篇章']];
}
function listeningClip(index,paper=currentPaper) {
  return isNewCet6(paper) ? D.listening.length+1+index : index;
}
const paperKey=p=>`${p.exam}-${p.year}-${p.month}-${p.set}${isNewCet6(p)?'~'+p.bank:''}`;
function toast(text){const node=document.createElement('div');node.className='toast';node.textContent=text;$('#toasts').append(node);setTimeout(()=>node.remove(),3400);}
function modal(title,body){const el=$('#dialog');if(el.open)el.close();el.innerHTML=`<div class="dialog-head"><h2 id="dialog-title">${title}</h2><button class="icon-btn" data-action="close-dialog" aria-label="关闭">${icon('close')}</button></div><div class="dialog-body">${body}</div>`;el.showModal();}
function confirmBox(title,text,callback,label='确定'){modal(title,`<p>${text}</p><div class="dialog-actions">${btn('取消','close-dialog','','soft')}${btn(label,'confirm-dialog','','primary')}</div>`);ui.confirm=callback;}
function download(name,content,type='application/json'){const url=URL.createObjectURL(new Blob([content],{type}));const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
function navigate(path){if(location.hash===`#/${path}`)render();else location.hash='/'+path;}
function stopPracticeAudio() {
  const audio = practiceAudio;
  practiceAudio = null;
  if (!audio) return;
  audio.onended = null;
  audio.onerror = null;
  audio.ontimeupdate = null;
  audio.pause();
  audio.removeAttribute('src');
  audio.load();
}

function audioButton(button, playing=false, locked=false) {
  button.innerHTML = icon(playing?'pause':'play');
  button.disabled = locked;
  button.setAttribute('aria-label',locked?'本段正在播放':playing?'暂停示例听力':'播放示例听力');
}

function stopAudio() {
  audioState = null;
  stopPracticeAudio();
  if ('speechSynthesis' in window) speechSynthesis.cancel();
  $$('.play-audio').forEach(button=>audioButton(button));
  $$('.transcript .speaking').forEach(line=>line.classList.remove('speaking'));
}

function playPracticeClip(audio, index, rate=1) {
  audio.src = '/learn/audio/'+index+'.mp3';
  audio.playbackRate = rate;
  audio.muted = Boolean(ui.muted);
  return audio.play();
}
function header(){const part=route.split('/')[0];$('#navigation').innerHTML=`<nav class="nav" aria-label="主要导航"><button class="nav-back" data-action="back" aria-label="返回">${icon('back')}</button>${[['首页','home'],['科目','subjects'],['错题本','mistakes'],['生词本','vocabulary'],['笔记本','notes'],['留言墙','wall'],['知识沙盒','sandbox']].map(([label,path],i)=>`<a href="#/${path}" class="${part===path?'active':''} ${i>=5?'nav-secondary':''}">${label}</a>`).join('')}<span class="divider"></span><button class="icon-button nav-hide-mobile" data-action="fullscreen" aria-label="切换全屏">${icon('fullscreen')}</button><button class="icon-button" data-action="theme" aria-label="切换明暗主题">${icon(S.theme==='dark'?'sun':'moon')}</button><button class="avatar" data-action="profile" aria-label="个人学习空间">${esc(S.profile.emoji)}</button></nav>`;}
function pageTop(title,subtitle='',actions=''){return `<div class="section-top"><div class="row between wrap"><div><h1 class="page-title">${title}</h1>${subtitle?`<p class="page-subtitle">${subtitle}</p>`:''}</div>${actions}</div></div>`;}
function empty(title,text,action=''){return `<div class="card empty"><div class="empty-emoji">${icon('notebook')}</div><h2>${title}</h2><p>${text}</p>${action}</div>`;}
function home(){return `<section class="hero"><h1>得言<span>❤️‍🔥</span></h1><p class="tagline">智能考试学习平台 <span class="muted">｜</span> 极简 · 高效 · 开放</p><div class="hero-actions">${goLink('🎯　立即体验','subjects','btn primary')}${btn('⚡　充个电继续肝','support')}</div><div class="hero-features">${[['headphones','字幕同步','audio-intro'],['bot','AI 批改','ai-intro'],['network','知识图谱','knowledge-intro'],['mistake','错题归档','mistakes'],['translate','划词翻译','dictionary-intro'],['pen','手写标注','ink-intro']].map(([i,t,a])=>`<button class="feature" data-action="feature" data-feature="${a}">${icon(i,'large')}<span>${t}</span></button>`).join('')}</div><div class="live-pill"><span class="live-dot"></span>${icon('network')} 一起，保持学习</div><div class="hero-footnote">根据操作录屏复刻的我的学习空间</div></section>`;}
const collegeCards=[['英语四级','大学英语四级考试','cet4','CET4 Dec 12'],['英语六级','大学英语六级考试','cet6','CET6 Dec 12'],['四六级专题训练','按题型专项练习：听力、阅读、翻译、写作','training','专题训练'],['英语专四专八','大学英语专业四级 / 八级考试','tem4',''],['专四专八专题训练','按题型专项练习：听力、阅读、翻译、写作','tem-training','专题训练'],['计算机二级','全国计算机等级考试二级','dev','开发中']];
function subjects(){const tabs=[['高考','high'],['大学考试','college'],['考研','graduate'],['公务员','civil'],['学科竞赛','competition']];let cards=collegeCards;
if(ui.tab==='high')cards=['数学','英语','物理','化学','生物','语文'].map(t=>[t,'高中学科训练','dev','开发中']);
if(ui.tab==='graduate')cards=[['考研英语一','阅读、英译汉与写作专项','english1','结构演示'],['考研英语二','阅读、英译汉与写作专项','english2','结构演示'],['考研数学','全国硕士研究生招生考试','dev','开发中'],['思想政治理论','全国硕士研究生招生考试','dev','开发中']];
if(ui.tab==='civil')cards=['行政职业能力测验','申论','公共基础知识'].map(t=>[t,'公务员考试专项练习','dev','开发中']);
if(ui.tab==='competition')cards=['数学竞赛','物理竞赛','英语竞赛'].map(t=>[t,'竞赛题目训练','dev','开发中']);
return `<section class="page"><div class="subjects-heading"><h1>选择练习科目</h1><p>根据你的需求选择合适的科目开始练习</p></div><div class="subject-tabs" role="tablist">${tabs.map(([t,id])=>`<button class="subject-tab ${ui.tab===id?'active':''}" data-action="subject-tab" data-tab="${id}" role="tab" aria-selected="${ui.tab===id}">${t}${['college','graduate'].includes(id)?'<span class="badge green">体验</span>':''}</button>`).join('')}</div><div class="subjects-grid">${cards.map(([title,desc,id,badge])=>`<article class="card subject-card ${id==='dev'?'development':''}">${badge?`<span class="corner badge ${id==='dev'?'yellow':'dark'}">${badge}${id.startsWith('cet')?' · 备考中':''}</span>`:''}<h2>${title}</h2><p>${desc}</p><div class="row between">${id==='dev'?btn(icon('light')+' 提议','suggest','','tiny warning'):btn(icon('chart')+' 历史'+(id.includes('training')?'记录':'成绩'),'subject-history',`data-exam="${id}"`,'tiny')}${id==='dev'?'<button class="btn tiny soft" disabled>＋ 敬请期待</button>':btn(icon('zap')+' 进入','subject-enter',`data-exam="${id}"`,'primary tiny')}</div></article>`).join('')}</div></section>`;}
function papers(){const p={exam:ui.exam,year:ui.year,month:ui.month,set:ui.set},count=S.history.filter(h=>h.paperKey===paperKey(p)).length;
return `<section class="page compact"><div class="papers-layout"><aside class="card filters"><h2>${icon('search')} 筛选条件</h2>${[['试卷套数','file',[1,2,3],'set'],['月份选择','calendar',[6,12],'month'],['年份选择','calendar',[2026,2025,2024,2023,2022,2021,2020],'year']].map(([title,ic,values,prop])=>`<div class="filter-block"><div class="filter-label">${icon(ic)}　${title}</div><div class="filter-options">${values.map(v=>`<button class="segment ${ui[prop]===v?'active':''}" data-action="paper-filter" data-prop="${prop}" data-value="${v}">${prop==='set'?['第一套','第二套','第三套'][v-1]:prop==='month'?v+'月':v}</button>`).join('')}</div></div>`).join('')}</aside><div class="paper-grid"><article class="card paper-card"><div class="row between"><h2>${paperTitle(p)}</h2><span class="badge dark">${ui.year}年</span></div><div class="paper-meta"><span class="pill">${icon('file')}第${['一','二','三'][ui.set-1]}套</span><span class="pill">${icon('calendar')}${ui.month}月</span><span class="pill">${icon('clock')}${ui.exam==='cet6'?130:125}分钟</span></div><div class="row between small muted"><span>已提交次数</span><span>${count}次</span></div><div class="progress" style="margin-top:10px"><span style="width:${Math.min(count*20,100)}%"></span></div><div class="paper-actions">${btn(S.drafts[paperKey(p)]?'继续作答':'开始考试','start-exam','','primary')}${btn(icon('info')+' 答案解析','open-sample-analysis')}</div><p class="subtle-note">界面按录屏还原 · 本地示例题库，非完整官方真题库</p></article></div></div></section>`;}
function training() {
  if (ui.exam.startsWith('english')) return pgBankCatalog(ui.exam);
  const kinds = [
    ['headphones','听力理解','先听后写，或直接进入听力答题。','listening'],
    ['openbook','阅读理解','仔细阅读、选词填空与段落匹配。','reading'],
    ['translate','翻译','完成译文，对照参考表达。','translation'],
    ['pen','写作','输入作文或保存手写稿。','writing']
  ];
  return `<section class="page compact">
    ${pageTop(examName(ui.exam)+' · 专项练习','从本考试的示例卷中选一种题型练习。',
      goLink(icon('back')+' 返回分学段练习','subjects/cet','btn tiny'))}
    <div class="training-grid">${kinds.map(([glyph,title,desc,part])=>`<article class="card training-card">
      ${icon(glyph,'large')}<h2>${title}</h2><p class="muted">${desc}</p>
      ${btn('开始练习 '+icon('arrow'),'start-special',`data-part="${part}" aria-label="开始${title}练习"`,'primary tiny')}
    </article>`).join('')}</div>
  </section>`;
}
function ensureDraft(p){const k=paperKey(p);if(!S.drafts[k])S.drafts[k]={paper:{...p},answers:{},writing:'',translation:'',modes:{writing:'text',translation:'text'},images:{},started:Date.now(),ink:[]};return S.drafts[k];}
function getDraft(){return currentPaper&&route.startsWith('exam/')?ensureDraft(currentPaper):null;}
function qInfo(id,paper=currentPaper) {
  const bank = paperBank(paper);
  id = Number(id);
  if (id<=25) return {...bank.listening[id-1],type:'listening'};
  if (id<=35) return {stem:`选词填空 · 第${id}题`,answer:bank.fillAnswers[id],explanation:bank.fillExplanations[id],type:'fill'};
  if (id<=45) return {stem:bank.matchStatements[id-36],answer:bank.matchAnswers[id],explanation:bank.matchExplanations?.[id],type:'matching'};
  return {...bank.readingQuestions[id-46],type:'reading'};
}
function isCorrect(id,answers,paper=currentPaper){const a=answers[id];return a!==undefined&&a!==''&&String(a)===String(qInfo(id,paper).answer);}
function answerButtons(id,record){return `<div class="answer-actions"><span class="answer-status ${isCorrect(id,record.answers,record.paper)?'good':''}">${isCorrect(id,record.answers,record.paper)?'✓ 回答正确':record.answers[id]===undefined?'未作答':`回答错误：你的答案 ${esc(typeof record.answers[id]==='number'?'ABCD'[record.answers[id]]:record.answers[id])}`}</span>${btn(icon('pen')+' 小纸条','small-paper',`data-qid="${id}" data-record="${record.id}"`,'blue tiny')}${btn(icon('plus')+' 添加到错题本','add-mistake',`data-qid="${id}" data-record="${record.id}"`,'tiny')}</div>`;}
function choiceQuestion(id,review,record){const q=qInfo(id,record?.paper),answers=review?record.answers:getDraft().answers;return `<article class="question" id="q-${id}"><h3>${id}. ${esc(q.stem)}</h3><div class="question-options">${q.options.map((opt,i)=>`<label class="option ${review?(i===q.answer?'correct':answers[id]===i?'wrong':''):''}"><input type="radio" name="q-${id}" value="${i}" data-question="${id}" ${answers[id]===i?'checked':''} ${review?'disabled':''}><span>${'ABCD'[i]}. ${esc(opt)}${review&&i===q.answer?'<span class="answer-label">（正确答案）</span>':review&&answers[id]===i?'<span class="answer-label">（错误选择）</span>':''}</span></label>`).join('')}</div>${review?`<div class="explanation"><h4>✓ 答案解析</h4>${q.evidence?`<p>原文：<span class="english" style="font-size:16px">${esc(q.evidence)}</span></p>`:''}${q.translation?`<p>翻译：${esc(q.translation)}</p>`:''}<p>${esc(q.explanation)}</p>${answerButtons(id,record)}</div>`:''}</article>`;}
function audioPlayer(group){const [from,to]=listeningRanges()[group];return `<div class="audio-player" data-audio-player="${group}"><button class="icon-btn play-audio" data-action="play-audio" data-group="${group}" aria-label="播放示例听力">${icon('play')}</button><span class="audio-time">0:00</span><span class="audio-duration">/ 示例朗读</span><input type="range" min="0" max="100" value="0" class="audio-progress" aria-label="朗读进度（句子定位）" data-group="${group}"><button class="icon-btn" data-action="audio-volume" aria-label="静音或恢复声音" aria-pressed="${Boolean(ui.muted)}">${icon('volume')}</button><select class="audio-speed" data-group="${group}" aria-label="播放速度"><option value="0.75">0.75×</option><option value="1" selected>1×</option><option value="1.25">1.25×</option><option value="1.5">1.5×</option></select></div><div class="audio-caption">内置合成朗读 · 示例材料，非真题录音</div><div class="transcript english" id="transcript-${group}" hidden>${paperBank().listening.slice(from,to).map((q,j)=>`<p data-action="read-sentence" data-text="${esc(q.evidence)}" data-idx="${listeningClip(from+j)}">${q.turns?q.turns.map((turn,i)=>`<span><b>${i===0?'A':'B'}</b> ${esc(turn)}</span>`).join('<br>'):esc(q.evidence)}</p>`).join('')}</div>`;}
function listeningSection(review,record){const ranges=listeningRanges().map(([start,end,type],i)=>[start+1,end,'Section '+'ABC'[i],type]);return `<section class="exam-section" id="listening"><div class="section-bar"><span><span class="section-index">Ⅰ</span>听力理解</span>${review?`<span class="small">答对 ${Array.from({length:25},(_,i)=>i+1).filter(id=>isCorrect(id,record.answers,record.paper)).length} / 25</span>`:''}</div><div class="exam-section-body"><h2 class="exam-part-title">Part I Listening Comprehension <span class="score-chip">248.5 分</span><span class="section-minutes">${ui.exam==='cet6'?30:25} minutes</span></h2>${ranges.map(([from,to,name,type],group)=>`<div class="listen-block"><div class="listen-title">${name}<span class="muted">${type}</span><button class="btn tiny" style="margin-left:auto" data-action="toggle-transcript" data-group="${group}">${icon('file')} 显示原文</button></div>${audioPlayer(group)}<p class="english" style="font-size:15px">Questions ${from} to ${to} are based on the recording in this section.</p>${Array.from({length:to-from+1},(_,i)=>choiceQuestion(from+i,review,record)).join('')}</div>`).join('')}</div></section>`;}
function fillSection(review,record){const answers=review?record.answers:getDraft().answers;const passage=esc(paperBank().fillText).replace(/\{\{(\d+)\}\}/g,(_,id)=>`<button class="fill-slot ${!review&&ui.fillActive===Number(id)?'active':''} ${review?(isCorrect(id,answers)?'correct':'wrong'):''}" data-action="fill-slot" data-qid="${id}" ${review?'disabled':''}>${esc(answers[id]||id)}</button>`);return `<div id="fill-section"><h2 class="exam-part-title">Section A <span class="muted small">选词填空</span><span class="score-chip">35.5 分</span></h2><div class="fill-passage">${passage}</div><div class="word-bank"><h3>Word Bank ${!review?`<span class="small muted">· 点击空位，再选单词（当前 ${ui.fillActive}）</span>`:''}</h3><div class="bank-buttons">${paperBank().wordBank.map(w=>`<button class="word-chip ${Object.values(answers).includes(w)?'used':''}" draggable="${!review}" data-action="fill-word" data-word="${w}" ${review?'disabled':''}>${w}</button>`).join('')}</div></div>${review?Array.from({length:10},(_,i)=>{const id=26+i;return `<div class="explanation" id="q-${id}"><h4>${isCorrect(id,answers)?'✓':'✕'} 第 ${id} 题 · ${paperBank().fillAnswers[id]}</h4><p>${paperBank().fillExplanations[id]}</p>${answerButtons(id,record)}</div>`;}).join(''):''}</div>`;}
function matchingSection(review,record){const answers=review?record.answers:getDraft().answers;return `<div id="matching-section" style="margin-top:36px"><h2 class="exam-part-title">Section B <span class="muted small">段落匹配</span><span class="score-chip">71 分</span></h2>${!review?`<p class="small muted">先选择一项题目，再点击对应段落；可以修改或取消匹配。</p><div class="matching-choices">${paperBank().matchStatements.map((s,i)=>`<button class="match-choice ${ui.matchActive===36+i?'active':''} ${answers[36+i]?'assigned':''}" data-action="match-select" data-qid="${36+i}"><span class="small">选项 ${36+i}${answers[36+i]?' → '+answers[36+i]:''}</span><br>${esc(s)}</button>`).join('')}</div>`:''}${paperBank().matchParagraphs.map(([letter,text])=>{const assigned=Object.entries(answers).filter(([id,a])=>Number(id)>=36&&Number(id)<=45&&a===letter).map(([id])=>Number(id));const correct=Object.entries(paperBank().matchAnswers).filter(([,a])=>a===letter).map(([id])=>Number(id));return `<article class="match-paragraph ${review&&assigned.some(id=>!isCorrect(id,answers))?'wrong':''}" data-action="${review?'noop':'match-assign'}" data-letter="${letter}" id="paragraph-${letter}" ${!review?'tabindex="0" role="button"':''}><strong>${letter}</strong>${esc(text)}${!review?`<div class="match-assignment">${assigned.map(id=>`<span>已选 ${id} ${esc(paperBank().matchStatements[id-36].slice(0,58))}… <button class="plain-btn" data-action="match-remove" data-qid="${id}">取消</button></span>`).join('')}</div>`:`${assigned.map(id=>`<div class="explanation ${isCorrect(id,answers)?'':'wrong'}">你的选择 ${id}. ${esc(paperBank().matchStatements[id-36])}</div>`).join('')}${correct.map(id=>`<div class="explanation" id="q-${id}"><h4>正确匹配：${id}. ${esc(paperBank().matchStatements[id-36])}</h4><p>${esc(paperBank().matchExplanations?.[id]||'将题目信息与原文段落对应，正确段落为 '+letter+'。')}</p>${answerButtons(id,record)}</div>`).join('')}`}</article>`;}).join('')}</div>`;}
function readingSection(review,record){const p=paperBank().passages[ui.passage];return `<section class="exam-section" id="reading"><div class="section-bar"><span><span class="section-index">Ⅱ</span>阅读理解</span></div><div class="exam-section-body">${fillSection(review,record)}${matchingSection(review,record)}<div id="careful-section" style="margin-top:36px"><h2 class="exam-part-title">Section C <span class="muted small">仔细阅读</span><span class="score-chip">142 分</span><span class="passage-tabs">${[0,1].map(i=>`<button class="${ui.passage===i?'active':''}" data-action="passage" data-passage="${i}">Passage ${i?'Two':'One'}</button>`).join('')}</span></h2><div class="row between" style="margin-bottom:20px"><span class="small muted">${isNewCet6(currentPaper)||ui.passage?'原创演示材料':'录屏材料节选'}</span>${btn(icon('translate')+' 显示中文翻译','toggle-reading-translation','','tiny')}</div><div class="reading-passage">${p.paragraphs.map(t=>`<p>${esc(t)}</p>`).join('')}</div><div class="reading-translation" hidden>${p.translation}</div>${Array.from({length:5},(_,i)=>choiceQuestion(46+ui.passage*5+i,review,record)).join('')}</div></div></section>`;}
function writingSection(kind,review,record){const writing=kind==='writing',draft=getDraft(),mode=draft?.modes[kind]||'text',text=review?record[kind]:draft[kind],photo=review?record.images?.[kind]:draft.images[kind];return `<section class="exam-section" id="${kind}"><div class="section-bar ${writing?'pink':'orange'}"><span><span class="section-index">${writing?'Ⅲ':'Ⅳ'}</span>${writing?'写作':'翻译'}</span><span class="assistant-label">${review?'本地参考反馈':'AI 助手：评分 + 分析 + 建议'}</span></div><div class="exam-section-body"><h2 class="exam-part-title">${writing?'Writing':'Translation'} <span class="score-chip">106.5 分</span>${!review?`<span class="mode-tabs"><button data-action="input-mode" data-kind="${kind}" data-mode="text" class="${mode==='text'?'active':''}">${icon('keyboard')} 文本</button><button data-action="input-mode" data-kind="${kind}" data-mode="photo" class="${mode==='photo'?'active':''}">${icon('camera')} 拍照</button></span>`:''}<span class="section-minutes">30 minutes</span></h2><div class="directions">Directions: ${writing?paperBank().writingPrompt:'For this part, you are allowed 30 minutes to translate a passage from Chinese into English. You should write your answer on Answer Sheet 2.'}${!writing?`<div class="translation-original">${paperBank().translationPrompt}</div>`:''}</div>${review?`<div class="submission-text"><strong class="small">${writing?'你的作文':'你的翻译'}（${wordCount(text)} words）</strong><div>${photo?`<img src="${esc(photo)}" alt="已提交的手写图片" style="max-width:100%;max-height:350px">`:esc(text)||'<span class="muted">未作答</span>'}</div></div><h3 style="font-size:15px;margin-top:23px;color:#2298be">${icon('bot')} 本地参考反馈</h3><div class="feedback">${esc(record.feedback?.[kind]||'没有足够内容用于反馈。')}<div class="model-tag">HTML 演示根据长度与表面结构提供提示，未连接真实 AI 语义批改服务。</div></div><div class="reference"><h3>✓ ${writing?'参考范文':'参考译文'}</h3><div class="english">${esc(writing?paperBank().writingReference:paperBank().translationReference).replace(/\n/g,'<br>')}</div></div><details class="rubric"><summary>评分标准与反馈说明</summary><p>正式批改需结合内容完成度、语言准确性、篇章组织及具体考试评分标准。本演示的分数用于验证界面流程，不能代替正式考试评分。</p></details><div class="answer-actions">${btn(icon('pen')+' 小纸条','small-paper',`data-qid="${kind}" data-record="${record.id}"`,'blue tiny')}${btn(icon('note')+' 记笔记','note-from-question',`data-qid="${kind}" data-record="${record.id}"`,'tiny')}</div>`:mode==='text'?`<textarea class="writing-area" aria-label="${writing?'作文':'翻译'}输入" data-writing="${kind}" placeholder="请在此处输入${writing?'作文':'译文'}…">${esc(text)}</textarea><div class="word-count" data-count="${kind}">当前字数：${wordCount(text)} words</div>`:`<div class="upload-area" data-drop-kind="${kind}">${photo?`<img src="${esc(photo)}" alt="已选择的手写图片"><div class="spacer"></div>`:`${icon('image')}<div>点击上传或拖拽图片到此处</div><p class="small">支持 JPG、PNG、WebP；手写图片保留在本地</p>`}<div class="row">${btn(icon('camera')+' 拍照','upload-image',`data-kind="${kind}" data-camera="true"`,'tiny')}${btn(icon('upload')+' 选择图片','upload-image',`data-kind="${kind}"`,'tiny soft')}${photo?btn('移除','remove-image',`data-kind="${kind}"`,'tiny danger'):''}</div><input hidden type="file" accept="image/*" data-image-input="${kind}"><p class="small">图片识别与批改需接入服务；本地版可上传、预览与保存图片。</p></div>`}</div></section>`;}
function answerSheet(review,record){const answers=review?record.answers:getDraft().answers,count=Object.keys(answers).filter(k=>answers[k]!==undefined&&answers[k]!=='').length;return `<aside class="card answer-sheet"><h2>${paperTitle(currentPaper)}</h2><div class="small muted">${review?'本次练习参考分：'+fmt(record.total):'已作答 '+count+' / 55'}</div><div class="progress"><span style="width:${count/55*100}%"></span></div>${[[1,25,'Ⅰ 听力部分',''],[26,55,'Ⅱ 阅读部分','']].map(([from,to,title])=>`<div class="sheet-group"><div class="sheet-title">${title}</div><div class="numbers">${Array.from({length:to-from+1},(_,i)=>{const n=from+i,a=answers[n]!==undefined&&answers[n]!=='';return `<button class="q-number ${review?(a?(isCorrect(n,answers)?'correct':'wrong'):''):a?'answered':''}" data-action="jump-question" data-qid="${n}" aria-label="第${n}题${a?'，已作答':''}">${n}</button>`;}).join('')}</div></div>`).join('')}<div class="sheet-group"><div class="sheet-title pink">Ⅲ 写作部分</div>${btn('短文写作','jump-section','data-section="writing"','tiny')}</div><div class="sheet-group"><div class="sheet-title orange">Ⅳ 翻译部分</div>${btn('短文翻译','jump-section','data-section="translation"','tiny')}</div><div class="sheet-footer">${review?`${record.sample?goLink('返回试卷列表','papers/'+record.paper.exam,'btn primary tiny'):goLink('返回练习记录','result/'+record.id,'btn primary tiny')}${goLink(icon('clock')+' 历史成绩','history/'+currentPaper.exam,'btn tiny')}`:`<span class="exam-clock" id="exam-clock"></span>${btn('保存草稿','save-draft','','pink')}${btn('提交答卷','submit-exam','','primary')}`}</div></aside>`;}
function exam(review=false,record=null){let parts=ui.special?[ui.special]:['listening','reading','writing','translation'];return `<section class="page exam-layout"><div class="exam-content"><div class="practice-hint">${review?'答卷解析':'整卷自由练习'} · 界面与流程复刻，题库含录屏节选及原创演示内容。${review?' 点击题目下方按钮，可加入错题本。':'在文章中选中单词可查词；文本和图片草稿分别保留。'}</div>${parts.map(part=>part==='listening'?listeningSection(review,record):part==='reading'?readingSection(review,record):writingSection(part,review,record)).join('')}</div>${answerSheet(review,record)}</section><div class="ink-toolbar">${btn(icon('pen'),'toggle-ink','','tiny')}${btn(icon('undo'),'undo-ink','','tiny')}${btn('保存笔迹','save-ink','','tiny')}</div>`;}
function localFeedback(text,kind,image){if(image)return{score:null,text:'已保留手写图片。本地 HTML 未接入文字识别与批改服务，图片需要识别后再进行正式评价。'};const wc=wordCount(text);if(!wc)return{score:0,text:'未作答。先尝试写出自己的表达，再查看参考答案。'};if(wc<15)return{score:0,text:'提交内容过短，无法形成有效反馈。请认真完成任务后重新练习。'};const paragraphs=text.trim().split(/\n\s*\n/).filter(Boolean).length, sentences=(text.match(/[.!?。！？]/g)||[]).length;const min=kind==='writing'?120:90;const lengthRatio=Math.min(wc/min,1);const connective=/however|therefore|moreover|for example|in addition|first|finally|meanwhile|because/i.test(text);const score=Math.min(wc<min?79.9:106.5,106.5*(.25+.35*lengthRatio+.12*Math.min(sentences/6,1)+.1*Math.min(paragraphs/3,1)+(connective?.08:0)));return{score:Math.round(score*10)/10,text:`共 ${wc} 个英文词、约 ${sentences} 个句子、${paragraphs} 个段落。${wc<min?'建议补足内容，并围绕题目展开。':'篇幅已达到本地示例的长度检查要求。'}${connective?'已检测到连接表达，请检查逻辑关系是否恰当。':'可以检查句子之间是否需要明确的逻辑衔接。'}仍需进一步检查信息准确性、语法与任务回应；本地规则不能判断这些内容。`};}
function createRecord(p,draft,sample=false){let listening=0,reading=0;for(let id=1;id<=55;id++){if(isCorrect(id,draft.answers,p)){const weight=id<=15?7.1:id<=25?14.2:id<=35?3.55:id<=45?7.1:14.2;if(id<=25)listening+=weight;else reading+=weight;}}const wf=localFeedback(draft.writing,'writing',draft.images?.writing),tf=localFeedback(draft.translation,'translation',draft.images?.translation);const ls=Math.round((listening+1e-8)*10)/10,rs=Math.round((reading+1e-8)*10)/10;return{id:sample?'sample-'+paperKey(p):uid(),paper:{...p},paperKey:paperKey(p),at:now(),answers:{...draft.answers},writing:draft.writing,translation:draft.translation,images:{...draft.images},listening:ls,reading:rs,writingScore:wf.score,translationScore:tf.score,feedback:{writing:wf.text,translation:tf.text},total:Math.round((ls+rs+(wf.score||0)+(tf.score||0)+1e-8)*10)/10,pending:wf.score===null||tf.score===null,sample,ink:draft.ink||[]};}
function getRecord(id) {
  const match = id?.match(/^sample-(cet[46])-(\d+)-(\d+)-(\d+)(?:~(cet6-01))?$/);
  if (!match) return S.history.find(record=>record.id===id);
  const [,exam,year,month,set,bank] = match;
  const paper = {exam,year:Number(year),month:Number(month),set:Number(set),...(bank&&exam==='cet6'?{bank}:{})};
  return createRecord(paper,{answers:{},writing:'',translation:'',images:{},ink:[]},true);
}
function result(record){if(!record)return missing();return `<section class="page compact"><div class="result-wrap"><div class="card score-summary"><div class="score">${fmt(record.total)}<span class="emoji">🤯</span></div><div class="score-subtitle">练习参考分 / 710${record.pending?' · 手写主观题待评':''}</div></div><div class="score-grid">${[['Ⅰ','听力部分',record.listening,248.5,'listening',''],['Ⅱ','阅读部分',record.reading,248.5,'reading',''],['Ⅲ','写作部分',record.writingScore,106.5,'writing','pink'],['Ⅳ','翻译部分',record.translationScore,106.5,'translation','orange']].map(([index,title,score,max,kind,color])=>`<article class="card score-card"><div class="heading"><span class="square-index ${color}">${index}</span>${title}<span class="score-value" style="${color?'color:var(--'+color+')':''}">${score===null?'<span class="small">待识别</span>':fmt(score)} <small>/ ${max}</small></span></div><div class="detail">${kind==='listening'||kind==='reading'?`<span>正确率</span><span><b>${Math.round(Array.from({length:kind==='listening'?25:30},(_,i)=>i+(kind==='listening'?1:26)).filter(n=>isCorrect(n,record.answers)).length/(kind==='listening'?25:30)*1000)/10}%</b> <span class="badge dark">${score/max>.7?'继续保持':'需加强'}</span></span>`:`<span>词数</span><span>${wordCount(record[kind])} ${kind==='writing'?'（题目要求120—180词）':'（参考反馈）'}</span>`}</div></article>`).join('')}</div><div class="result-actions">${goLink(icon('file')+' 查看答卷分析','analysis/'+record.id,'btn primary')}${goLink(icon('clock')+' 历史成绩','history/'+record.paper.exam)}${goLink(icon('book')+' 返回考试列表','papers/'+record.paper.exam)}</div><p class="result-explain">客观题按本地示例答案计算；主观题使用规则演示，分数不代表官方考试成绩。</p></div></section>`;}
function historyPage(){const rows=S.history.filter(h=>h.paper.exam===ui.exam),values=rows.map(h=>h.total),last=rows[0],max=values.length?Math.max(...values):0,avg=values.length?values.reduce((a,b)=>a+b,0)/values.length:0;return `<section class="page">${pageTop(examName(ui.exam)+'历史成绩','查看你的考试记录和成绩趋势',goLink(icon('back')+' 返回科目','subjects'))}<div class="card history-card"><div class="row between"><h2 style="font-size:20px">历史成绩分析</h2><div class="segmented">${['bar','line'].map(t=>`<button class="segment ${ui.chart===t?'active':''}" data-action="chart-mode" data-mode="${t}">${t==='bar'?'柱状图':'折线图'}</button>`).join('')}</div></div><div class="chart-wrap"><div class="center small muted">考试成绩趋势</div><div class="chart-legend">${[['总分','#7561e9'],['听力','#1fc18b'],['阅读','#eaa314'],['写作','#cd3bdb'],['翻译','#20abd5']].map(([t,c])=>`<span><i class="legend-dot" style="background:${c}"></i>${t}</span>`).join('')}</div>${historyChart(rows)}</div><div class="stats-row">${[['最高成绩',max,last?date(last.at):'暂无记录'],['最新成绩',last?.total||0,last?date(last.at):'完成练习后显示'],['平均成绩',avg,rows.length+' 次练习']].map(([t,v,sub])=>`<div class="stat-box"><span class="small muted">${t}</span><div class="value">${fmt(v)}</div><small>${sub}</small></div>`).join('')}</div><h3 style="font-size:17px">历史成绩记录 <span class="small muted">（点击可查看详情）</span></h3>${rows.length?`<div class="table-scroll"><table><thead><tr><th>试卷</th><th>提交时间</th><th>听力</th><th>阅读</th><th>写作</th><th>翻译</th><th>总分</th><th>操作</th></tr></thead><tbody data-local-list>${rows.map(h=>`<tr><td>${paperTitle(h.paper)}</td><td>${date(h.at)}</td><td>${fmt(h.listening)}</td><td>${fmt(h.reading)}</td><td>${h.writingScore===null?'待评':fmt(h.writingScore)}</td><td>${h.translationScore===null?'待评':fmt(h.translationScore)}</td><td><b>${fmt(h.total)}</b></td><td>${goLink('详情','result/'+h.id,'btn tiny')} ${btn(icon('trash'),'delete-record',`data-id="${h.id}"`,'tiny danger')}</td></tr>`).join('')}</tbody></table></div>`:empty('还没有练习记录','完成一份答卷后，会在这里看到历史成绩与各项表现。',goLink('前往做题','papers/'+ui.exam,'btn primary'))}<p class="subtle-note">成绩反映本地演示答卷，不用于衡量真实考试能力。</p></div></section>`;}
function historyChart(rows){const data=rows.slice(0,8).reverse(),W=1000,H=280,L=50,R=20,T=15,B=45,iw=W-L-R,ih=H-T-B,props=['total','listening','reading','writingScore','translationScore'],colors=['#7561e9','#1fc18b','#eaa314','#cd3bdb','#20abd5'];let out=`<svg class="history-chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="历史成绩趋势">`;for(let i=0;i<=7;i++){const y=T+ih*(1-i/7);out+=`<line x1="${L}" x2="${W-R}" y1="${y}" y2="${y}" stroke="var(--line)" stroke-dasharray="3 4"/><text x="${L-10}" y="${y+4}" text-anchor="end" class="chart-tooltip">${i*100}</text>`;}if(!data.length)out+=`<text x="500" y="135" text-anchor="middle" class="chart-tooltip">完成练习后生成趋势</text>`;const dx=iw/Math.max(data.length,1);data.forEach((r,i)=>{const x=L+dx*(i+.5);out+=`<text x="${x}" y="${H-12}" text-anchor="middle" class="chart-tooltip">${date(r.at)}</text>`;});props.forEach((p,j)=>{if(ui.chart==='line'){const pts=data.map((r,i)=>`${L+dx*(i+.5)},${T+ih*(1-(r[p]||0)/710)}`).join(' ');out+=`<polyline points="${pts}" stroke="${colors[j]}" fill="none" stroke-width="2.5"/>`;}data.forEach((r,i)=>{const v=r[p]||0,x=L+dx*(i+.5),y=T+ih*(1-v/710);out+=ui.chart==='bar'?`<rect x="${x+(j-2.5)*Math.min(17,dx/6)}" y="${y}" width="${Math.min(15,dx/7)}" height="${T+ih-y}" fill="${colors[j]}" rx="2"><title>${date(r.at)} ${p}: ${fmt(v)}</title></rect>`:`<circle cx="${x}" cy="${y}" r="4" fill="${colors[j]}"><title>${fmt(v)}</title></circle>`;});});return out+'</svg>';}
function mistakes(){const filtered=S.collections.filter(c=>ui.resourceFilter==='全部类型'||c.type===ui.resourceFilter);return `<section class="page compact">${pageTop('错题本','',btn(icon('plus')+' 创建错题集合','new-collection','','primary'))}<div class="resource-toolbar"><div class="segmented">${['全部类型','通用错题','词汇本','听力错题','阅读错题','写作错题','重要错题'].map(t=>`<button class="segment round ${ui.resourceFilter===t?'active':''}" data-action="collection-filter" data-filter="${t}">${t}</button>`).join('')}</div><span class="small muted">按最近更新排序</span></div>${filtered.length?`<div class="resource-grid" data-local-list>${filtered.map(c=>`<article class="card resource-card" data-action="open-collection" data-id="${c.id}" role="button" tabindex="0"><button class="card-menu icon-btn" data-action="collection-menu" data-id="${c.id}" aria-label="管理集合">${icon('more')}</button><h2><span class="resource-emoji">${icon('book')}</span>${esc(c.name)} <span class="badge yellow">${c.items.length?'复习':'新'}</span></h2><p>${esc(c.description)}</p><div class="card-stats"><span>题目数<strong>${c.items.length}</strong></span><span class="known">已掌握<strong>${c.items.length?Math.round(c.items.filter(i=>i.mastered).length/c.items.length*100):0}%</strong></span><time>${c.updated?date(c.updated):'今天'}</time></div></article>`).join('')}</div>`:empty('这个分类还没有集合','创建一个集合，或从答卷解析中收藏题目。',btn('创建错题集合','new-collection','','primary'))}</section>`;}
function collectionPage(id){const c=S.collections.find(c=>c.id===id);if(!c)return missing();return `<section class="page compact">${pageTop(esc(c.name),`${c.items.length} 道题 · ${esc(c.description)}`,goLink(icon('back')+' 返回错题本','mistakes'))}${c.items.length?c.items.map(item=>{const q=qInfo(item.qid,item.paper),r={id:item.recordId,answers:{[item.qid]:item.answer}};return `<div class="card history-card collection-question"><div class="row between"><span class="small muted">${paperTitle(item.paper)} · 第${item.qid}题</span><div class="row">${btn(item.mastered?'✓ 已掌握':'标记掌握','master-mistake',`data-collection="${c.id}" data-item="${item.id}"`,'tiny '+(item.mastered?'green':''))}${btn('重做','retry-mistake',`data-collection="${c.id}" data-item="${item.id}"`,'tiny primary')}${btn(icon('trash'),'remove-mistake',`data-collection="${c.id}" data-item="${item.id}"`,'tiny danger')}</div></div><h3 class="english" style="font-size:19px">${item.qid}. ${esc(q.stem)}</h3>${q.options?`<div class="english" style="font-size:16px">${q.options.map((o,i)=>`<p style="margin:5px 0;color:${i===q.answer?'#20ad7d':'inherit'}">${'ABCD'[i]}. ${esc(o)} ${i===q.answer?'✓':''}</p>`).join('')}</div>`:`<p>正确答案：<strong>${esc(q.answer)}</strong></p>`}<p class="small muted">${esc(q.explanation||'对照原文，检查关键信息与段落的对应关系。')}</p>${S.history.some(h=>h.id===item.recordId)?goLink('查看原答卷','analysis/'+item.recordId,'btn tiny'):''}</div>`;}).join(''):empty('这个合集里还没有错题','您可以在查看试卷解析时，点击题目下方的“加入错题本”按钮，将错题添加到此合集。',goLink('前往做题','subjects','btn primary'))}</section>`;}
const schoolBooks = {'system-junior':'junior','system-gaokao':'gaokao'};
function systemBook(id) {
  const bank = schoolBooks[id];
  return {id, name:WL_BANKS[bank].name+'语境词汇', system:true,
    words:WL_WORDS.filter(word=>word.bank===bank).map(word=>({
      id:id+'-'+word.id,term:word.term,meaning:word.meaning,example:word.warm
    }))};
}
function getBook(id) {
  return Object.hasOwn(schoolBooks,id) ? systemBook(id) : S.books.find(book=>book.id===id);
}
function vocabulary(){const books=[...Object.keys(schoolBooks).map(systemBook),...S.books].filter(b=>ui.bookFilter==='全部'||ui.bookFilter==='系统词库'&&b.system||ui.bookFilter==='我的生词本'&&!b.system);return `<section class="page compact">${pageTop('生词本','',btn(icon('plus')+' 创建生词本','new-book','','primary'))}<div class="resource-tabs segmented">${['全部','我的生词本','系统词库'].map(t=>`<button class="segment round ${ui.bookFilter===t?'active':''}" data-action="book-filter" data-filter="${t}">${t}</button>`).join('')}</div><div class="resource-grid">${ui.bookFilter!=='系统词库'?`<article class="card resource-card" data-action="open-articles" tabindex="0" role="button"><h2><span class="resource-emoji">${icon('notebook')}</span>我的语境短文</h2><p>在生词复习中使用语境巩固，将词汇放回句子与短文。</p><div class="card-stats"><span>短文数<strong>${S.articles.length}</strong></span></div></article>`:''}${books.map(b=>`<article class="card resource-card" data-action="open-book" data-id="${b.id}" tabindex="0" role="button">${!b.system?`<button class="card-menu icon-btn" data-action="book-menu" data-id="${b.id}" aria-label="管理生词本">${icon('more')}</button>`:''}<h2><span class="resource-emoji">${icon(b.system?'openbook':'notebook')}</span>${esc(b.name)} ${b.system?'<span class="badge pink">系统示例</span>':b.id==='my'?'<span class="badge dark">默认</span>':''}</h2><p>${b.system?'本地精选词汇示例，包含释义与例句，可练习、标记掌握并保存到个人词本。':esc(b.description)}</p><div class="card-stats"><span>单词数<strong>${b.words.length}</strong></span><span class="known">已掌握<strong>${b.words.length?Math.round(b.words.filter(w=>S.wordStatus[w.term]?.known).length/b.words.length*100):0}%</strong></span>${b.system?'<time>本地示例</time>':'<time>今天</time>'}</div></article>`).join('')}</div></section>`;}
function bookPage(id){const b=getBook(id);if(!b)return missing();const words=b.words.filter(w=>`${w.term} ${w.meaning}`.toLowerCase().includes(ui.wordSearch.toLowerCase()));return `<section class="page compact">${pageTop(esc(b.name),`${b.words.length} 个单词 · 记住词义，也理解语境`,goLink(icon('back')+' 返回生词本','vocabulary'))}<div class="resource-toolbar"><input class="search" type="search" id="word-search" placeholder="搜索单词或释义" value="${esc(ui.wordSearch)}"><div class="row wrap">${!b.system?btn(icon('plus')+' 添加单词','new-word',`data-book="${id}"`):''}${btn(icon('book')+' 开始复习','study-book',`data-id="${id}"`,'primary')}${btn('语境巩固','context-article',`data-book="${id}"`)}${btn(icon('download'),'export-book',`data-id="${id}"`,'tiny')}</div></div>${words.length?`<div class="card history-card table-scroll"><table class="vocab-table"><thead><tr><th>单词</th><th>释义与例句</th><th>掌握状态</th><th>操作</th></tr></thead><tbody data-local-list>${words.map(w=>`<tr><td class="word">${esc(w.term)}</td><td style="white-space:normal;min-width:260px">${esc(w.meaning)}<div class="small muted" style="font-family:var(--serif)">${esc(w.example||'')}</div></td><td>${S.wordStatus[w.term]?.known?'<span class="mastery">✓ 已掌握</span>':'待复习'}</td><td>${btn(icon('volume'),'speak-word',`data-word="${esc(w.term)}"`,'tiny')}${btn(S.wordStatus[w.term]?.known?'重新复习':'已掌握','word-known',`data-word="${esc(w.term)}"`,'tiny')}${!b.system?btn(icon('trash'),'delete-word',`data-book="${id}" data-id="${w.id}"`,'tiny danger'):btn(icon('plus'),'save-system-word',`data-word="${esc(w.term)}"`,'tiny')}</td></tr>`).join('')}</tbody></table></div>`:empty(b.words.length?'没有匹配的单词':'还没有生词','在阅读中选中一个单词，或手动添加。',!b.system?btn('添加单词','new-word',`data-book="${id}"`,'primary'):'')}</section>`;}
function studyPage(id){const b=getBook(id);if(!b)return missing();const queue=ui.studyQueue||b.words;if(!queue.length)return `<section class="page compact">${empty('还没有可复习的单词','请先将单词加入词本。',goLink('返回词本','vocabulary/book/'+id,'btn primary'))}</section>`;if(ui.studyIndex>=queue.length)return `<section class="page compact">${empty('本轮复习完成',`你已完成 ${queue.length} 个词的复习，可以回到词本查看掌握状态。`,`${goLink('返回词本','vocabulary/book/'+id,'btn primary')} ${btn('再练一轮','study-book',`data-id="${id}"`)}`)}</section>`;const w=queue[ui.studyIndex];return `<section class="page compact">${pageTop('生词复习',`${esc(b.name)} · ${ui.studyIndex+1} / ${queue.length}`,goLink('返回词本','vocabulary/book/'+id))}<div class="progress" style="max-width:680px;margin:0 auto"><span style="width:${ui.studyIndex/queue.length*100}%"></span></div><div class="flashcard"><div class="word">${esc(w.term)}</div>${btn(icon('volume'),'speak-word',`data-word="${esc(w.term)}"`,'tiny')}${ui.studyReveal?`<div class="spacer"></div><div class="meaning">${esc(w.meaning)}</div><div class="example">${esc(w.example||'请尝试用这个词写一个句子。')}</div>`:'<p class="muted">先回忆词义，再查看答案。</p>'}</div><div class="study-actions">${ui.studyReveal?`${btn('还不熟悉','study-next','data-known="false"','danger')}${btn('已经掌握','study-next','data-known="true"','primary')}`:btn('显示释义','reveal-word','','primary')}</div></section>`;}
function articlesPage(id){if(id){const a=S.articles.find(a=>a.id===id);if(!a)return missing();return `<section class="page compact">${pageTop(esc(a.title),'本地语境示例 · 可保存、查词与记录理解',goLink('返回语境短文','vocabulary/articles'))}<article class="card article-content"><div class="english">${esc(a.text).replace(/\n/g,'<br>')}</div><div class="reference"><h3>中文参考</h3><p>${esc(a.translation)}</p></div><p class="small muted">本文由本地预置语境模板生成，未调用 AI 服务。目标词：${a.words.map(esc).join('、')}</p>${btn(icon('note')+' 写一条笔记','article-note',`data-id="${a.id}"`)}</article></section>`;}return `<section class="page compact">${pageTop('我的语境短文','将学过的单词放回具体语境',goLink('返回生词本','vocabulary'))}${S.articles.length?`<div class="resource-grid">${S.articles.map(a=>`<article class="card resource-card" data-action="open-article" data-id="${a.id}" tabindex="0" role="button"><h2>${icon('notebook')} ${esc(a.title)}</h2><p>${esc(a.text.slice(0,120))}…</p><div class="card-stats"><span>目标词<strong>${a.words.length}</strong></span><time>${date(a.at)}</time></div></article>`).join('')}</div>`:empty('还没有语境短文','在生词本中使用“语境巩固”功能，短文会保存到这里。',goLink('前往生词本','vocabulary','btn primary'))}</section>`;}
function noteGlyph(category) {
  return {'📝':'notebook','📘':'book','💡':'light','🎧':'headphones','✍️':'pen'}[category] || 'notebook';
}
function notesPage(){const notes=S.notes.filter(n=>ui.folder==='all'||n.folder===ui.folder);return `<section class="page compact">${pageTop('学习笔记','记录理解，保留自己的学习思路',`<div class="row">${btn(icon('folder')+' 新建文件夹','new-folder')}${btn(icon('plus')+' 新建笔记','new-note','','primary')}</div>`)}${S.folders.length?`<div class="folder-row"><button class="folder ${ui.folder==='all'?'active':''}" data-action="note-folder" data-id="all">全部笔记</button>${S.folders.map(f=>`<button class="folder ${ui.folder===f.id?'active':''}" data-action="note-folder" data-id="${f.id}">${icon('folder')} ${esc(f.name)}</button>`).join('')}</div>`:''}${notes.length?`<div class="resource-grid" data-local-list>${notes.map(n=>`<article class="card resource-card note-card" data-action="open-note" data-id="${n.id}" role="button" tabindex="0"><button class="card-menu icon-btn" data-action="note-menu" data-id="${n.id}" aria-label="管理笔记">${icon('more')}</button><h2>${icon(noteGlyph(n.emoji))} ${esc(n.title)}</h2><p>${esc(n.description||n.content.slice(0,90)||'开始写下你的理解…')}</p><div class="notes-meta">${esc(n.exam||'通用')} · ${esc(n.type||'综合笔记')} · ${date(n.updated)}</div></article>`).join('')}</div>`:empty('还没有笔记卡片','创建你的第一个笔记卡片，开始记录学习心得。',btn('创建笔记卡片','new-note','','primary'))}</section>`;}
function notePage(id){const n=S.notes.find(n=>n.id===id);if(!n)return missing();return `<section class="page compact">${pageTop('编辑笔记',`${esc(n.exam||'通用')} · ${esc(n.subject||'英语')}`,`<div class="row">${goLink('返回笔记本','notes')}${btn(icon('download')+' 导出','export-note',`data-id="${n.id}"`)}${btn('保存笔记','save-note',`data-id="${n.id}"`,'primary')}</div>`)}<input class="editor-title" id="note-title" aria-label="笔记标题" value="${esc(n.title)}" maxlength="100">${n.source?`<p class="small muted">来源：${esc(n.source)}</p>`:''}<div class="card"><div class="editor-toolbar">${btn('<b>B</b>','note-format','data-format="bold"','tiny')}${btn('<i>I</i>','note-format','data-format="italic"','tiny')}${btn('标题','note-format','data-format="heading"','tiny')}${btn('引用','note-format','data-format="quote"','tiny')}<span class="grow"></span><span class="small muted" id="note-save-status">自动保存</span></div><textarea class="note-editor" id="note-content" data-id="${n.id}" aria-label="笔记内容" placeholder="记录原文、问题和自己的理解…">${esc(n.content)}</textarea></div></section>`;}
function allMessages(){return [...S.messages,...D.wall];}
function wall(){return `<section class="page wall-page"><div class="wall-tools"><div><h1 class="page-title">留言墙</h1><p class="page-subtitle">把一句鼓励，留给正在努力的人。</p></div>${btn(icon('plus')+' 写一张便签','new-message','','primary')}</div><div class="wall-grid">${allMessages().map((m,i)=>`<article class="sticky-note" style="--sticky:${/^#[0-9a-f]{6}$/i.test(m.color)?m.color:'#fff391'};--rotate:${[-2,1,2,-1,1,-2][i%6]}deg"><header><span>●</span>${esc(m.name)}${m.featured?'<span class="featured">★ 精选</span>':''}</header><p>${esc(m.text)}</p><footer><time>${m.at?date(m.at):'示例留言'}</time><span class="grow"></span><button class="plain-btn" data-action="comment-message" data-id="${m.id}" aria-label="评论">${icon('comment')} ${(S.comments[m.id]||[]).length}</button><button class="plain-btn like ${S.likes[m.id]?'active':''}" data-action="like-message" data-id="${m.id}" aria-label="点赞">${icon('heart')} ${(m.likes||0)+(S.likes[m.id]?1:0)}</button>${S.messages.some(v=>v.id===m.id)?`<button class="plain-btn" data-action="delete-message" data-id="${m.id}" aria-label="删除便签">${icon('trash')}</button>`:''}</footer></article>`).join('')}</div><p class="center small muted">本地留言演示 · 新留言和互动只保存在当前浏览器</p></section>`;}
function sandbox(){return `<section class="page compact"><div class="subjects-heading"><h1 style="font-size:30px;color:var(--text)">知识沙盒</h1><p style="font-size:15px">探索、实验、理解各个学科的核心概念</p></div><div class="sandbox-grid">${[['board','数学函数','数学','函数图像','参数调整','探索数学函数的图像特征和性质变化。',false],['zap','物理模拟','物理','力学','电磁场','探索物理定律和现象的虚拟实验室。',true],['flask','化学实验','化学','反应演示','3D分子','在虚拟实验室中进行化学实验。',true]].map(([i,t,subject,a,b,desc,disabled])=>`<article class="sandbox-card ${disabled?'disabled':''}"><div class="cover">${icon(i,'large')}</div><div class="body"><div class="row between"><h2>${t}</h2><span class="badge ${disabled?'yellow':'dark'}">${disabled?'即将推出':subject}</span></div><div class="row wrap"><span class="pill">${a}</span><span class="pill">${b}</span></div><p>${desc}</p>${disabled?'<button class="btn soft" disabled>敬请期待</button>':goLink('开始探索','sandbox/math','btn primary')}</div></article>`).join('')}</div></section>`;}
function mathPlot(){const W=900,H=460,cx=W/2,cy=H/2,scale=35;let svg=`<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="函数图像">`;for(let x=-12;x<=12;x++){const px=cx+x*scale;svg+=`<line x1="${px}" x2="${px}" y1="0" y2="${H}" stroke="var(--line)" stroke-width="${x===0?2:0.6}"/>`;if(x&&x%2===0)svg+=`<text x="${px+3}" y="${cy+16}">${x}</text>`;}for(let y=-6;y<=6;y++){const py=cy-y*scale;svg+=`<line x1="0" x2="${W}" y1="${py}" y2="${py}" stroke="var(--line)" stroke-width="${y===0?2:0.6}"/>`;if(y&&y%2===0)svg+=`<text x="${cx+6}" y="${py-4}">${y}</text>`;}let points=[];for(let px=0;px<=W;px+=2){const x=(px-cx)/scale,y=ui.mathType==='sine'?ui.a*Math.sin(ui.b*x+ui.c):ui.mathType==='linear'?ui.a*x+ui.b:ui.a*x*x+ui.b*x+ui.c;points.push(`${px},${Math.max(-10000,Math.min(10000,cy-y*scale))}`);}return svg+`<polyline points="${points.join(' ')}" fill="none" stroke="#a74b80" stroke-width="3"/></svg>`;}
function mathPage(){return `<section class="page compact">${pageTop('数学函数','调整参数，观察图像变化。此内部页面为本地补充演示。',goLink('返回知识沙盒','sandbox'))}<div class="math-layout"><aside class="card math-controls"><label>函数类型<select id="math-type" class="search" style="min-width:0;width:100%"><option value="quadratic" ${ui.mathType==='quadratic'?'selected':''}>y = ax² + bx + c</option><option value="linear" ${ui.mathType==='linear'?'selected':''}>y = ax + b</option><option value="sine" ${ui.mathType==='sine'?'selected':''}>y = a sin(bx + c)</option></select></label>${['a','b','c'].map(p=>`<label>${p} = <span data-math-value="${p}">${ui[p]}</span><input type="range" min="-3" max="3" step="0.1" value="${ui[p]}" data-math="${p}"></label>`).join('')}${btn('重置参数','reset-math','','tiny')}</aside><div class="card math-plot" id="math-plot">${mathPlot()}</div></div></section>`;}
const PG_TITLES = {reading:'阅读理解',translation:'英译汉',writing:'写作'};

function postgraduate(part) {
  if (!Object.hasOwn(PG_TITLES,part)) return training();
  const key = ui.exam+'-'+part;
  const answer = S.pgDrafts[key] || '';
  const passage = D.passages[1];
  const prompt = part==='reading'
    ? `<h2>${esc(passage.title)}</h2><div class="reading-passage" lang="en">${passage.paragraphs.map(text=>`<p>${esc(text)}</p>`).join('')}</div>
       <p>阅读问题：技术帮助学习的前提是什么？请写出你的判断，并引用相关原文。</p>`
    : `<h2>${esc(workshopPrompt(ui.exam,part).title)}</h2><p class="english" lang="en">${esc(workshopPrompt(ui.exam,part).text)}</p>`;
  return `<section class="page compact">
    ${pageTop(examName(ui.exam)+' · '+PG_TITLES[part],'旧版交互示例 · 草稿沿用原题',
      goLink(icon('back')+' 返回专项练习','training/'+ui.exam,'btn tiny'))}
    <div class="card article-content">${prompt}
      <label class="form-field"><span>我的作答</span>
        <textarea class="writing-area" id="pg-answer" data-v3-pg="${key}" maxlength="12000"
          placeholder="${part==='reading'?'写下理解与原文依据':part==='translation'?'写出中文译文':'Write your email here'}">${esc(answer)}</textarea>
      </label>
      <p class="deyan-pg-draft">作答自动保存在当前浏览器，返回专项或刷新后可继续。</p>
      ${btn('查看参考与检查要点','pg-reference',`data-kind="${part}"`,'primary')}
      ${part==='reading'?'':`<div class="revision-launch"><div><strong>从初稿到修改稿</strong>
        <p>保留原始表达，对照修改目标完成第二稿。</p></div>
        ${btn('进入修改与对比','v3-open-revision',`data-kind="${part}"`,'tiny')}
      </div>`}
    </div>
  </section>`;
}
function missing(){return `<section class="page compact">${empty('没有找到这条记录','记录可能已被移除，或尚未在当前浏览器中创建。',goLink('返回首页','home','btn primary'))}</section>`;}
function about(){modal('关于这份复刻',`<p>根据你提供的 得言 操作录屏，还原页面风格、导航结构及主要交互。它是可离线打开的单文件 HTML，不属于原网站，也不会登录或向原站发送数据。</p><div class="about-scope"><div class="scope-line"><strong>已实现</strong><span>筛选、作答、提交、解析、历史成绩、错题收藏与重做、生词复习、笔记、便签、主题、图片草稿和手写标注。</span></div><div class="scope-line"><strong>示例题库</strong><span>包含录屏中可读的节选和原创补充内容；年份与套次用于复刻筛选交互，不代表已收录全部对应真题。</span></div><div class="scope-line"><strong>音频</strong><span>采用浏览器合成语音进行示例朗读，非官方听力音频；需要设备提供英文语音。</span></div><div class="scope-line"><strong>AI 与识别</strong><span>未接入真实模型、OCR 或云端服务。文字反馈为本地规则演示，手写图片可上传保存，尚不能识别评分。</span></div><div class="scope-line"><strong>数据</strong><span>仅保存在当前浏览器，可在个人菜单导出 JSON 备份。${storageOK?'当前浏览器支持保存。':'当前保存不可用，请及时导出。'}</span></div></div><div class="dialog-actions">${btn('知道了','close-dialog','','primary')}</div>`);}
function profile(){modal('我的学习空间',`<div class="profile-info"><span class="profile-avatar">${esc(S.profile.emoji)}</span><div><strong>${esc(S.profile.name)}</strong><div class="small muted">${S.history.length} 次练习 · ${S.notes.length} 条笔记 · ${S.books.reduce((n,b)=>n+b.words.length,0)} 个生词</div></div></div><div class="profile-links">${btn(icon('pen')+' 修改昵称','edit-profile')}${btn(icon('download')+' 导出全部学习数据','export-all')}${btn(icon('upload')+' 导入学习备份','import-all')}${btn(icon('info')+' 复刻与演示说明','about')}</div><input id="backup-input" type="file" accept="application/json,.json" hidden>`);}
function collectionForm(){modal(icon('book')+' 创建错题集合',`<form data-form="collection"><label class="form-field"><span>集合名称 *</span><input name="name" required maxlength="40" placeholder="例如：阅读中的同义替换"></label><label class="form-field"><span>描述</span><textarea name="description" maxlength="200" placeholder="记录你准备怎样复习"></textarea></label><label class="form-field"><span>集合类型</span><select name="type">${['通用错题','听力错题','阅读错题','写作错题','重要错题','词汇本'].map(t=>`<option>${t}</option>`).join('')}</select></label><div class="dialog-actions">${btn('取消','close-dialog','','soft')}<button class="btn primary" type="submit">创建集合</button></div></form>`);}
function bookForm(){modal(icon('notebook')+' 创建生词本',`<form data-form="book"><label class="form-field"><span>词本名称 *</span><input name="name" required maxlength="40" placeholder="例如：阅读中遇到的熟词生义"></label><label class="form-field"><span>描述</span><textarea name="description" maxlength="200"></textarea></label><div class="dialog-actions">${btn('取消','close-dialog','','soft')}<button class="btn primary" type="submit">创建词本</button></div></form>`);}
function noteForm(source=''){modal(icon('notebook')+' 创建笔记卡片',`<form data-form="note"><input type="hidden" name="source" value="${esc(source)}"><label class="form-field"><span>卡片标题 *</span><input name="title" required maxlength="100" placeholder="例如：七年级读书会笔记"></label><label class="form-field"><span>描述</span><textarea name="description" maxlength="300" placeholder="简要描述这个笔记卡片的用途…"></textarea></label><div class="form-grid"><label class="form-field"><span>考试类型 *</span><select name="exam" required><option value="">请选择</option>${['初中英语','高中英语','通用学习'].map(t=>`<option ${currentPaper&&t===('大学'+examName(currentPaper.exam))?'selected':''}>${t}</option>`).join('')}</select></label><label class="form-field"><span>科目 *</span><select name="subject" required><option value="英语">英语</option><option>综合</option></select></label></div><label class="form-field"><span>卡片类型</span><select name="type">${['综合笔记','阅读笔记','词汇笔记','听力笔记','写作笔记','翻译笔记'].map(t=>`<option>${t}</option>`).join('')}</select></label><div class="form-grid"><label class="form-field"><span>文件夹</span><select name="folder"><option value="">未分类</option>${S.folders.map(f=>`<option value="${f.id}">${esc(f.name)}</option>`).join('')}</select></label><label class="form-field"><span>封面 Emoji</span><select name="emoji"><option value="📝">笔记</option><option value="📘">阅读</option><option value="💡">方法</option><option value="🎧">听力</option><option value="✍️">写作</option></select></label></div><div class="dialog-actions">${btn('取消','close-dialog','','soft')}<button type="submit" class="btn primary">创建卡片</button></div></form>`);}
function newWordForm(book='my',word=''){if(!word){ui.wordContext='';ui.wordSource='';}modal('添加生词',`<form data-form="word"><label class="form-field"><span>单词 *</span><input name="term" value="${esc(word)}" required maxlength="70"></label><label class="form-field"><span>释义 *</span><input name="meaning" required maxlength="250" placeholder="写出这个语境中的意思"></label><label class="form-field"><span>例句</span><textarea name="example" maxlength="700">${esc(word?ui.wordContext||'':'')}</textarea></label><label class="form-field"><span>保存到</span><select name="book">${S.books.map(b=>`<option value="${b.id}" ${b.id===book?'selected':''}>${esc(b.name)}</option>`).join('')}</select></label><div class="dialog-actions">${btn('取消','close-dialog','','soft')}<button class="btn primary" type="submit">保存单词</button></div></form>`);}
function addMistake(qid,recordId){const r=getRecord(recordId);if(!r)return toast('没有找到答卷');modal('加入错题本',`<p>第 ${qid} 题：${esc(qInfo(qid,r.paper).stem)}</p><form data-form="mistake"><input type="hidden" name="qid" value="${qid}"><input type="hidden" name="recordId" value="${recordId}"><label class="form-field"><span>选择错题集合</span><select name="collection">${S.collections.map(c=>`<option value="${c.id}">${esc(c.name)}（${c.items.length}题）</option>`).join('')}</select></label><div class="dialog-actions">${btn('新建集合','new-collection','','soft')}<button type="submit" class="btn primary">添加到集合</button></div></form>`);}
function smallPaper(qid,recordId){const sourceRecord=getRecord(recordId),source=sourceRecord?paperTitle(sourceRecord.paper)+' · '+qid:'';const matched=S.notes.filter(n=>n.source===source);modal(icon('pen')+' 小纸条',`${matched.map(n=>`<div class="small-paper"><strong>${esc(n.title)}</strong><p>${esc(n.content||n.description)}</p><time>${date(n.updated)}</time></div>`).join('')||'<p class="muted">给这道题留下一条自己的理解。</p>'}<form data-form="paper"><input type="hidden" name="source" value="${esc(source)}"><label class="form-field"><span>我的思考</span><textarea name="content" required maxlength="2000" placeholder="我为什么选错？原文依据在哪里？"></textarea></label><div class="dialog-actions"><button class="btn primary" type="submit">保存小纸条</button></div></form>`);}
function retryMistake(collection,itemId){const c=S.collections.find(c=>c.id===collection),item=c?.items.find(i=>i.id===itemId);if(!item)return;const q=qInfo(item.qid,item.paper);modal('重新练习 · 第'+item.qid+'题',`<form data-form="retry"><input hidden name="collection" value="${c.id}"><input hidden name="itemId" value="${item.id}"><p class="english">${esc(q.stem)}</p>${q.options?q.options.map((o,i)=>`<label class="option"><input type="radio" name="answer" value="${i}" required><span>${'ABCD'[i]}. ${esc(o)}</span></label>`).join(''):`<label class="form-field"><span>写出单词或对应段落字母</span><input name="answer" required autocomplete="off"></label>`}<div id="retry-feedback"></div><div class="dialog-actions"><button class="btn primary" type="submit">检查答案</button></div></form>`);}
function updateProgress(){const d=getDraft();if(!d)return;const answers=d.answers;$$('.q-number').forEach(el=>{const id=el.dataset.qid;el.classList.toggle('answered',answers[id]!==undefined&&answers[id]!=='');});const count=Object.values(answers).filter(a=>a!==undefined&&a!=='').length;const sheet=$('.answer-sheet');if(sheet){const label=$('.small.muted',sheet);if(label)label.textContent='已作答 '+count+' / 55';const bar=$('.progress>span',sheet);if(bar)bar.style.width=count/55*100+'%';}}
function jumpQuestion(id){id=Number(id);if(id>=46){ui.passage=id>=51?1:0;render(true);}let target=$('#q-'+id);if(!target){target=$(id<=35?'#fill-section':id<=45?'#matching-section':'#careful-section');if(id<=35){ui.fillActive=id;render(true);target=$('#fill-section');}else if(id<=45){ui.matchActive=id;render(true);target=$('#matching-section');}}target?.scrollIntoView({behavior:'smooth',block:'start'});}
function saveNote(){const n=S.notes.find(n=>n.id===$('#note-content')?.dataset.id);if(!n)return;const title=$('#note-title').value.trim()||'未命名笔记',content=$('#note-content').value;if(n.title!==title||n.content!==content){n.title=title;n.content=content;n.updated=now();}persist();const status=$('#note-save-status');if(status)status.textContent='已保存';}
function playSpeech(text,rate=1,onend){if(!('speechSynthesis'in window)){toast('当前浏览器不支持语音，请阅读原文');return;}stopAudio();const u=new SpeechSynthesisUtterance(text);u.lang='en-US';u.rate=rate;const voices=speechSynthesis.getVoices(),voice=voices.find(v=>/^en-US/.test(v.lang))||voices.find(v=>/^en/.test(v.lang));if(voice)u.voice=voice;u.onend=()=>onend?.();u.onerror=e=>{if(!['canceled','interrupted'].includes(e.error))toast('语音暂不可用，可查看原文继续练习');};speechSynthesis.speak(u);return u;}
function playAudio(group,startAt=0) {
  const container = $(`[data-audio-player="${group}"]`);
  if (!container) return;
  const button = $('.play-audio',container);
  const progress = $('.audio-progress',container);
  const time = $('.audio-time',container);
  const run = mockActive() ? getDraft() : null;
  if (run?.session.played[group]) return toast('模考中每段示例音频只播放一次');
  if (audioState?.group===group && practiceAudio) {
    if (practiceAudio.paused) {
      practiceAudio.play().then(()=>audioButton(button,true)).catch(()=>toast('音频暂无法播放，请重试'));
    } else {
      practiceAudio.pause();
      audioButton(button);
    }
    return;
  }
  stopAudio();
  const [start,end] = listeningRanges()[group];
  const from = listeningClip(start);
  const length = end-start;
  const audio = practiceAudio = new Audio();
  const state = audioState = {group,index:startAt,elapsed:0};
  function failed() {
    if (practiceAudio!==audio) return;
    stopAudio();
    toast('音频暂无法播放，请重试');
  }
  function next() {
    if (practiceAudio!==audio) return;
    $$('.transcript p').forEach(line=>line.classList.toggle('speaking',Number(line.dataset.idx)===from+state.index));
    progress.value = state.index/length*100;
    audioButton(button,true,Boolean(run));
    playPracticeClip(audio,from+state.index,Number($('.audio-speed',container).value)||1).then(()=>{
      if (practiceAudio===audio && run && !run.session.played[group]) {
        run.session.played[group] = true;
        persist();
      }
    }).catch(failed);
  }
  audio.onerror = failed;
  audio.ontimeupdate = () => {
    const seconds = Math.floor(state.elapsed+audio.currentTime);
    time.textContent = Math.floor(seconds/60)+':'+String(seconds%60).padStart(2,'0');
  };
  audio.onended = () => {
    state.elapsed += audio.duration;
    state.index++;
    if (state.index<length) next();
    else {
      progress.value = 100;
      stopAudio();
    }
  };
  next();
}

function playListeningLine(index) {
  stopAudio();
  const audio = practiceAudio = new Audio();
  audio.onended = stopPracticeAudio;
  playPracticeClip(audio,index).catch(()=>{
    if (practiceAudio!==audio) return;
    stopPracticeAudio();
    toast('音频暂无法播放，请重试');
  });
}
async function handleImage(file,kind){const draft=getDraft();if(!file||!draft)return;if(!file.type.startsWith('image/'))return toast('请选择图片文件');if(file.size>15*1024*1024)return toast('图片过大，请使用15MB以内的图片');try{const data=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=reject;reader.readAsDataURL(file);});const img=await new Promise((resolve,reject)=>{const im=new Image();im.onload=()=>resolve(im);im.onerror=reject;im.src=data;});const canvas=document.createElement('canvas'),scale=Math.min(1,1400/Math.max(img.width,img.height));canvas.width=Math.round(img.width*scale);canvas.height=Math.round(img.height*scale);canvas.getContext('2d').drawImage(img,0,0,canvas.width,canvas.height);if(!Object.values(S.drafts).includes(draft))return;draft.images[kind]=canvas.toDataURL('image/jpeg',.8);draft.modes[kind]='photo';const saved=persist();if(getDraft()===draft){render(true);if(saved)toast('图片已保留，可切回文本继续编辑');}}catch(e){toast('无法读取这张图片，请换一张 JPG 或 PNG 图片');}}
function initInk(){if(!route.startsWith('exam/')&&!route.startsWith('analysis/'))return;const c=document.createElement('canvas');c.id='ink-canvas';c.width=Math.max(document.documentElement.clientWidth,document.documentElement.scrollWidth);c.height=Math.max(document.documentElement.scrollHeight,innerHeight);c.setAttribute('aria-label','手写标注层');document.body.append(c);inkCanvas=c;const d=getDraft();inkPaths=JSON.parse(JSON.stringify((route.startsWith('analysis/')?getRecord(route.split('/')[1])?.ink:d?.ink)||[]));c.classList.toggle('enabled',ui.ink);drawInk();const point=e=>({x:e.clientX+scrollX,y:e.clientY+scrollY});c.addEventListener('pointerdown',e=>{if(!ui.ink)return;c.setPointerCapture(e.pointerId);currentInk={color:ui.inkColor,points:[point(e)]};inkPaths.push(currentInk);drawInk();});c.addEventListener('pointermove',e=>{if(!currentInk)return;currentInk.points.push(point(e));drawInk();});const end=()=>{currentInk=null;};c.addEventListener('pointerup',end);c.addEventListener('pointercancel',end);}
function drawInk(){if(!inkCanvas)return;const ctx=inkCanvas.getContext('2d');ctx.clearRect(0,0,inkCanvas.width,inkCanvas.height);ctx.lineWidth=2.5;ctx.lineCap='round';ctx.lineJoin='round';inkPaths.forEach(path=>{ctx.strokeStyle=path.color;ctx.beginPath();path.points.forEach((p,i)=>i?ctx.lineTo(p.x,p.y):ctx.moveTo(p.x,p.y));ctx.stroke();});}
function saveInk(){if(route.startsWith('analysis/')){const r=S.history.find(h=>h.id===route.split('/')[1]);if(r)r.ink=inkPaths;}else if(getDraft())getDraft().ink=inkPaths;persist();toast('笔迹已保存');}
function render(preserveScroll=false){const scroll=scrollY;clearInterval(clockTimer);if(audioState)stopAudio();$('#ink-canvas')?.remove();inkCanvas=null;ui.ink=false;$('#word-popup').hidden=true;route=decodeURIComponent(location.hash.replace(/^#\/?/,'')||'home');const parts=route.split('/'),root=parts[0];document.body.classList.toggle('dark',S.theme==='dark');header();let html;
switch(root){case'word-lab':html=wlRoute(parts);break;case'gaokao':html=gkRoutePage(parts);break;case'reading-lab':html=pausedReadingPage();break;case'reading-lesson':html=pausedReadingPage();break;case'today':html=todayPage();break;case'workshop':html=parts[1]?workshopPage(parts[1]):workshopsPage();break;case'expressions':html=expressionsPage(parts[1]);break;case'review':html=reviewPage(parts[1]);break;case'home':html=home();break;case'subjects':html=subjects();break;case'papers':ui.exam=['cet4','cet6'].includes(parts[1])?parts[1]:'cet4';html=papers();break;case'training':ui.exam=parts[1]||'cet4';html=training();break;case'pg':ui.exam=['english1','english2'].includes(parts[1])?parts[1]:'english1';html=parts[3]===PG_BANK_ID?pgBankPractice(ui.exam,parts[2]):postgraduate(parts[2]||'reading');break;case'exam':currentPaper=paperFromRoute(parts);ui.exam=currentPaper.exam;ensureDraft(currentPaper);html=exam();break;case'result':{const r=getRecord(parts[1]);if(r)currentPaper=r.paper;html=result(r);break;}case'analysis':{const r=getRecord(parts[1]);if(r){currentPaper=r.paper;ui.exam=r.paper.exam;html=exam(true,r);}else html=missing();break;}case'history':ui.exam=parts[1]||'cet4';html=historyPage();break;case'mistakes':html=parts[1]?collectionPage(parts[1]):mistakes();break;case'vocabulary':html=parts[1]==='book'?bookPage(parts[2]):parts[1]==='study'?studyPage(parts[2]):parts[1]==='articles'?articlesPage(parts[2]):vocabulary();break;case'notes':html=parts[1]?notePage(parts[1]):notesPage();break;case'wall':html=wall();break;case'sandbox':html=parts[1]==='math'?mathPage():sandbox();break;default:html=missing();}
$('#main').innerHTML=html;document.title=(root==='home'?'得言':({subjects:'选择练习科目',papers:'试卷列表',exam:'考试页面',result:'考试成绩',analysis:'答卷分析',history:'历史成绩',mistakes:'错题本',vocabulary:'生词本',notes:'笔记本',wall:'留言墙',sandbox:'知识沙盒',training:'专题训练',pg:examName(ui.exam)+' · '+((parts[3]===PG_BANK_ID?PG_PARTS.find(([id])=>id===parts[2])?.[1]:PG_TITLES[parts[2]])||'专项练习')}[root]||'学习空间'))+' | 得言';
if(root==='exam'){const tick=()=>{const el=$('#exam-clock'),d=getDraft();if(el&&d){const sec=Math.floor((Date.now()-d.started)/1000);el.textContent='练习用时 '+String(Math.floor(sec/60)).padStart(2,'0')+':'+String(sec%60).padStart(2,'0');}};tick();clockTimer=setInterval(tick,1000);}
window.scrollTo({top:preserveScroll?scroll:0,behavior:'instant'});if(root==='exam'||root==='analysis')requestAnimationFrame(initInk);
}
/* Runs inside the application scope, preserving the original pages and stored data. */
let activeMode='training';
const STAGES=[['writing','写作',30],['listening','听力',25],['reading','阅读',40],['translation','翻译',30]];
const FAULTS=['词义不清','句子结构','定位不准','同义替换','推断过度','听辨困难','粗心遗漏'];
ui.v2={readingView:'careful',readQ:46,selectedEvidence:null,leftScroll:{},showReference:false,showHint:false,showTranslation:false,reviewFilter:'due',recordFilter:'all',cleanTrend:true,pickMode:'training',pickFocus:'all'};
S.reviewMeta=S.reviewMeta||{};
S.history.forEach(h=>{h.legacy=!h.interactionVersion;h.mode=h.mode||'training';h.scope=h.scope||'all';h.helpUsage=h.helpUsage||{};h.evidence=h.evidence||{};h.complete=!!h.complete;});
const draftStoreKey=(p,mode=activeMode)=>paperKey(p)+(mode==='mock'?'--mock':'');
const stageDuration=(index,p)=>((index===1&&p.exam==='cet6')?30:STAGES[index][2])*60000;
const helperCount=h=>Object.values(h||{}).reduce((n,v)=>n+(Number(v)||0),0);
const v1EnsureDraft=ensureDraft;
ensureDraft=function(p){const k=draftStoreKey(p);if(!S.drafts[k])S.drafts[k]={paper:{...p},answers:{},writing:'',translation:'',modes:{writing:'text',translation:'text'},images:{},started:Date.now(),ink:[],mode:activeMode,scope:'all',evidence:{},helpUsage:{}};const d=S.drafts[k];d.mode=activeMode;d.evidence=d.evidence||{};d.helpUsage=d.helpUsage||{};d.modes=d.modes||{writing:'text',translation:'text'};d.images=d.images||{};if(activeMode==='mock'&&!d.session)d.session={stage:0,deadline:Date.now()+stageDuration(0,p),started:Date.now(),played:{}};return d;};
const currentRun=()=>location.hash.startsWith('#/exam/')?getDraft():null;
const mockActive=()=>activeMode==='mock'&&location.hash.startsWith('#/exam/');
function usedHelp(kind){const d=currentRun();if(d&&d.mode!=='mock'){d.helpUsage[kind]=(d.helpUsage[kind]||0)+1;scheduleSave();}}
function completedRecord(r){return Array.from({length:55},(_,i)=>i+1).every(i=>r.answers[i]!==undefined&&r.answers[i]!=='')&&!!(r.writing?.trim()||r.images?.writing)&&!!(r.translation?.trim()||r.images?.translation);}
const v1CreateRecord=createRecord;
createRecord=function(p,d,sample=false){const r=v1CreateRecord(p,d,sample);r.interactionVersion=2;r.mode=d.mode||'training';r.scope=d.scope||'all';r.evidence=JSON.parse(JSON.stringify(d.evidence||{}));r.helpUsage={...(d.helpUsage||{})};r.assisted=helperCount(r.helpUsage)>0;r.attempt=S.history.filter(h=>h.paperKey===r.paperKey&&(h.mode||'training')===r.mode).length+1;r.complete=completedRecord(r)&&r.scope==='all'&&!d.endedEarly;r.endedEarly=!!d.endedEarly;r.finishedAllStages=r.mode!=='mock'||!!d.finishedAllStages;r.elapsed=Math.max(0,Math.round((Date.now()-d.started)/1000));return r;};
const v1Header=header;
header=function(){v1Header();const nav=$('.nav'),anchor=document.createElement('a');anchor.href='#/review';anchor.className='review-nav '+(location.hash.startsWith('#/review')?'active':'');const due=reviewUnits().filter(u=>reviewDue(u)).length;anchor.innerHTML='复习任务'+(due?`<span class="review-dot">${Math.min(due,99)}</span>`:'');const before=$('a[href="#/vocabulary"]',nav);nav.insertBefore(anchor,before);$('a[href="#/notes"]',nav)?.classList.add('nav-v2-secondary');};
function modePicker(){const p=ui.v2.pendingPaper||currentSamplePaper(ui.exam),mode=ui.v2.pickMode,existing=S.drafts[draftStoreKey(p,mode)];ui.v2.pendingPaper=p;modal('选择这次练习的方式',`<p class="small muted">${paperTitle(p)} · 示例内容</p><div class="mode-picker"><button class="mode-option ${mode==='training'?'selected':''}" data-action="v2-pick-mode" data-mode="training" aria-pressed="${mode==='training'}"><span class="mode-icon">${icon('openbook')}</span><strong>自由训练</strong><p>可查词、看提示、反复听音。支持阅读分屏与证据标注，辅助使用会写入记录。</p></button><button class="mode-option ${mode==='mock'?'selected':''}" data-action="v2-pick-mode" data-mode="mock" aria-pressed="${mode==='mock'}"><span class="mode-icon">${icon('clock')}</span><strong>限时模考</strong><p>按写作、听力、阅读、翻译顺序推进。限时作答，交卷后查看解析。</p></button></div>${mode==='training'?`<label class="small muted">这次重点练什么？</label><div class="mode-focus">${[['all','整卷练习'],['listening','听力'],['reading','阅读'],['writing','写作'],['translation','翻译']].map(([id,t])=>`<button class="segment ${ui.v2.pickFocus===id?'active':''}" data-action="v2-pick-focus" data-focus="${id}" aria-pressed="${ui.v2.pickFocus===id}">${t}</button>`).join('')}</div>`:`<div class="mode-rules">写作30分钟 → 听力${p.exam==='cet6'?30:25}分钟 → 阅读40分钟 → 翻译30分钟。阶段交卷后不能返回修改；离开页面不会暂停计时。<br>此为浏览器限时交互演示，音频使用合成朗读，成绩仅供流程体验。</div>`}${existing?`<div class="mode-resume">已有${mode==='mock'?'模考':'训练'}草稿，文字、选项与阶段进度可以继续恢复。</div>`:''}<div class="dialog-actions">${existing?btn('重新开始','v2-restart-mode','','soft'):btn('取消','close-dialog','','soft')}${btn(existing?'继续本次'+(mode==='mock'?'模考':'训练'):'开始'+(mode==='mock'?'模考':'训练'),'v2-begin','','primary')}</div>`);}
function beginRun(reset=false){const p=ui.v2.pendingPaper||currentSamplePaper(ui.exam);activeMode=ui.v2.pickMode;const k=draftStoreKey(p);if(reset)delete S.drafts[k];currentPaper=p;const d=ensureDraft(p);d.scope=activeMode==='mock'?'all':ui.v2.pickFocus;ui.special=null;ui.passage=0;ui.v2.readQ=46;ui.v2.readingView='careful';ui.v2.showHint=false;ui.v2.showReference=false;ui.v2.showTranslation=false;persist();$('#dialog').close();navigate(cetRunPath(p,activeMode));}
function trainingContext(d){return `<div class="exam-context"><div class="context-title"><span class="mode-badge">自由训练</span><h1>${paperTitle(currentPaper)}</h1><span class="new-feature-label">交互升级</span><span class="grow"></span>${goLink(icon('clock')+' 复习任务','review','btn tiny')}</div><div class="context-meta">文本、选项与原文证据自动保存。使用原文、翻译、查词或提示会计入辅助记录。</div><div class="practice-focus">${[['all','整卷'],['listening','听力'],['reading','阅读工作台'],['writing','写作'],['translation','翻译']].map(([id,t])=>`<button class="${d.scope===id?'active':''}" data-action="v2-practice-focus" data-focus="${id}" aria-pressed="${d.scope===id}">${t}</button>`).join('')}</div></div>`;}
function mockContext(d){const index=d.session.stage;return `<div class="exam-context"><div class="context-title"><span class="mode-badge mock">限时模考</span><h1>${paperTitle(currentPaper)}</h1><span class="mock-clock-big" id="v2-mock-clock">--:--</span></div><div class="mock-stages">${STAGES.map(([id,name,duration],i)=>`${i?'<i class="stage-separator"></i>':''}<span class="mock-stage ${i===index?'active':i<index?'done':''}"><i>${i<index?'✓':i+1}</i>${name}<span class="phase-duration">${i===1&&currentPaper.exam==='cet6'?30:duration}分钟</span></span>`).join('')}</div><div class="context-meta">当前为${STAGES[index][1]}阶段。辅助内容已收起，计时保留到本次模考结束；听力为示例合成朗读。</div></div>`;}
const v1AnswerSheet=answerSheet;
answerSheet=function(review,record){
  if(review)return v1AnswerSheet(review,record);
  const d=getDraft(),mock=d.mode==='mock',scope=mock?STAGES[d.session.stage][0]:d.scope;
  const parts=scope==='all'?['listening','reading','writing','translation']:[scope];
  const ids=parts.flatMap(part=>part==='listening'?Array.from({length:25},(_,i)=>i+1):part==='reading'?Array.from({length:30},(_,i)=>i+26):[]);
  const count=ids.filter(id=>d.answers[id]!==undefined&&d.answers[id]!=='').length;
  const textProgress=parts.filter(part=>part==='writing'||part==='translation').map(part=>(part==='writing'?'写作':'翻译')+' '+wordCount(d[part])+' 词').join(' · ');
  const progress=ids.length?'已作答 '+count+' / '+ids.length+(scope==='all'?' 道客观题':''):textProgress;
  const groups=parts.map(part=>{
    if(part==='writing'||part==='translation')return `<div class="sheet-group"><div class="sheet-title ${part==='writing'?'pink':'orange'}">${part==='writing'?'Ⅲ 写作部分':'Ⅳ 翻译部分'}</div>${btn(part==='writing'?'短文写作':'短文翻译','jump-section',`data-section="${part}"`,'tiny')}<p class="small muted" data-part-count="${part}">${wordCount(d[part])} 词${d.images?.[part]?' · 已保存图片':''}</p></div>`;
    const from=part==='listening'?1:26,to=part==='listening'?25:55;
    return `<div class="sheet-group"><div class="sheet-title">${part==='listening'?'Ⅰ 听力部分':'Ⅱ 阅读部分'}</div><div class="numbers">${Array.from({length:to-from+1},(_,i)=>{const n=from+i,a=d.answers[n]!==undefined&&d.answers[n]!=='';return `<button class="q-number ${a?'answered':''}" data-action="jump-question" data-qid="${n}" aria-label="第${n}题${a?'，已作答':''}">${n}</button>`;}).join('')}</div></div>`;
  }).join('');
  const index=d.session?.stage||0,next=index<3?'交卷并进入'+STAGES[index+1][1]:'提交整份答卷';
  const footer=mock?`<div class="mock-actions">${btn(next,'v2-next-stage','','primary')}${index<3?btn('提前结束','v2-end-early','','tiny danger'):''}</div><p class="small muted">本阶段交卷后将锁定。</p>`:`<span class="exam-clock" id="exam-clock"></span>${btn('保存草稿','save-draft','','pink')}${btn('提交答卷','submit-exam','','primary')}`;
  return `<aside class="card answer-sheet"><h2>${paperTitle(currentPaper)}</h2><div class="small muted sheet-progress-label">${mock?'当前阶段':scope==='all'?'整卷训练':'专项训练'} · ${progress}</div>${ids.length?`<div class="progress"><span style="width:${count/ids.length*100}%"></span></div>`:''}${groups}<div class="sheet-footer">${footer}</div></aside>`;
};
const v1UpdateProgress=updateProgress;
updateProgress=function(){
  const d=currentRun();if(!d)return;
  const scope=d.mode==='mock'?STAGES[d.session.stage][0]:d.scope;
  const ids=scope==='all'?Array.from({length:55},(_,i)=>i+1):scope==='listening'?Array.from({length:25},(_,i)=>i+1):scope==='reading'?Array.from({length:30},(_,i)=>i+26):[];
  const count=ids.filter(id=>d.answers[id]!==undefined&&d.answers[id]!=='').length;
  const sheet=$('.answer-sheet');if(!sheet)return;
  $$('.q-number',sheet).forEach(el=>{const answered=d.answers[el.dataset.qid]!==undefined&&d.answers[el.dataset.qid]!=='';el.classList.toggle('answered',answered);el.setAttribute('aria-label','第'+el.dataset.qid+'题'+(answered?'，已作答':''));});
  const label=$('.sheet-progress-label',sheet);if(label)label.textContent=(d.mode==='mock'?'当前阶段':scope==='all'?'整卷训练':'专项训练')+' · '+(ids.length?'已作答 '+count+' / '+ids.length+(scope==='all'?' 道客观题':''):(scope==='writing'?'写作':'翻译')+' '+wordCount(d[scope])+' 词');
  const bar=$('.progress>span',sheet);if(bar&&ids.length)bar.style.width=count/ids.length*100+'%';
  $$('[data-part-count]',sheet).forEach(el=>el.textContent=wordCount(d[el.dataset.partCount])+' 词'+(d.images?.[el.dataset.partCount]?' · 已保存图片':''));
};
function trainingSubmitDialog(){
  const d=getDraft(),scope=d.scope,ids=scope==='all'?Array.from({length:55},(_,i)=>i+1):scope==='listening'?Array.from({length:25},(_,i)=>i+1):scope==='reading'?Array.from({length:30},(_,i)=>i+26):[];
  const count=ids.filter(id=>d.answers[id]!==undefined&&d.answers[id]!=='').length;
  const detail=ids.length?'当前'+(scope==='all'?'整卷':'专项')+'客观题已作答 '+count+' / '+ids.length+'。':(scope==='writing'?'作文':'翻译')+' '+wordCount(d[scope])+' 词。';
  modal('提交'+(scope==='all'?'整卷训练':'本次专项'),`<p>${detail}</p>${scope==='all'?`<p>作文 ${wordCount(d.writing)} 词，翻译 ${wordCount(d.translation)} 词。</p>`:''}${ids.length&&count<ids.length?'<p class="muted">仍有未作答题目，将按当前内容保存练习记录。</p>':''}<p class="small muted">辅助使用和本次练习范围会一并保存。</p><div class="dialog-actions">${btn('继续作答','close-dialog','','soft')}${btn('确认提交','confirm-submit','','primary')}</div>`);
}
const v1WritingSection=writingSection;
writingSection=function(kind,review,record){return v1WritingSection(kind,review,record).replace('AI 助手：评分 + 分析 + 建议','交卷后查看练习反馈');};
document.addEventListener('input',e=>{if(e.target.dataset.writing)queueMicrotask(updateProgress);},true);
const v1Exam=exam;
exam=function(review=false,record=null){const d=getDraft();const mode=review?(record.mode||'training'):d.mode;const parts=review?['listening','reading','writing','translation']:mode==='mock'?[STAGES[d.session.stage][0]]:d.scope==='all'?['listening','reading','writing','translation']:[d.scope];if(!review&&mode==='mock'){d.modes={writing:'text',translation:'text'};}return `<section class="page exam-layout v2-exam-layout ${!review&&mode==='mock'?'mock-exam':''}">${review?`<div class="exam-context"><div class="context-title"><span class="mode-badge">${record.sample?'示例解析':'答卷复盘'}</span><h1>${paperTitle(currentPaper)}</h1><span class="grow"></span></div><div class="context-meta">${record.sample?'查看示例答案与原文依据。':recordModeLabel(record)+' · '+(record.attempt>1?'同卷第'+record.attempt+'次作答':'首次作答')+' · '+(record.assisted?'使用过辅助':'无辅助记录')+'。阅读工作台可对照你的证据与参考依据。'}</div></div>`:mode==='mock'?mockContext(d):trainingContext(d)}<div class="exam-content">${parts.map(part=>part==='listening'?listeningSection(review,record):part==='reading'?readingSection(review,record):writingSection(part,review,record)).join('')}</div>${answerSheet(review,record)}</section>${!review&&mode==='mock'?'':`<div class="ink-toolbar">${btn(icon('pen'),'toggle-ink','','tiny')}${btn(icon('undo'),'undo-ink','','tiny')}${btn('保存笔迹','save-ink','','tiny')}</div>`}`;};
function recordModeLabel(r){return r.mode==='mock'?'限时模考':r.scope&&r.scope!=='all'?({reading:'阅读专项',listening:'听力专项',writing:'写作专项',translation:'翻译专项'}[r.scope]||'专项训练'):'自由训练';}
function finishRun(early=false,reason='manual'){if(ui.v2.finishing)return;ui.v2.finishing=true;clearInterval(clockTimer);stopAudio();const d=getDraft();d.endedEarly=early;d.finishedAllStages=d.mode!=='mock'||d.session.stage===3;if(inkPaths.length)d.ink=inkPaths;const r=createRecord(currentPaper,d);S.history.unshift(r);delete S.drafts[draftStoreKey(currentPaper,d.mode)];persist();$('#dialog').open&&$('#dialog').close();ui.special=null;navigate('result/'+r.id);ui.v2.finishing=false;toast(reason==='time'?'时间结束，答卷已保存':'答卷已保存，可以开始复盘');}
function advanceStage(){const d=getDraft();if(!d||d.mode!=='mock')return;if(d.session.stage===3){finishRun(false);return;}d.session.stage++;d.session.deadline=Date.now()+stageDuration(d.session.stage,currentPaper);ui.v2.showHint=false;ui.v2.showReference=false;ui.passage=0;ui.v2.readQ=46;stopAudio();persist();$('#dialog').open&&$('#dialog').close();render();}
function checkMockClock(){if(!mockActive())return;const d=getDraft();if(!d?.session)return;let changed=false;while(Date.now()>=d.session.deadline){if(d.session.stage===3){finishRun(false,'time');return;}d.session.stage++;d.session.deadline+=stageDuration(d.session.stage,currentPaper);changed=true;}if(changed){persist();stopAudio();render();toast('阶段时间已结束，已进入'+STAGES[d.session.stage][1]);return;}const remaining=Math.max(0,Math.ceil((d.session.deadline-Date.now())/1000)),text=String(Math.floor(remaining/60)).padStart(2,'0')+':'+String(remaining%60).padStart(2,'0');const clock=$('#v2-mock-clock');if(clock){clock.textContent=text;clock.classList.toggle('urgent',remaining<120);}}
function phaseSubmitDialog(){const d=getDraft(),i=d.session.stage,id=STAGES[i][0],answered=id==='writing'||id==='translation'?wordCount(d[id])+'个英文词':Object.keys(d.answers).filter(n=>id==='listening'?Number(n)<=25:Number(n)>=26).length+'道客观题';confirmBox(i===3?'提交整份答卷':'结束'+STAGES[i][1]+'阶段',`当前阶段已作答 ${answered}。${i<3?'确认交卷后进入'+STAGES[i+1][1]+'阶段，无法返回修改。':'提交后可查看成绩、解析和复习建议。'}`,()=>advanceStage(),i===3?'确认提交':'交卷并继续');}
function allReviewItems(){return S.collections.flatMap(c=>c.items.map(item=>({item,collection:c})));}
function reviewKey(item){return paperKey(item.paper)+'-q'+item.qid;}
function getReviewMeta(item){const k=reviewKey(item);if(!S.reviewMeta[k])S.reviewMeta[k]={stage:'understand',dueAt:now(),fault:'',note:'',attempts:[],selfReported:!!item.mastered};return S.reviewMeta[k];}
function reviewUnits(){const unique=new Map();for(const u of allReviewItems()){const k=reviewKey(u.item);if(!unique.has(k))unique.set(k,{...u,key:k,meta:getReviewMeta(u.item)});}return [...unique.values()];}
function reviewDue(u){return u.meta.stage!=='stable'&&new Date(u.meta.dueAt).getTime()<=Date.now();}
const stageLabel=s=>({understand:'待理解',retest:'待重做',delay:'延后复测',stable:'已通过复测'}[s]||'待理解');
function taskSource(u){return paperTitle(u.item.paper)+' · 第'+u.item.qid+'题';}
function reviewPage(sub){if(sub==='session')return reviewSession();const units=reviewUnits(),due=units.filter(reviewDue),waiting=units.filter(u=>u.meta.stage==='delay'&&!reviewDue(u)),stable=units.filter(u=>u.meta.stage==='stable');let list=units;if(ui.v2.reviewFilter==='due')list=due;else if(ui.v2.reviewFilter==='waiting')list=waiting;else if(ui.v2.reviewFilter==='stable')list=stable;return `<section class="page compact">${pageTop('错题复习','按理解、独立重做和延后复测安排练习。',goLink(icon('book')+' 返回错题本','mistakes'))}<div class="review-dashboard">${[[due.length,'今天待复习','clock',''],[waiting.length,'等待延后复测','calendar','waiting'],[stable.length,'已通过复测','check','stable']].map(([num,t,i,c])=>`<div class="card review-stat ${c}"><div class="stat-icon">${icon(i)}</div><div><strong class="number">${num}</strong><div class="stat-title">${t}</div></div></div>`).join('')}</div><div class="review-overview-note">先理解原题，再无提示重做；第一次独立答对后，安排至少24小时后的同类新题复测。提前练习会记录，但不会提前判定通过。</div><div class="review-filterbar"><div class="segmented">${[['due','今天要复习'],['waiting','等待复测'],['all','全部任务'],['stable','已通过']].map(([id,t])=>`<button class="segment round ${ui.v2.reviewFilter===id?'active':''}" data-action="v2-review-filter" data-filter="${id}">${t}</button>`).join('')}</div>${btn('开始今日复习 '+icon('arrow'),'v2-start-review',due.length?'':'disabled','primary')}</div>${list.length?`<div class="review-list">${list.map(u=>`<article class="card review-task"><div><div class="row wrap"><span class="review-stage-badge ${u.meta.stage}">${stageLabel(u.meta.stage)}</span>${u.meta.fault?`<span class="badge">${esc(u.meta.fault)}</span>`:''}</div><h3>${esc(qInfo(u.item.qid,u.item.paper).stem)}</h3><p class="task-source">${taskSource(u)} · ${u.meta.stage==='stable'?'已完成延后新题验证':reviewDue(u)?'现在可以复习':'下次复测 '+date(u.meta.dueAt)}</p></div><div class="task-actions">${btn('错因与备注','v2-review-settings',`data-key="${u.key}"`,'tiny')}${btn(u.meta.stage==='understand'?'开始理解':u.meta.stage==='stable'?'再练一次':reviewDue(u)?'开始复习':'提前练习','v2-review-one',`data-key="${u.key}"`,'tiny primary')}</div></article>`).join('')}</div>`:empty(ui.v2.reviewFilter==='due'?'今天的队列已清空':'这里暂时没有任务',units.length?'可以查看等待复测的任务，或继续新的练习。':'完成答卷后，在成绩页整理已答错题；也可以从解析页手动收藏。',`<div class="queue-empty-actions">${goLink('去做练习','subjects','btn primary')}${goLink('查看错题本','mistakes')}</div>`)}</section>`;}
const v1Mistakes=mistakes;
mistakes=function(){let html=v1Mistakes();const units=reviewUnits(),due=units.filter(reviewDue).length,insert=`<div class="learning-panel card"><div><h2>${due?'今天有 '+due+' 道题值得回顾':'让错题进入复习流程'}</h2><p>收藏只是起点；理解、重做和延后复测会分别记录。</p></div>${goLink('打开复习任务 '+icon('arrow'),'review','btn primary')}</div>`;return html.replace('<div class="resource-toolbar">',insert+'<div class="resource-toolbar">');};
const v1CollectionPage=collectionPage;
collectionPage=function(id){const html=v1CollectionPage(id);return html.replace(/data-action="master-mistake"/g,'data-action="v2-self-report"').replace(/标记掌握/g,'我已理解').replace(/✓ 已掌握/g,'自报已理解').replace('</section>',`<div class="review-cta"><div><h3>用一次独立作答，检验理解</h3><p>“我已理解”是你的自我判断，延后复测会保留独立的通过状态。</p></div>${goLink('去复习任务','review','btn primary')}</div></section>`);};
function collectRecordMistakes(r){let c=S.collections.find(c=>c.id==='review');if(!c){c={id:'review',name:'待复习',description:'需要复习的错题',type:'通用错题',items:[]};S.collections.unshift(c);}let added=0;for(let qid=1;qid<=55;qid++){if(r.answers[qid]===undefined||r.answers[qid]===''||isCorrect(qid,r.answers,r.paper))continue;let item=c.items.find(i=>i.qid===qid&&paperKey(i.paper)===r.paperKey);if(!item){item={id:uid(),qid,recordId:r.id,paper:r.paper,answer:r.answers[qid],mastered:false,at:now()};c.items.push(item);added++;}else{item.recordId=r.id;item.answer=r.answers[qid];}getReviewMeta(item);}c.updated=now();persist();return added;}
const v1Result=result;
result=function(r){let html=v1Result(r);if(!r)return html;const wrong=Array.from({length:55},(_,i)=>i+1).filter(id=>r.answers[id]!==undefined&&r.answers[id]!==''&&!isCorrect(id,r.answers,r.paper)).length;const tags=`<div class="session-metadata"><span class="mode-badge ${r.mode==='mock'?'mock':''}">${recordModeLabel(r)}</span><span class="badge">${r.attempt>1?'同卷第'+r.attempt+'次':'首次作答'}</span><span class="badge">${r.assisted?'使用过辅助':'无辅助记录'}</span><span class="badge">${r.complete?'完整作答':r.endedEarly?'提前结束':'未完整作答'}</span></div>`;html=html.replace('<div class="result-wrap">','<div class="result-wrap">'+tags);if(r.scope&&r.scope!=='all')html=html.replace('练习参考分 / 710','专项练习参考分');return html.replace('<p class="result-explain">',`<div class="review-cta"><div><h3>${wrong?'这次有 '+wrong+' 道已答错题可复盘':'继续检查理解与表达'}</h3><p>${wrong?'把已答错题放入复习队列，未作答题不会自动加入。':'可以查看解析、保存自己的原文证据，或开始新的练习。'}</p></div>${wrong?btn('整理错题并安排复习','v2-collect-record',`data-id="${r.id}"`,'primary'):goLink('查看复习任务','review','btn primary')}</div><p class="result-explain">`);};
function evidenceOwner(review=false,record=null){return review?record:getDraft();}
function currentReadingQuestion(){const start=ui.passage?51:46;ui.v2.readQ=Math.max(start,Math.min(start+4,Number(ui.v2.readQ)||start));return ui.v2.readQ;}
function markedParagraph(text,pIndex,evidence,reference){const spans=[];for(const ev of evidence||[]){if(ev.paragraph!==pIndex)continue;let start=Number(ev.start);if(!Number.isInteger(start)||text.slice(start,start+ev.quote.length)!==ev.quote)start=text.indexOf(ev.quote);if(start>=0)spans.push({start,end:start+ev.quote.length,kind:'evidence'});}if(reference){const start=text.indexOf(reference);if(start>=0)spans.push({start,end:start+reference.length,kind:'reference'});}if(!spans.length)return esc(text);const bounds=[...new Set([0,text.length,...spans.flatMap(s=>[s.start,s.end])])].sort((a,b)=>a-b);return bounds.slice(0,-1).map((start,i)=>{const end=bounds[i+1],ref=spans.find(s=>s.kind==='reference'&&s.start<=start&&s.end>=end),mine=spans.find(s=>s.kind==='evidence'&&s.start<=start&&s.end>=end);return ref||mine?`<mark class="${ref?'reference-mark':'evidence-mark'}">${esc(text.slice(start,end))}</mark>`:esc(text.slice(start,end));}).join('');}
function evidenceList(owner,qid){return owner?.evidence?.[qid]||[];}
function selectionToolbar(){const ev=ui.v2.selectedEvidence;return ev?`<div class="selection-bar"><span class="selection-text">已选：${esc(ev.quote.slice(0,110))}</span>${btn('保存为第'+currentReadingQuestion()+'题依据','v2-save-evidence','','tiny')}${btn('取消','v2-clear-selection','','tiny soft')}</div>`:'';}
const READING_HINTS={46:'先回到第一段。判断作者描述的是社会重视什么，再比较选项是否增加了原文没有的信息。',47:'关注“过分关注外表”之后产生了什么后果，找出原因与结果。',48:'查看作者如何评价外在美，留意同时包含两面意思的表达。',49:'定位 spiritual connection 附近，判断作者强调的是外貌还是内在交流。',50:'回到文章结尾，区分“所有人都欣赏我们”和“遇到欣赏真实自我的人”。',51:'题目询问获取信息的变化，先定位文章开头。',52:'寻找理解新观点需要做什么，注意 what they already know。',53:'先看例子前面的观点，再判断这个例子用来说明什么。',54:'比较立即给答案与按需给提示两种做法，确定作者支持哪一种。',55:'定位文章最后一段，区分活动数量与实际能力。'};
const v1ReadingSection=readingSection;
readingSection=function(review,record){const view=ui.v2.readingView,p=paperBank().passages[ui.passage],qid=currentReadingQuestion(),owner=evidenceOwner(review,record),mine=evidenceList(owner,qid),q=qInfo(qid),mock=!review&&mockActive();ui.v2.readingReview=!!review;ui.v2.readingRecord=record?.id||null;const reference=review&&ui.v2.showReference?q.evidence:null;const workspace=`<div class="workspace-toolbar"><span class="workspace-title">Section C · 仔细阅读</span><span class="passage-tabs">${[0,1].map(i=>`<button class="${ui.passage===i?'active':''}" data-action="passage" data-passage="${i}">Passage ${i?'Two':'One'}</button>`).join('')}</span>${mock?'':btn(icon('translate')+(ui.v2.showTranslation?' 隐藏译文':' 显示译文'),'v2-translation','','tiny')}</div><div id="selection-slot">${mock?'':selectionToolbar()}</div><div class="split-reading"><div class="reading-left reading-passage" id="reading-left"><div class="small muted" style="margin-bottom:18px">${isNewCet6(currentPaper)||ui.passage?'原创示例文章':'录屏材料节选'} · 正文独立滚动</div>${p.paragraphs.map((text,i)=>`<section class="workspace-paragraph" data-paragraph="${i}"><div class="paragraph-tools"><span>第${i+1}段</span>${mock||record?.sample?'':`<button data-action="v2-mark-paragraph" data-paragraph="${i}">标记本段为依据</button>`}</div><p>${markedParagraph(text,i,mine,reference)}</p></section>`).join('')}${!mock&&ui.v2.showTranslation?`<div class="reading-translation workspace-translation">${p.translation}</div>`:''}</div><div class="reading-right" id="reading-right"><div class="workspace-question-nav">${Array.from({length:5},(_,i)=>46+ui.passage*5+i).map(id=>`<button class="${id===qid?'active':''} ${owner.answers[id]!==undefined?'answered':''}" data-action="v2-reading-question" data-qid="${id}">${id}</button>`).join('')}<span class="small muted" style="margin-left:auto">${qid-(ui.passage?50:45)} / 5</span></div>${choiceQuestion(qid,review,record)}<div class="split-question-footer">${btn(icon('back')+' 上一题','v2-reading-step',`data-step="-1" ${qid===46?'disabled':''}`,'tiny')}${!review&&!mock?btn('给我一个提示','v2-reading-hint','','tiny blue'):review?btn(ui.v2.showReference?'隐藏参考依据':'显示参考依据','v2-reference','','tiny green'):''}${btn('下一题 '+icon('arrow'),'v2-reading-step',`data-step="1" ${qid===55?'disabled':''}`,'tiny')}</div>${!review&&ui.v2.showHint&&!mock?`<div class="hint-box">提示：${esc(q.hint||READING_HINTS[qid])}<div class="small muted">这次提示已计入辅助使用记录。</div></div>`:''}${mock?'':`<div class="evidence-area"><h4>${icon('pin')} ${record?.sample?'示例参考依据':'我的原文依据'+(review?' · 作答时保存的片段':'')}</h4>${mine.length?mine.map((ev,i)=>`<div class="evidence-quote">${btn(icon('close'),'v2-remove-evidence',`data-index="${i}" aria-label="移除第 ${i+1} 处依据"`,'tiny soft remove-evidence')}${esc(ev.quote)}<div class="evidence-caption">第${ev.paragraph+1}段${ev.phase==='analysis'?' · 解析后补记':''}</div></div>`).join(''):`<div class="evidence-empty">${record?.sample?'点击“显示参考依据”查看对应原句。':'可在左侧选中原文，再点击“保存为依据”；手机上也可直接标记整段。'}</div>`}${review&&ui.v2.showReference?`<div class="evidence-comparison"><strong>参考依据：</strong>${esc(q.evidence)}<br>${record?.sample?'':mine.some(ev=>ev.quote.includes(q.evidence)||q.evidence.includes(ev.quote))?'你标记的片段与参考依据有直接重合。':'请对照自己的标记与解析，检查它是否支持题目中的判断。'}这不是自动语义评分。</div>`:''}</div>`}</div></div><div class="workspace-instructions">${mock?'限时模考不显示提示、译文与参考依据。':record?.sample?'绿色标记为示例答案的原文依据。':'黄色为你的证据，绿色为解析中的参考依据。标注可选，不影响提交。'}</div>`;return `<section class="exam-section" id="reading"><div class="section-bar"><span><span class="section-index">Ⅱ</span>阅读理解</span><span class="small">阅读工作台</span></div><div class="exam-section-body"><div class="workspace-tabs">${[['careful','仔细阅读 · 分屏'],['fill','选词填空'],['matching','段落匹配']].map(([id,t])=>`<button class="${view===id?'active':''}" data-action="v2-reading-view" data-view="${id}">${t}</button>`).join('')}</div>${view==='fill'?fillSection(review,record):view==='matching'?matchingSection(review,record):workspace}</div></section>`;};
function saveEvidence(ev){const review=route.startsWith('analysis/'),owner=review?getRecord(route.split('/')[1]):currentRun();if(!owner||mockActive())return;if(owner.sample)return toast('可在自由训练中保存自己的原文依据');const qid=currentReadingQuestion();owner.evidence=owner.evidence||{};const list=owner.evidence[qid]||(owner.evidence[qid]=[]);if(list.some(x=>x.paragraph===ev.paragraph&&x.quote===ev.quote))return toast('这个片段已保存');if(list.length>=4)return toast('每题最多保留4处关键依据，请先移除不需要的片段');list.push({...ev,phase:review?'analysis':'answer',at:now()});ui.v2.selectedEvidence=null;window.getSelection()?.removeAllRanges();persist();render(true);toast('已保存到第'+qid+'题');}
const v1JumpQuestion=jumpQuestion;
jumpQuestion=function(id){id=Number(id);const needed=id<=25?'listening':'reading',d=currentRun();if(mockActive()&&STAGES[d.session.stage][0]!==needed)return toast('模考中只能查看当前阶段');if(d&&d.mode!=='mock'&&d.scope!=='all'&&d.scope!==needed)d.scope=needed;if(id>=26){ui.v2.readingView=id<=35?'fill':id<=45?'matching':'careful';if(id>=46){ui.passage=id>=51?1:0;ui.v2.readQ=id;ui.v2.showHint=false;ui.v2.showReference=false;}else if(id<=35)ui.fillActive=id;else ui.matchActive=id;render(true);$('#reading')?.scrollIntoView({behavior:'smooth',block:'start'});return;}if(d&&d.scope==='listening'&&!$('#q-'+id))render(true);v1JumpQuestion(id);};
const TRANSFER={
listening:[{id:'listen-costs',context:'The student said: “The rent looks low, but I also need to pay for transport and electricity.”',stem:'What should the student consider?',options:['Only the advertised rent.','All the costs of living there.','The distance to her hometown.','The number of her classmates.'],answer:1,explanation:'transport 和 electricity 与 rent 一起构成总费用。这里检验的是对费用列举的概括。'},{id:'listen-decision',context:'The speaker said: “I have not made up my mind. I need to look at both the benefits and the drawbacks.”',stem:'What does the speaker plan to do?',options:['Accept the offer immediately.','Ask someone to decide for him.','Weigh the advantages and disadvantages.','Stop thinking about the offer.'],answer:2,explanation:'benefits and drawbacks 与 advantages and disadvantages 是同义表达。'}],
fill:[{id:'fill-adapt',context:'Moving to a new city can be difficult, but most students gradually ____ to their new surroundings.',stem:'Which word best completes the sentence?',options:['adapt','organ','visual','remaining'],answer:0,explanation:'句子需要谓语动词，adapt to 表示适应某种环境。'},{id:'fill-retain',context:'Explaining a new idea in your own words may help you ____ the information for longer.',stem:'Which word best completes the sentence?',options:['undergo','retain','particularly','responsible'],answer:1,explanation:'retain the information 表示保留、记住信息，符合句意。'}],
matching:[{id:'match-services',context:'A: The library extended its opening hours.\nB: Volunteers take turns watering the community garden.\nC: Residents can reach clinics and shops within a short walk.',stem:'Which paragraph describes convenient access to everyday services?',options:['Paragraph A','Paragraph B','Paragraph C'],answer:2,explanation:'everyday services 对应 clinics and shops，convenient access 对应 within a short walk。'},{id:'match-cause',context:'A: A minor slowdown makes the following cars brake harder, spreading the effect backwards.\nB: New sensors can monitor the distances in front and behind a vehicle.\nC: The scheme may save fuel and travel time.',stem:'Which paragraph explains how a traffic jam can develop?',options:['Paragraph A','Paragraph B','Paragraph C'],answer:0,explanation:'A 描写减速影响如何向后传播，解释了拥堵形成的过程。'}],
reading:[{id:'read-paraphrase',context:'The community centre allows local people to use essential services within a short walk of their homes.',stem:'Which statement accurately expresses the information?',options:['Residents can conveniently access basic services.','All public services are available at home.','Residents no longer need transport for any purpose.','The centre provides only medical services.'],answer:0,explanation:'within a short walk 对应 conveniently access；原文没有 all、no longer 或 only 这些限制。'},{id:'read-inference',context:'Digital tools can make information easier to find. However, whether learners understand it depends on what they do with that information.',stem:'Which view is supported by the passage?',options:['Access to information guarantees understanding.','All digital tools prevent independent thinking.','Understanding requires more than obtaining information.','Printed materials are always better than digital ones.'],answer:2,explanation:'转折强调获取信息不自动等于理解。A 把条件扩大为保证，B、D 缺乏原文依据。'}]
};
function challengeFor(u) {
  const paper = u.item.paper;
  const q = qInfo(u.item.qid,paper);
  if (['delay','stable'].includes(u.meta.stage)) {
    const options = TRANSFER[q.type]||TRANSFER.reading;
    return {...options[u.meta.attempts.filter(a=>a.phase==='transfer').length%options.length],transfer:true,kind:q.type};
  }
  const bank = paperBank(paper);
  const id = Number(u.item.qid);
  const context = q.type==='reading'?bank.passages[id>=51?1:0].paragraphs.join('\n\n')
    : q.type==='fill'?bank.fillText.replace(/\{\{(\d+)\}\}/g,(_,n)=>Number(n)===id?'____':bank.fillAnswers[n])
    : q.type==='matching'?bank.matchParagraphs.map(([letter,t])=>letter+': '+t).join('\n')
    : q.evidence||'';
  return {id:'original-'+id,stem:q.stem,options:q.options||null,answer:q.answer,kind:q.type,context,
    explanation:q.explanation||'将题目信息与原文段落对应，正确段落为 '+q.answer+'。',transfer:false};
}
function startReview(keys){S.activeReview={keys,index:0,started:now(),results:[],checked:false,showAnswer:false,answer:'',challenge:null};persist();navigate('review/session');render();}
function activeReviewUnit(){const run=S.activeReview;if(!run)return null;return reviewUnits().find(u=>u.key===run.keys[run.index]);}
function reviewSession(){const run=S.activeReview;if(!run)return `<section class="page compact">${empty('还没有开始复习','先从复习任务中选择一道题，或开始今日队列。',goLink('返回复习任务','review','btn primary'))}</section>`;if(run.index>=run.keys.length){const checked=run.results.filter(x=>x.correct).length,waiting=reviewUnits().filter(u=>u.meta.stage==='delay').length;return `<section class="page compact"><div class="card review-summary"><div class="completion-icon">${icon('check')}</div><h2>这一轮复习已完成</h2><p>本轮完成${run.results.length}次检查，其中${checked}次独立答对。第一次重做正确的题会等待延后复测，理解状态与通过状态分别保留。</p><div class="review-milestones"><div><strong>${run.results.length}</strong><span>本轮检查</span></div><div><strong>${waiting}</strong><span>等待复测</span></div><div><strong>${reviewUnits().filter(u=>u.meta.stage==='stable').length}</strong><span>已通过复测</span></div></div><div class="queue-empty-actions">${goLink('返回任务列表','review','btn primary')}${goLink('继续新的练习','subjects')}</div></div></section>`;}
const u=activeReviewUnit();if(!u){run.index++;return reviewSession();}const m=u.meta,q=qInfo(u.item.qid,u.item.paper);if(!run.challenge)run.challenge=challengeFor(u);const ch=run.challenge,understand=m.stage==='understand'&&!run.checked;return `<section class="page compact"><div class="review-session">${pageTop('认真处理这一道题',`${run.index+1} / ${run.keys.length} · ${taskSource(u)}`,goLink('退出本轮，保留进度','review'))}<div class="progress"><span style="width:${run.index/run.keys.length*100}%"></span></div><div class="card review-session-card"><div class="review-stepper"><span class="${m.stage==='understand'?'current':'complete'}">1 理解依据</span><span class="${m.stage==='retest'?'current':['delay','stable'].includes(m.stage)?'complete':''}">2 独立重做</span><span class="${['delay','stable'].includes(m.stage)?'current':''}">3 延后新题复测</span></div><div class="row between wrap"><span class="review-stage-badge ${m.stage}">${stageLabel(m.stage)}</span><span class="small muted">${ch.transfer?'同类新题 · 原创迁移示例':'原题检查'}</span></div><h2 style="font-size:20px;line-height:1.7">${esc(ch.stem)}</h2>${ch.kind==='listening'&&!understand?`<div class="review-question-source">${btn(icon('play')+' 播放复习片段','v2-review-audio',`data-text="${esc(ch.context)}"`,'tiny')}<p class="audio-caption">浏览器合成语音示例；作答前不显示原文。</p></div>`:ch.context?`<div class="review-question-source" style="white-space:pre-line">${esc(ch.context)}</div>`:''}${understand?deyanReviewEvidence(u):''}${understand?`<p class="small muted">原先选择：${esc(typeof u.item.answer==='number'?'ABCD'[u.item.answer]:u.item.answer||'未记录')}。先回忆自己的判断，再查看依据。</p>${run.showAnswer?`<div class="reference"><h3>正确答案：${esc(typeof q.answer==='number'?'ABCD'[q.answer]:q.answer)}</h3><p>${esc(ch.explanation)}</p></div>`:btn('查看解析与正确答案','v2-understand-answer','','soft')}<div class="spacer"></div><label class="small muted">你认为主要卡在哪里？（可选）</label><div class="fault-tags" style="margin-top:9px">${FAULTS.map(t=>`<button class="fault-tag ${m.fault===t?'selected':''}" data-action="v2-fault-tag" data-fault="${t}">${t}</button>`).join('')}</div><div class="spacer"></div><textarea class="review-self-note" data-review-note="${u.key}" placeholder="写一句自己的理解，例如：原文用了什么表达，我忽略了什么？">${esc(m.note)}</textarea><div class="review-session-bottom"><span class="review-state-note">确认理解后，进入一次不显示答案的重做。</span>${btn('我已理解，开始重做','v2-understood',run.showAnswer?'':'disabled','primary')}</div>`:!run.checked?`<form data-form="v2-review-check">${ch.options?`<div class="question-options">${ch.options.map((o,i)=>`<label class="option"><input type="radio" name="answer" value="${i}" ${String(run.answer)===String(i)?'checked':''} required><span>${'ABCD'[i]}. ${esc(o)}</span></label>`).join('')}</div>`:`<label class="form-field"><span>写出单词或对应段落字母</span><input name="answer" required value="${esc(run.answer)}" autocomplete="off"></label>`}<div class="review-state-note">${ch.transfer&&!reviewDue(u)?'这次是提前练习；无论结果如何，都不会提前完成延后复测。':'请在不查看答案的情况下独立完成。'}</div><div class="review-session-bottom"><span class="small muted">${m.fault?'此前错因：'+esc(m.fault):'可在任务列表补充错因'}</span><button class="btn primary" type="submit">检查这次作答</button></div></form>`:`<div class="${run.feedback.correct?'review-feedback-good':'review-feedback-bad'}"><h3>${esc(run.feedback.title)}</h3><div>${esc(run.feedback.text)}</div><p>${esc(ch.explanation)}</p></div><div class="review-session-bottom"><span class="small muted">${m.stage==='delay'?'下次复测：'+date(m.dueAt):stageLabel(m.stage)}</span>${btn(run.index+1<run.keys.length?'下一道任务':'完成本轮','v2-next-review','','primary')}</div>`}</div></div></section>`;}
function checkReview(answer){const run=S.activeReview,u=activeReviewUnit();if(!run||!u||run.checked)return;const ch=run.challenge,m=u.meta,wasDue=reviewDue(u),correct=String(answer).trim().toLowerCase()===String(ch.answer).trim().toLowerCase();m.attempts.push({phase:ch.transfer?'transfer':'original',answer,correct,at:now(),wasDue});let title,text;if(!correct){m.stage='understand';m.dueAt=now();u.item.mastered=false;title='再看一次判断依据';text='本次尚未通过，已放回待理解队列。正确答案：'+(typeof ch.answer==='number'?'ABCD'[ch.answer]:ch.answer)+'。';}else if(!ch.transfer){m.stage='delay';m.dueAt=new Date(Date.now()+24*60*60*1000).toISOString();m.independentAt=now();u.item.mastered=false;title='这次已经能独立完成';text='已安排至少24小时后的同类新题复测。此时记录为“延后复测”，还不会直接标记掌握。';}else if(wasDue&&m.stage==='delay'){m.stage='stable';m.verifiedAt=now();u.item.mastered=true;title='已通过延后新题复测';text='你在到期后独立完成了另一道同类题。这个结果与自报理解、原题重做分别记录。';}else{title=m.stage==='stable'?'再次练习已答对':'提前练习已答对';text=m.stage==='stable'?'这次练习结果已保留，延后复测的通过记录仍然保留。':'这次结果已保留。原定延后复测时间不变，提前练习不会提前完成验证。';}run.checked=true;run.feedback={correct,title,text};run.results.push({key:u.key,correct,phase:ch.transfer?'transfer':'original',at:now()});persist();render(true);}
function reviewSettings(key){const u=reviewUnits().find(u=>u.key===key);if(!u)return;modal('错因与复习备注',`<form data-form="v2-review-settings"><input hidden name="key" value="${key}"><p class="small muted">${taskSource(u)}</p><label class="form-field"><span>你认为主要原因是什么？</span><select name="fault"><option value="">暂不确定</option>${FAULTS.map(t=>`<option ${u.meta.fault===t?'selected':''}>${t}</option>`).join('')}</select></label><label class="form-field"><span>给下次复习留一句话</span><textarea name="note" maxlength="1000">${esc(u.meta.note)}</textarea></label><p class="small muted">错因由你确认，系统不会仅凭选错答案推断你的能力。</p><div class="dialog-actions"><button class="btn primary" type="submit">保存备注</button></div></form>`);}
const v1History=historyPage;
historyPage=function(){const all=S.history.filter(r=>r.paper.exam===ui.exam);let rows=all;if(ui.v2.recordFilter==='mock')rows=rows.filter(r=>r.mode==='mock');if(ui.v2.recordFilter==='training')rows=rows.filter(r=>r.mode!=='mock');if(ui.v2.recordFilter==='first')rows=rows.filter(r=>r.attempt===1);if(ui.v2.recordFilter==='guided')rows=rows.filter(r=>r.assisted);const trend=ui.v2.cleanTrend?rows.filter(r=>r.mode==='mock'&&r.complete&&!r.assisted&&r.attempt===1&&!r.legacy):rows;const vals=trend.map(r=>r.total),max=vals.length?Math.max(...vals):null,latest=trend[0],avg=vals.length?vals.reduce((n,v)=>n+v,0)/vals.length:null;return `<section class="page">${pageTop(examName(ui.exam)+'学习记录','区分练习方式与辅助使用，避免把不同作答条件混在一起。',goLink('返回科目','subjects'))}<div class="history-mode-filters">${[['all','全部记录'],['mock','限时模考'],['training','自由与专项训练'],['first','首次作答'],['guided','使用过辅助']].map(([id,t])=>`<button class="segment round ${ui.v2.recordFilter===id?'active':''}" data-action="v2-record-filter" data-filter="${id}">${t}</button>`).join('')}</div><div class="card history-card"><div class="row between wrap"><h2 style="font-size:20px">成绩趋势</h2><div class="segmented">${['bar','line'].map(t=>`<button class="segment ${ui.chart===t?'active':''}" data-action="chart-mode" data-mode="${t}">${t==='bar'?'柱状图':'折线图'}</button>`).join('')}</div></div><label class="trend-settings"><input type="checkbox" id="v2-clean-trend" ${ui.v2.cleanTrend?'checked':''}>趋势仅统计：完整、无辅助的首次模考</label><p class="small muted">${ui.v2.cleanTrend?'下方记录表保留所有符合当前筛选条件的记录；不完整、重复或训练答卷不进入这张趋势图。':'当前趋势包含所选分类中的全部记录，请结合每次作答条件理解分数。'}</p><div class="chart-wrap">${historyChart(trend)}</div><div class="stats-row">${[['最高参考分',max],['最新参考分',latest?.total??null],['平均参考分',avg]].map(([t,v])=>`<div class="stat-box"><span class="small muted">${t}</span><div class="value">${v===null?'—':fmt(v)}</div><small>${trend.length} 次符合条件的记录</small></div>`).join('')}</div><h3 style="font-size:17px">练习记录 · ${rows.length}次</h3>${rows.length?`<div class="table-scroll"><table><thead><tr><th>试卷与作答条件</th><th>提交时间</th><th>听力</th><th>阅读</th><th>写作</th><th>翻译</th><th>总分</th><th>操作</th></tr></thead><tbody>${rows.map(r=>`<tr><td>${paperTitle(r.paper)}<div class="history-metadata"><span class="history-meta-badge">${recordModeLabel(r)}</span><span class="history-meta-badge">${r.legacy?'旧版记录':r.attempt>1?'同卷第'+r.attempt+'次':'首次作答'}</span><span class="history-meta-badge">${r.assisted?'使用过辅助':'无辅助记录'}</span><span class="history-meta-badge">${r.complete?'完整':'未完整'}</span></div></td><td>${date(r.at)}</td><td>${fmt(r.listening)}</td><td>${fmt(r.reading)}</td><td>${r.writingScore===null?'待评':fmt(r.writingScore)}</td><td>${r.translationScore===null?'待评':fmt(r.translationScore)}</td><td><b>${fmt(r.total)}</b></td><td>${goLink('详情','result/'+r.id,'btn tiny')} ${btn(icon('trash'),'delete-record',`data-id="${r.id}"`,'tiny danger')}</td></tr>`).join('')}</tbody></table></div>`:empty('暂无符合条件的记录','可以切换筛选条件，或先完成一次练习。',goLink('开始练习','papers/'+ui.exam,'btn primary'))}<p class="subtle-note">所有分数仍基于本地示例题库与演示反馈，不代表正式考试成绩。</p></div></section>`;};
const v1Subjects=subjects;
subjects=function(){const html=v1Subjects(),due=reviewUnits().filter(reviewDue).length;return html.replace('<div class="subject-tabs"',`<div class="learning-panel card"><div><h2>${due?'今天有 '+due+' 道题等待复习':'从一次有重点的练习开始'}</h2><p>${due?'先处理上次留下的问题，再继续新的内容。':'自由训练支持查词与标注，模考会单独记录作答条件。'}</p></div>${due?goLink('开始今日复习','review','btn primary'):btn('体验阅读工作台','v2-quick-reading','','primary')}</div><div class="subject-tabs"`);};
const v1Render=render;
render=function(preserveScroll=false){const left=$('#reading-left');if(left)ui.v2.leftScroll[ui.passage]=left.scrollTop;const raw=decodeURIComponent(location.hash.replace(/^#\/?/,'')||'home').split('/');activeMode=raw[0]==='exam'&&raw[5]==='mock'?'mock':'training';if(raw[0]==='exam'){currentPaper=paperFromRoute(raw);ensureDraft(currentPaper);}v1Render(preserveScroll);const newLeft=$('#reading-left');if(newLeft)newLeft.scrollTop=ui.v2.leftScroll[ui.passage]||0;if(raw[0]==='review')document.title='复习任务 | 得言';if(mockActive()){clearInterval(clockTimer);clockTimer=setInterval(checkMockClock,1000);checkMockClock();}const badge=$('.replica-label');if(badge)badge.innerHTML='交互设计版 <span>·</span> 本地演示';};
const v1About=about;
about=function(){v1About();const body=$('#dialog .dialog-body');body.insertAdjacentHTML('afterbegin','<div class="mode-help-log"><strong>第二版新增：</strong>模式选择与分阶段模考、阅读分屏与证据对照、错因与复习队列、延后新题复测、作答条件记录。24小时为本原型的演示排程规则，不是经过个体校准的记忆模型。</div>');};
const STOP_ACTIONS=new Set(['start-exam','confirm-submit','submit-exam','passage','retry-mistake']);
document.addEventListener('click',e=>{const el=e.target.closest('[data-action]');if(!el)return;const a=el.dataset.action,d=el.dataset;if(mockActive()&&['toggle-transcript','toggle-reading-translation','input-mode','read-sentence','speak-word'].includes(a)){e.preventDefault();e.stopImmediatePropagation();toast('模考中不提供这项辅助，请交卷后查看');return;}if(!a.startsWith('v2-')&&!STOP_ACTIONS.has(a)&&!(a==='submit-exam'&&mockActive())&&!(a==='start-special'&&!ui.exam.startsWith('english'))&&!(a==='jump-section'&&mockActive())){if(a==='toggle-transcript'&&!$('#transcript-'+d.group)?.hidden){}else if(a==='toggle-transcript')usedHelp('transcript');if(a==='toggle-reading-translation')usedHelp('translation');return;}e.preventDefault();e.stopImmediatePropagation();switch(a){
case'start-exam':ui.v2.pendingPaper=currentSamplePaper(ui.exam);ui.v2.pickMode='training';ui.v2.pickFocus=S.drafts[paperKey(ui.v2.pendingPaper)]?.scope||'all';modePicker();break;
case'v2-pick-mode':ui.v2.pickMode=d.mode;modePicker();$(`[data-action="v2-pick-mode"][data-mode="${d.mode}"]`)?.focus();break;
case'v2-pick-focus':ui.v2.pickFocus=d.focus;modePicker();$(`[data-action="v2-pick-focus"][data-focus="${d.focus}"]`)?.focus();break;
case'v2-begin':beginRun();break;case'v2-restart-mode':confirmBox('重新开始这次'+(ui.v2.pickMode==='mock'?'模考':'训练'),'将清除此模式下当前试卷的草稿。其他模式和历史记录保留。',()=>beginRun(true),'重新开始');break;
case'v2-quick-reading':ui.exam='cet4';ui.v2.pendingPaper={exam:'cet4',year:2025,month:6,set:1};ui.v2.pickMode='training';ui.v2.pickFocus='reading';beginRun();break;
case'start-special':ui.v2.pendingPaper=currentSamplePaper(ui.exam);ui.v2.pickMode='training';ui.v2.pickFocus=d.part;beginRun();break;
case'v2-practice-focus':getDraft().scope=d.focus;persist();render(true);break;
case'submit-exam':if(mockActive())phaseSubmitDialog();else trainingSubmitDialog();break;case'v2-next-stage':phaseSubmitDialog();break;
case'confirm-submit':if(mockActive())advanceStage();else finishRun(false);break;
case'v2-end-early':confirmBox('提前结束本次模考','将保存已完成的内容，并标记为“提前结束”。它不会进入完整首次模考的趋势统计。',()=>finishRun(true),'保存并结束');break;
case'jump-section':if(STAGES[getDraft().session.stage][0]===d.section)$('#'+d.section)?.scrollIntoView({block:'start'});else toast('模考中只能查看当前阶段');break;
case'passage':ui.passage=Number(d.passage);ui.v2.readQ=ui.passage?51:46;ui.v2.showHint=false;ui.v2.showReference=false;ui.v2.selectedEvidence=null;render(true);break;
case'v2-reading-view':ui.v2.readingView=d.view;ui.v2.selectedEvidence=null;render(true);break;
case'v2-reading-question':ui.v2.readQ=Number(d.qid);ui.passage=ui.v2.readQ>=51?1:0;ui.v2.showHint=false;ui.v2.showReference=false;ui.v2.selectedEvidence=null;render(true);break;
case'v2-reading-step':ui.v2.readQ=Math.max(46,Math.min(55,currentReadingQuestion()+Number(d.step)));ui.passage=ui.v2.readQ>=51?1:0;ui.v2.showHint=false;ui.v2.showReference=false;ui.v2.selectedEvidence=null;render(true);break;
case'v2-translation':ui.v2.showTranslation=!ui.v2.showTranslation;if(ui.v2.showTranslation)usedHelp('translation');render(true);break;
case'v2-reading-hint':if(mockActive())return;ui.v2.showHint=!ui.v2.showHint;if(ui.v2.showHint)usedHelp('hints');render(true);break;
case'v2-reference':ui.v2.showReference=!ui.v2.showReference;render(true);break;
case'v2-mark-paragraph':{const i=Number(d.paragraph),text=paperBank().passages[ui.passage].paragraphs[i];saveEvidence({paragraph:i,quote:text.slice(0,500),start:0});break;}
case'v2-save-evidence':if(ui.v2.selectedEvidence)saveEvidence(ui.v2.selectedEvidence);break;
case'v2-clear-selection':ui.v2.selectedEvidence=null;window.getSelection()?.removeAllRanges();$('#selection-slot').innerHTML='';break;
case'v2-remove-evidence':{const owner=route.startsWith('analysis/')?getRecord(route.split('/')[1]):currentRun();owner?.evidence?.[currentReadingQuestion()]?.splice(Number(d.index),1);persist();render(true);break;}
case'v2-collect-record':{const r=getRecord(d.id);if(!r)return;const n=collectRecordMistakes(r);toast(n?'已安排 '+n+' 道错题':'已更新现有复习任务');navigate('review');break;}
case'v2-review-filter':ui.v2.reviewFilter=d.filter;render(true);break;
case'v2-start-review':startReview(reviewUnits().filter(reviewDue).map(u=>u.key));break;
case'v2-review-one':startReview([d.key]);break;
case'retry-mistake':{const item=S.collections.find(c=>c.id===d.collection)?.items.find(i=>i.id===d.item);if(item)startReview([reviewKey(item)]);break;}
case'v2-review-audio':{const paper=activeReviewUnit()?.item.paper;const index=paperBank(paper).listening.findIndex(q=>q.evidence===d.text);if(index>=0)playListeningLine(listeningClip(index,paper));else playSpeech(d.text,.9);break;}case'v2-review-settings':reviewSettings(d.key);break;
case'v2-understand-answer':S.activeReview.showAnswer=true;persist();render(true);break;
case'v2-understood':{const u=activeReviewUnit();if(!u)return;u.meta.stage='retest';u.meta.understoodAt=now();u.meta.dueAt=now();S.activeReview.showAnswer=false;S.activeReview.challenge=challengeFor(u);S.activeReview.answer='';persist();render(true);break;}
case'v2-fault-tag':{const u=activeReviewUnit();if(u){u.meta.fault=u.meta.fault===d.fault?'':d.fault;persist();render(true);}break;}
case'v2-next-review':{const run=S.activeReview;if(!run)return;run.index++;run.checked=false;run.showAnswer=false;run.answer='';run.challenge=null;run.feedback=null;persist();render();break;}
case'v2-self-report':{const item=S.collections.find(c=>c.id===d.collection)?.items.find(i=>i.id===d.item);if(!item)return;const m=getReviewMeta(item);m.selfReported=true;if(m.stage==='understand'){m.stage='retest';m.dueAt=now();}item.mastered=m.stage==='stable';persist();toast('已记录为自报理解，可进入独立重做');render(true);break;}
case'v2-record-filter':ui.v2.recordFilter=d.filter;render(true);break;
default:break;}
},true);
document.addEventListener('submit',e=>{const form=e.target;if(form.dataset.form==='v2-review-check'){e.preventDefault();e.stopImmediatePropagation();const f=new FormData(form);checkReview(f.get('answer'));}else if(form.dataset.form==='v2-review-settings'){e.preventDefault();e.stopImmediatePropagation();const f=Object.fromEntries(new FormData(form)),u=reviewUnits().find(u=>u.key===f.key);if(u){u.meta.fault=f.fault;u.meta.note=f.note.trim();persist();}$('#dialog').close();render(true);}else if(form.dataset.form==='mistake'){setTimeout(()=>{header();persist();},0);}},true);
document.addEventListener('input',e=>{if(e.target.dataset.reviewNote){const m=S.reviewMeta[e.target.dataset.reviewNote];if(m){m.note=e.target.value;scheduleSave();}}if(e.target.name==='answer'&&e.target.closest('form[data-form="v2-review-check"]')&&S.activeReview){S.activeReview.answer=e.target.value;scheduleSave();}},true);
document.addEventListener('change',e=>{if(e.target.id==='v2-clean-trend'){ui.v2.cleanTrend=e.target.checked;render(true);}if(e.target.dataset.question&&$('#reading-right')){$$('.workspace-question-nav button').forEach(b=>b.classList.toggle('answered',getDraft()?.answers[b.dataset.qid]!==undefined));}},false);
document.addEventListener('mouseup',e=>{if(mockActive()){e.stopImmediatePropagation();return;}const p=e.target.closest('#reading-left .workspace-paragraph p');if(!p||route.startsWith('analysis/sample-'))return;const sel=window.getSelection(),text=sel?.toString().trim();if(!text)return;if(/^[A-Za-z][A-Za-z'-]{1,35}$/.test(text))usedHelp('lookup');if(text.length<2||text.length>500||!sel.rangeCount)return;const range=sel.getRangeAt(0);if(!p.contains(range.startContainer)||!p.contains(range.endContainer))return;const before=range.cloneRange();before.selectNodeContents(p);before.setEnd(range.startContainer,range.startOffset);const paragraph=Number(p.closest('[data-paragraph]').dataset.paragraph),source=paperBank().passages[ui.passage].paragraphs[paragraph];let start=source.indexOf(text,before.toString().length-1);if(start<0)start=source.indexOf(text);if(start<0)return;ui.v2.selectedEvidence={quote:text,start,paragraph};$('#selection-slot').innerHTML=selectionToolbar();},true);

/* Second development batch: focused listening, revision, contextual expressions. */
function ensureV3State(){S.listeningPractice=S.listeningPractice||{};S.revisions=S.revisions||{};S.expressions=S.expressions||[];S.pgDrafts=S.pgDrafts||{};S.workbenchPrefs=S.workbenchPrefs||{listening:{},rate:.9,repeat:1};S.workbenchPrefs.listening=S.workbenchPrefs.listening||{};}
ensureV3State();
ui.v3={listenView:'intensive',listenId:1,listenRate:.9,listenRepeat:1,listenVisible:false,listenStatus:'idle',listenProgress:0,revisionTab:'second',compareLeft:'baseline',compareRight:'working',expressionFilter:'all',expressionSearch:''};
const LISTEN_FAULTS=['连读没听出','弱读没听出','词不认识','拼写不确定','句意没理解'];
ui.v3.listenRate=Number(S.workbenchPrefs.rate)||.9;ui.v3.listenRepeat=Number(S.workbenchPrefs.repeat)||1;
const v3StopAudio=stopAudio;
stopAudio=function(){const wasPlaying=ui.v3.listenStatus==='playing';ui.v3.listenStatus='idle';v3StopAudio();if(wasPlaying){$('.intensive-player')?.classList.remove('playing');if($('#v3-listen-status'))$('#v3-listen-status').textContent='播放已停止';}};
const plainTokens=text=>(String(text||'').toLowerCase().replace(/[’‘]/g,"'").match(/[a-z0-9]+(?:'[a-z]+)*/g)||[]);
function sequenceDiff(left,right){
  const n=left.length,m=right.length;if(n*m>1200000)return null;
  const row=m+1,dp=new Uint16Array((n+1)*row);
  for(let i=n-1;i>=0;i--)for(let j=m-1;j>=0;j--)dp[i*row+j]=left[i]===right[j]?1+dp[(i+1)*row+j+1]:Math.max(dp[(i+1)*row+j],dp[i*row+j+1]);
  let i=0,j=0;const changes=[];
  while(i<n||j<m){if(i<n&&j<m&&left[i]===right[j])changes.push({type:'same',text:left[i++],right:right[j++]});else if(j<m&&(i===n||dp[i*row+j+1]>dp[(i+1)*row+j]))changes.push({type:'add',text:right[j++]});else changes.push({type:'remove',text:left[i++]});}
  return changes;
}
function dictationComparison(expected,answer){
  const target=plainTokens(expected),actual=plainTokens(answer),diff=sequenceDiff(target,actual);
  const matching=diff?diff.filter(x=>x.type==='same').length:0;
  return {target,actual,diff,matching,ratio:target.length?Math.round(matching/target.length*100):0,exact:target.join(' ')===actual.join(' ')};
}
function listeningEntry(id=ui.v3.listenId){
  ensureV3State();const idKey=paperKey(currentPaper)+'-listen-'+id;
  if(!S.listeningPractice[idKey])S.listeningPractice[idKey]={text:'',attempts:[],faults:[],note:'',updated:now()};
  return S.listeningPractice[idKey];
}
function listeningFeedback(entry,q){
  if(!entry.checkedText)return '';
  const c=dictationComparison(q.evidence,entry.checkedText);
  const target=c.diff?c.diff.filter(x=>x.type!=='add').map(x=>`<span class="${x.type==='remove'?'dictation-missing':'dictation-match'}">${esc(x.text)}</span>`).join(' '):esc(q.evidence);
  const extras=c.diff?.filter(x=>x.type==='add').map(x=>x.text)||[];
  return `<div class="listening-feedback"><div class="row between wrap"><strong>${c.exact?'本次文字与参考一致':'对照原句，找出听辨或拼写卡点'}</strong><span class="small">参考词覆盖 ${c.matching} / ${c.target.length}</span></div><p class="comparison-key"><span class="dictation-missing">淡红色</span> 为未匹配到的参考词；标点和大小写不参与比较。</p><div class="dictation-diff english">${target}</div>${extras.length?`<p class="small">你多写或替换的词：${extras.map(esc).join('、')}</p>`:''}<p class="small muted">这是文字对照，不判断真实听辨能力。</p></div>`;
}
function intensiveListening(review,record){
  const id=ui.v3.listenId,q=qInfo(id),entry=listeningEntry(id),revealed=ui.v3.listenVisible;
  const completed=Array.from({length:25},(_,i)=>S.listeningPractice[paperKey(currentPaper)+'-listen-'+(i+1)]).filter(x=>x?.attempts?.length).length;
  return `<section class="exam-section" id="listening"><div class="section-bar"><span><span class="section-index">Ⅰ</span>逐句精听工作台</span><span class="small">已练 ${completed} / 25 个示例片段</span></div><div class="exam-section-body"><div class="workspace-tabs">${listeningTabs()}</div><div class="intensive-layout"><aside class="sentence-list"><div class="small muted">选择一个短片段，先听后写</div>${paperBank().listening.map((item,i)=>{const s=S.listeningPractice[paperKey(currentPaper)+'-listen-'+(i+1)];return `<button class="sentence-item ${id===i+1?'active':''}" data-action="v3-listen-select" data-id="${i+1}"><span class="sentence-index">${String(i+1).padStart(2,'0')}</span><span>听力片段 ${i+1}<small>${s?.attempts?.length?'已对照 '+s.attempts.length+' 次':'未开始'}</small></span>${s?.faults?.length?'<span class="sentence-dot"></span>':''}</button>`;}).join('')}</aside><div class="intensive-main"><div class="row between wrap"><div><span class="eyebrow">LISTEN · RECALL · COMPARE</span><h2>先听一句，再写下来</h2></div><span class="badge">片段 ${id} / 25</span></div><div class="intensive-player"><button class="listen-play" data-action="v3-listen-play" aria-label="播放当前精听片段">${icon('play')}</button><div class="player-body"><strong id="v3-listen-status">播放当前片段</strong><div class="listen-wave" aria-hidden="true">${Array.from({length:30},(_,i)=>`<i style="height:${7+(i*17%29)}px"></i>`).join('')}</div><span class="small muted">内置合成朗读 · 示例短句，非真题录音</span></div>${btn(icon('close'),'v3-listen-stop','aria-label="停止精听播放"','tiny')}</div><div class="listen-controls"><label>速度 <select id="v3-listen-rate" aria-label="精听播放速度">${[[.75,'0.75×'],[.9,'0.9×'],[1,'1×'],[1.15,'1.15×']].map(([v,t])=>`<option value="${v}" ${ui.v3.listenRate===v?'selected':''}>${t}</option>`).join('')}</select></label><label>重复 <select id="v3-listen-repeat" aria-label="精听重复次数">${[1,2,3].map(v=>`<option value="${v}" ${ui.v3.listenRepeat===v?'selected':''}>${v}次</option>`).join('')}</select></label>${btn(revealed?'收起原文':'需要时查看原文','v3-listen-transcript','','tiny')}</div><label class="dictation-label" for="v3-dictation">你听到了什么？</label><textarea class="dictation-input" id="v3-dictation" aria-label="精听听写输入" maxlength="5000" placeholder="可以先写出听到的关键词，再补全整句。">${esc(entry.text)}</textarea><div class="row between wrap"><span class="small muted" id="v3-dictation-save">自动保存输入与对照记录</span><div class="row">${btn('检查听写','v3-listen-check',entry.text.trim()?'':'disabled','primary')}${btn('重新听写','v3-listen-reset','','tiny')}</div></div>${listeningFeedback(entry,q)}${revealed?`<div class="intensive-transcript"><div class="row between"><strong>参考原句</strong>${btn('积累这句表达','v3-capture-listening','','tiny')}</div><p class="english">${esc(q.evidence)}</p><p>${esc(q.translation||'可以记录你在这个语境中的理解。')}</p></div>`:''}<div class="listening-reflection"><h3>这次主要卡在哪里？</h3><div class="fault-tags">${LISTEN_FAULTS.map(f=>`<button class="fault-tag ${entry.faults.includes(f)?'selected':''}" data-action="v3-listen-fault" data-fault="${f}">${f}</button>`).join('')}</div><textarea id="v3-listen-note" aria-label="精听复盘备注" placeholder="例如：won the 的连读没有听出来；下次先抓重读词。" maxlength="1000">${esc(entry.note)}</textarea></div><div class="row between wrap intensive-bottom">${btn('上一片段','v3-listen-step',`data-step="-1" ${id===1?'disabled':''}`,'tiny')}${btn('到第'+id+'题作答','v3-listen-question','','tiny')}${btn('下一片段','v3-listen-step',`data-step="1" ${id===25?'disabled':''}`,'tiny primary')}</div>${review?'<p class="small muted">精听记录单独保存，不会改动这次答卷的答案与分数。</p>':''}</div></div></div></section>`;
}
function listeningTabs(){return [['questions','答题练习'],['intensive','逐句精听']].map(([id,t])=>`<button class="${ui.v3.listenView===id?'active':''}" data-action="v3-listen-view" data-view="${id}">${t}</button>`).join('');}
const v3ListeningSection=listeningSection;
listeningSection=function(review,record){const pk=paperKey(currentPaper);if(ui.v3.listenPaper!==pk){ui.v3.listenPaper=pk;const saved=S.workbenchPrefs.listening[pk];ui.v3.listenId=Math.max(1,Math.min(25,Number(saved?.id)||1));ui.v3.listenView=saved?.view||'intensive';}if(!review&&mockActive())return v3ListeningSection(review,record);return ui.v3.listenView==='intensive'?intensiveListening(review,record):v3ListeningSection(review,record).replace('<div class="exam-section-body">','<div class="exam-section-body"><div class="workspace-tabs">'+listeningTabs()+'</div>');};
function saveListeningPreferences(){S.workbenchPrefs.listening[paperKey(currentPaper)]={id:ui.v3.listenId,view:ui.v3.listenView};S.workbenchPrefs.rate=ui.v3.listenRate;S.workbenchPrefs.repeat=ui.v3.listenRepeat;persist();}
function playIntensive() {
  if (mockActive()) return;
  stopAudio();
  const audio = practiceAudio = new Audio();
  const index = listeningClip(ui.v3.listenId-1);
  const rate = ui.v3.listenRate;
  const repeats = ui.v3.listenRepeat;
  const status = $('#v3-listen-status');
  const panel = $('.intensive-player');
  let round = 0;
  ui.v3.listenStatus = 'playing';
  panel.classList.add('playing');
  function finish(message) {
    if (practiceAudio!==audio) return;
    stopPracticeAudio();
    ui.v3.listenStatus = 'idle';
    panel.classList.remove('playing');
    status.textContent = message;
  }
  function next() {
    if (practiceAudio!==audio) return;
    round++;
    status.textContent = '正在播放 · '+round+' / '+repeats;
    playPracticeClip(audio,index,rate).catch(()=>finish('音频暂无法播放，请重试'));
  }
  audio.onended = () => {
    if (round<repeats) setTimeout(next,500);
    else finish('播放完成，可以再次听');
  };
  audio.onerror = () => finish('音频暂无法播放，请重试');
  next();
}
function checkDictation(){const entry=listeningEntry();if(!entry.text.trim())return;entry.checkedText=entry.text.trim();entry.attempts.push({text:entry.checkedText,at:now(),exact:dictationComparison(qInfo(ui.v3.listenId).evidence,entry.checkedText).exact});entry.updated=now();ui.v3.listenVisible=true;usedHelp('dictationReference');persist();render(true);}
const v3JumpQuestion=jumpQuestion;
jumpQuestion = function(id) {
  if (Number(id)<=25 && !mockActive()) {
    const showQuestions = ui.v3.listenView!=='questions';
    ui.v3.listenView = 'questions';
    ui.v3.listenId = Number(id);
    saveListeningPreferences();
    if (showQuestions && $('#v3-dictation')) render(true);
  }
  v3JumpQuestion(id);
};
const v3SelectionToolbar=selectionToolbar;
selectionToolbar=function(){return v3SelectionToolbar().replace('</div>',btn('存入词汇与表达','v3-capture-selection','','tiny')+'</div>');};
const v3ReadingSection=readingSection;
readingSection=function(review,record){const html=v3ReadingSection(review,record);if(mockActive()&&!review)return html;const withCapture=html.replace(/(<button data-action="v2-mark-paragraph" data-paragraph="(\d+)">标记本段为依据<\/button>)/g,(_,button,index)=>button+`<button data-action="v3-capture-paragraph" data-paragraph="${index}">积累表达</button>`);const guide=`<div class="reading-discovery"><div><strong>阅读分屏与证据标注</strong><span class="reading-layout-desktop">左侧正文 · 右侧题目 · 分别滚动</span><span class="reading-layout-mobile">上方正文 · 下方题目 · 分别滚动</span></div><p><span>1 选择题目</span><span>2 选中原文或标记整段</span><span>3 保存依据，提交后对照解析</span></p></div>`;return withCapture.replace('<div class="workspace-toolbar">',guide+'<div class="workspace-toolbar">');};
const v3Home=home;
home=function(){return v3Home().replace('<div class="hero-features">',`<div class="learning-entry-grid"><button data-action="v3-quick" data-focus="reading"><span>📖</span><strong>阅读分屏与证据标注</strong><small>左文右题，保存判断依据</small></button><button data-action="v3-quick" data-focus="listening"><span>🎧</span><strong>逐句精听</strong><small>听写、对照、记录听辨卡点</small></button><button data-action="v3-new-workshop"><span>✍️</span><strong>写译修改与二稿比较</strong><small>保留初稿，看见每一次修改</small></button><a href="#/expressions"><span>🗂️</span><strong>词汇与表达</strong><small>带着原句积累，回忆后再使用</small></a></div><div class="hero-features">`);};
const v3Header=header;
header=function(){v3Header();const a=$('a[href="#/vocabulary"]');if(a){a.href='#/expressions';a.textContent='词汇与表达';a.classList.toggle('active',route.startsWith('expressions')||route.startsWith('vocabulary'));}};
const v3Vocabulary=vocabulary;
vocabulary=function(){return v3Vocabulary().replace('<div class="resource-tabs segmented">',`<div class="vocabulary-switch">${goLink('词汇与表达积累','expressions','btn tiny')}<span class="btn tiny primary">我的词本</span></div><div class="resource-tabs segmented">`);};

function workshopPrompt(exam,kind,source={}) {
  if (source.prompt) return source.prompt;
  const junior = exam==='junior';
  if (kind==='translation') return junior
    ? {title:'翻译读书会的通知',text:'我们周四下午四点在图书馆见。请带上一本你喜欢的书。',reference:"Let's meet at the library at four on Thursday afternoon. Please bring a book you like.",language:'en'}
    : {title:'翻译一次校园调查的发现',text:'在回答问卷的学生中，大多数人认为延长图书馆的开放时间会给他们更多自主阅读的机会。',reference:'Most of the students who answered the survey felt that longer library hours would give them more opportunities to read independently.',language:'en'};
  return junior
    ? {title:'给新同学写一张邀请卡',text:'你的新同学喜欢画画。请用英语邀请对方参加学校美术社，说清活动时间、地点和要带的物品。',reference:'Hi Robin, would you like to join our art club on Friday? We meet in Room 12 at four. Bring a pencil and we can draw a poster together. See you there!',language:'en'}
    : {title:'为校园志愿活动征集建议',text:'请给学生会写一封英文邮件，说明一项志愿活动的目的，提出可行的安排，并邀请同学参与。',reference:'Dear Student Council, some new students find it hard to locate classrooms. Could we offer short tours during the first week? Volunteers could meet at the library after lunch and guide small groups. I would be glad to lead the first tour.',language:'en'};
}
function revisionById(id){ensureV3State();return S.revisions[id];}
function createRevision(exam,kind,initial='',source={}){
  ensureV3State();const existing=Object.values(S.revisions).find(d=>source.key&&d.source?.key===source.key&&d.kind===kind);if(existing)return existing;
  const id=uid(),doc={id,exam,kind,source,firstEdit:initial||'',first:initial||'',second:initial||'',baselineId:null,versions:[],goals:[],created:now(),updated:now(),tab:initial.trim()?'second':'first',showReference:false};
  if(initial.trim()){const version={id:uid(),label:'初稿',text:initial,at:now()};doc.versions.push(version);doc.baselineId=version.id;}
  S.revisions[id]=doc;persist();return doc;
}
function openRevision(kind){
  let exam=currentPaper?.exam||ui.exam||'cet4',initial='',source={};
  if(/^(analysis|result)\//.test(route)){const r=getRecord(route.split('/')[1]);if(!r)return;exam=r.paper.exam;initial=r[kind]||'';source={key:'record-'+r.id,paper:paperTitle(r.paper),paperMeta:r.paper,route,label:paperTitle(r.paper)+' · 已提交答卷',image:r.images?.[kind]||''};}
  else if(route.startsWith('exam/')){const d=getDraft();if(d.mode==='mock')return;initial=d[kind]||'';source={key:'draft-'+paperKey(currentPaper),draftKey:draftStoreKey(currentPaper,'training'),paper:paperTitle(currentPaper),paperMeta:currentPaper,route:route,label:paperTitle(currentPaper)+' · 训练草稿',image:d.images?.[kind]||''};}
  else if(route.startsWith('pg/')) {
    const [,examId,part,bank] = route.split('/');
    exam = examId;
    if (bank===PG_BANK_ID) {
      const task = courseBanks().pg[exam]?.[part];
      if (!task || task.questions) return;
      initial = pgBankState(exam,part).draft;
      source = {key:'pg-'+exam+'-'+bank+'-'+part,route,label:examName(exam)+' · '+task.title,prompt:pgWorkshopPrompt(task)};
    } else {
      initial = $('#pg-answer')?.value||S.pgDrafts[exam+'-'+kind]||'';
      source = {key:'pg-'+exam+'-'+kind,route,label:examName(exam)+' · 旧版样例'};
    }
  }
  const doc=createRevision(exam,kind,initial,source);ui.v3.compareLeft='baseline';ui.v3.compareRight='working';navigate('workshop/'+doc.id);
}
function newWorkshopForm(){modal('开始一次写作或翻译修改',`<form data-form="v3-new-workshop"><label class="form-field"><span>学段</span><select name="exam">${DEYAN_EXAM_TRACKS.map(([v,t])=>`<option value="${v}" ${ui.exam===v?'selected':''}>${t}</option>`).join('')}</select></label><label class="form-field"><span>本次任务</span><select name="kind"><option value="writing">写作修改</option><option value="translation">翻译修改</option></select></label><p class="small muted">使用当前本地示例任务。先保存初稿，再修改二稿；所有版本都可返回查看。</p><div class="dialog-actions"><button class="btn primary" type="submit">进入工作台</button></div></form>`);}
const v3WritingSection=writingSection;
writingSection=function(kind,review,record){let html=v3WritingSection(kind,review,record);if(kind==='writing'&&currentPaper?.exam==='cet6')html=html.replace('at least 120 words but no more than 180 words','at least 150 words but no more than 200 words');if(!review&&mockActive())return html;return html.replace(/<\/div><\/section>$/,`<div class="revision-launch"><div><strong>${kind==='writing'?'写完以后，再改一遍':'完成译文，再检查信息和表达'}</strong><p>保留原稿，设定修改目标，再对比二稿。修改不会覆盖已提交答卷。</p></div>${btn('进入'+(kind==='writing'?'写作':'翻译')+'修改工作台','v3-open-revision',`data-kind="${kind}"`,'primary tiny')}</div></div></section>`);};
function textStats(text,language='en'){return {words:language==='zh'?(String(text).match(/[\u3400-\u9fff]/g)||[]).length:wordCount(text),sentences:(String(text).match(/[.!?。！？]+/g)||[]).length,paragraphs:String(text).trim()?String(text).trim().split(/\n\s*\n/).length:0};}
function revisionDiff(left,right){
  const tokenize=t=>String(t||'').match(/[A-Za-z0-9]+(?:['’][A-Za-z]+)*|[\u3400-\u9fff]|\s+|[^A-Za-z0-9\u3400-\u9fff\s]/g)||[];
  const a=tokenize(left),b=tokenize(right),diff=sequenceDiff(a,b);
  if(!diff)return {left:esc(left),right:esc(right),added:null,removed:null};
  return {left:diff.filter(x=>x.type!=='add').map(x=>x.type==='remove'?`<del>${esc(x.text)}</del>`:esc(x.text)).join(''),right:diff.filter(x=>x.type!=='remove').map(x=>x.type==='add'?`<ins>${esc(x.text)}</ins>`:esc(x.text)).join(''),added:diff.filter(x=>x.type==='add'&&x.text.trim()).length,removed:diff.filter(x=>x.type==='remove'&&x.text.trim()).length};
}
function compareVersionText(doc,value){if(value==='baseline')return doc.first;if(value==='working')return doc.second;return doc.versions.find(v=>v.id===value)?.text||'';}
function compareVersions(doc){
  const left=compareVersionText(doc,ui.v3.compareLeft),right=compareVersionText(doc,ui.v3.compareRight),diff=revisionDiff(left,right),language=workshopPrompt(doc.exam,doc.kind,doc.source).language,a=textStats(left,language),b=textStats(right,language),unit=language==='zh'?'中文字':'英文词';
  const options=(selected,side)=>`${side==='left'?'<option value="baseline">本轮初稿</option>':'<option value="working">当前二稿（含自动保存）</option>'}${doc.versions.map(v=>`<option value="${v.id}" ${selected===v.id?'selected':''}>${v.label} · ${date(v.at)}</option>`).join('')}`;
  return `<div class="revision-compare"><div class="compare-metrics"><span><b>${a.words} → ${b.words}</b>${unit}</span><span><b>${a.sentences} → ${b.sentences}</b>句子</span><span><b>${a.paragraphs} → ${b.paragraphs}</b>段落</span><span><b>${doc.goals.filter(g=>g.done).length} / ${doc.goals.length}</b>已完成修改目标（自评）</span></div><p class="small muted">淡红色为删改，淡绿色为新增。字数或改动数量不代表质量提升。</p><div class="compare-columns"><article><label>原稿版本 <select id="v3-compare-left" aria-label="选择原稿版本">${options(ui.v3.compareLeft,'left')}</select></label><div class="diff-text" lang="${language}">${diff.left||'<span class="muted">尚未保存初稿</span>'}</div></article><article><label>修改版本 <select id="v3-compare-right" aria-label="选择修改版本">${options(ui.v3.compareRight,'right')}</select></label><div class="diff-text" lang="${language}">${diff.right||'<span class="muted">尚未输入二稿</span>'}</div></article></div>${diff.added===null?'<p class="small muted">长文本保留原文对照，请按段检查。</p>':''}</div>`;
}
function revisionGoals(doc){return `<div class="revision-goals"><h3>这轮具体要改什么？</h3><p class="small muted">把“语言不好”写成能执行的一件事。</p>${doc.goals.map(g=>`<label class="revision-goal ${g.done?'done':''}"><input type="checkbox" data-v3-goal="${g.id}" ${g.done?'checked':''}><span>${esc(g.text)}</span><button type="button" data-action="v3-remove-goal" data-id="${g.id}" aria-label="移除修改目标">×</button></label>`).join('')}<form data-form="v3-add-goal"><input aria-label="新增修改目标" name="goal" maxlength="200" placeholder="例如：补出第二段观点的具体理由" required><button class="btn tiny" type="submit">添加</button></form>${!doc.goals.length?`<div class="goal-suggestions">${(doc.kind==='translation'?['检查是否漏译信息','重组一个过长的句子','核对关键词的语境义']:['让主题句回应题目','补充一个具体理由','检查代词与句间衔接']).map(t=>btn('＋ '+t,'v3-suggest-goal',`data-text="${t}"`,'tiny')).join('')}</div>`:''}</div>`;}
function workshopPage(id){
  const doc=revisionById(id);if(!doc)return missing();if(ui.v3.compareLeft!=='baseline'&&!doc.versions.some(v=>v.id===ui.v3.compareLeft))ui.v3.compareLeft='baseline';if(ui.v3.compareRight!=='working'&&!doc.versions.some(v=>v.id===ui.v3.compareRight))ui.v3.compareRight='working';const prompt=workshopPrompt(doc.exam,doc.kind,doc.source),tab=doc.tab||'first',language=prompt.language,stats=textStats(tab==='first'?doc.firstEdit:doc.second,language);
  return `<section class="page workshop-page">${pageTop((doc.kind==='writing'?'写作':'翻译')+'修改工作台',examName(doc.exam)+' · '+(doc.source.label||'原创示例任务'),`<div class="row">${doc.source.route?goLink('返回学习来源',esc(doc.source.route),'btn tiny'):goLink('返回科目','subjects','btn tiny')}${goLink('全部修改记录','workshop','btn tiny')}</div>`)}<div class="workshop-layout"><aside class="card workshop-sidebar"><span class="eyebrow">READ THE TASK</span><h2>${prompt.title}</h2><div class="workshop-prompt">${esc(prompt.text)}</div>${doc.source.image?`<details><summary>查看原手写图片</summary><img class="workshop-source-image" src="${esc(doc.source.image)}" alt="原手写稿"></details>`:''}<button class="text-link" data-action="v3-reference">${doc.showReference?'收起参考表达':'需要时查看参考表达'}</button>${doc.showReference?`<div class="workshop-reference">${esc(prompt.reference)}</div>`:''}<p class="small muted">参考表达用于检查任务和语言，不是唯一答案。</p><div class="workshop-source-tag">${doc.exam.startsWith('english')?'原创考研交互示例':'本地示例任务 · 未覆盖全部真题'}</div></aside><div class="workshop-main"><div class="card revision-editor"><div class="revision-tabs">${[['first','1 保留初稿'],['second','2 修改二稿'],['compare','3 两稿对比']].map(([key,t])=>`<button class="${tab===key?'active':''}" data-action="v3-revision-tab" data-tab="${key}" ${key!=='first'&&!doc.baselineId?'disabled':''}>${t}</button>`).join('')}</div>${tab==='compare'?compareVersions(doc):`<div class="revision-editor-head"><div><h2>${tab==='first'?'先保留自己的完整表达':'围绕修改目标，完成第二稿'}</h2><p>${tab==='first'?'写完或粘贴已有答案，保存为比较的起点。':'初稿已单独保留。这里的输入会自动保存，点击保存二稿可再留一个版本。'}</p></div><span class="badge">${doc.versions.length} 个保存版本</span></div><textarea class="revision-textarea" id="v3-revision-text" aria-label="${tab==='first'?'初稿输入':'二稿输入'}" data-field="${tab==='first'?'firstEdit':'second'}" maxlength="20000" lang="${language}" placeholder="${language==='zh'?'请输入你的中文译文…':'Write your answer here…'}">${esc(tab==='first'?doc.firstEdit:doc.second)}</textarea><div class="revision-savebar"><span id="v3-revision-save" class="small muted">${stats.words} ${language==='zh'?'个中文字':'个英文词'} · 自动保存</span>${tab==='second'?btn('积累这稿中的表达','v3-capture-revision','','tiny'):''}${btn(tab==='first'?'保存初稿，开始修改':'保存二稿并查看对比',tab==='first'?'v3-save-first':'v3-save-second','','primary')}</div>`}</div>${revisionGoals(doc)}<details class="card revision-versions"><summary>已保存版本 · ${doc.versions.length}</summary>${doc.versions.map(v=>`<article><span><b>${v.label}</b> · ${date(v.at)}</span>${btn('查看此版本','v3-view-version',`data-id="${v.id}"`,'tiny')}</article>`).join('')||'<p class="small muted">保存初稿后会在这里保留第一个版本。</p>'}</details><p class="small muted">修改稿与原答卷分别保存；这里不根据字数或改动量重新打分。</p></div></div></section>`;
}
function workshopsPage(){ensureV3State();const docs=Object.values(S.revisions).filter(d=>d.exam==='junior'||d.exam==='gaokao').sort((a,b)=>new Date(b.updated)-new Date(a.updated));return `<section class="page compact">${pageTop('写作与翻译修改记录','保留初稿与修改过程，回看具体改变。',btn('开始新的修改','v3-new-workshop','','primary'))}${docs.length?`<div class="resource-grid">${docs.map(doc=>`<article class="card resource-card"><span class="badge">${examName(doc.exam)} · ${doc.kind==='writing'?'写作':'翻译'}</span><h2>${esc(doc.source.paper||workshopPrompt(doc.exam,doc.kind,doc.source).title)}</h2><p>${esc((doc.second||doc.firstEdit).slice(0,90)||'尚未输入初稿')}</p><div class="small muted">${doc.versions.length} 个保存版本 · ${date(doc.updated)}</div>${goLink('继续修改','workshop/'+doc.id,'btn tiny primary')}</article>`).join('')}</div>`:empty('从自己的初稿开始','完成一篇作文或翻译，再保留初稿、修改二稿、逐处比较。',btn('开始一次修改','v3-new-workshop','','primary'))}</section>`;}
function activeRevision(){return revisionById(route.split('/')[1]);}
function saveFirstVersion(doc){
  const text=doc.firstEdit.trim();if(!text)return toast('先输入初稿内容');
  const save=()=>{if(doc.second.trim()&&doc.baselineId&&doc.first!==text)doc.versions.push({id:uid(),label:'上一轮修改稿',text:doc.second,at:now()});doc.first=text;doc.second=text;const v={id:uid(),label:doc.baselineId?'新一轮初稿':'初稿',text,at:now()};doc.versions.push(v);doc.baselineId=v.id;doc.tab='second';doc.updated=now();ui.v3.compareLeft='baseline';ui.v3.compareRight='working';persist();$('#dialog').open&&$('#dialog').close();render();toast('初稿已保留，可以开始修改');};
  if(doc.baselineId&&doc.first!==text)confirmBox('以这份内容开始新一轮修改','现有版本会保留；新初稿将成为这一轮比较的起点。',save,'保存新初稿');else if(doc.baselineId){doc.tab='second';persist();render();}else save();
}
function saveSecondVersion(doc){if(!doc.second.trim())return toast('先输入修改稿');const latest=doc.versions[doc.versions.length-1];if(latest?.text!==doc.second||latest?.id===doc.baselineId)doc.versions.push({id:uid(),label:'二稿 '+(doc.versions.filter(v=>v.label.startsWith('二稿')).length+1),text:doc.second,at:now()});doc.tab='compare';doc.updated=now();ui.v3.compareLeft='baseline';ui.v3.compareRight='working';persist();render();toast('二稿已保存，可以逐处对照');}

function normalizedExpression(text){return plainTokens(text).join(' ');}
function expressionSource(){
  const selected=ui.v2.selectedEvidence;
  if($('#reading-left')&&selected){const owner=route.startsWith('analysis/')?getRecord(route.split('/')[1]):null;return {expression:selected.quote,context:paperBank().passages[ui.passage].paragraphs[selected.paragraph],tag:'阅读',label:paperTitle(currentPaper)+' · 第'+currentReadingQuestion()+'题',route:owner?'analysis/'+owner.id:route};}
  if($('#reading-left'))return {expression:'',context:paperBank().passages[ui.passage].paragraphs[0],tag:'阅读',label:paperTitle(currentPaper)+' · 阅读',route};
  return {expression:'',context:'',tag:'其他',label:'手动积累',route:''};
}
function expressionForm(data={},id=null){
  const entry=id?S.expressions.find(e=>e.id===id):null;if(entry)data={...entry,...entry.source};
  const value=data.expression||'',type=data.type||(plainTokens(value).length<=1?'word':plainTokens(value).length<7?'phrase':'sentence');ui.v3.captureSource={label:data.label||'手动积累',route:data.route||''};
  modal(entry?'修改词汇与表达':'积累词汇与表达',`<form data-form="v3-expression"><input type="hidden" name="id" value="${esc(id||'')}"><label class="form-field"><span>英文单词、搭配或句子 *</span><textarea name="expression" aria-label="要积累的英文表达" required maxlength="1000">${esc(value)}</textarea></label><div class="form-grid"><label class="form-field"><span>类型</span><select name="type">${[['word','单词'],['phrase','搭配与短语'],['sentence','句子与句式']].map(([v,t])=>`<option value="${v}" ${type===v?'selected':''}>${t}</option>`).join('')}</select></label><label class="form-field"><span>使用场景</span><select name="tag">${['阅读','听力','写作','翻译','其他'].map(t=>`<option ${data.tag===t?'selected':''}>${t}</option>`).join('')}</select></label></div><label class="form-field"><span>这个语境中的意思 / 回忆提示 *</span><textarea name="meaning" aria-label="表达的含义或回忆提示" required maxlength="1000" placeholder="用中文写出含义；复习时会先显示这条提示。">${esc(data.meaning||'')}</textarea></label><label class="form-field"><span>保留原句或使用语境</span><textarea name="context" maxlength="2500">${esc(data.context||'')}</textarea></label><p class="small muted">来源：${esc(ui.v3.captureSource.label)}</p><div class="dialog-actions">${goLink('查看积累库','expressions','btn tiny')}<button class="btn primary" type="submit">保存，继续学习</button></div></form>`);
}
function upsertExpression(data,source={},id=null){
  ensureV3State();let entry=id?S.expressions.find(e=>e.id===id):S.expressions.find(e=>!e.archived&&normalizedExpression(e.expression)===normalizedExpression(data.expression)&&e.type===data.type&&e.meaning.trim()===data.meaning.trim());
  if(entry){if(normalizedExpression(entry.expression)!==normalizedExpression(data.expression)||entry.meaning.trim()!==data.meaning.trim()){entry.status='learning';entry.dueAt=now();}entry.contexts=entry.contexts||[{context:entry.context,source:entry.source,at:entry.at}];Object.assign(entry,{expression:data.expression.trim(),meaning:data.meaning.trim(),context:data.context.trim(),type:data.type,tag:data.tag,updated:now()});if(source.label)entry.source={...source};}
  else{entry={id:uid(),expression:data.expression.trim(),meaning:data.meaning.trim(),context:data.context.trim(),type:data.type,tag:data.tag,source:{...source},contexts:[],at:now(),updated:now(),dueAt:now(),attempts:[],status:'learning',archived:false};S.expressions.unshift(entry);}
  if(entry.context&&!entry.contexts.some(c=>c.context===entry.context&&c.source?.route===entry.source?.route))entry.contexts.push({context:entry.context,source:{...entry.source},at:now()});
  persist();return entry;
}
function otherExpressionContexts(entry){const others=(entry.contexts||[]).filter(c=>c.context&&(c.context!==entry.context||c.source?.route!==entry.source?.route));return others.length?`<details class="other-contexts"><summary>其他语境 · ${others.length}</summary>${others.map(c=>`<blockquote>${esc(c.context)}<small>${esc(c.source?.label||'手动积累')}</small></blockquote>`).join('')}</details>`:'';}
const expressionType=t=>({word:'单词',phrase:'搭配与短语',sentence:'句子与句式'}[t]||'表达');
function dueExpression(e){return !e.archived&&new Date(e.dueAt||e.at).getTime()<=Date.now();}
function expressionsPage(sub){
  ensureV3State();if(sub==='practice')return expressionPractice();
  const all=S.expressions.filter(e=>!e.archived),due=all.filter(dueExpression),filter=ui.v3.expressionFilter,search=ui.v3.expressionSearch.toLowerCase();
  const list=S.expressions.filter(e=>(filter==='archived'?e.archived:!e.archived)&&(filter==='all'||filter==='archived'||filter===e.type||filter==='due'&&dueExpression(e))&&[e.expression,e.meaning,e.context,e.tag].join(' ').toLowerCase().includes(search));
  return `<section class="page compact">${pageTop('词汇与表达','从题目中带走有用的表达，再练习主动回忆。',`<div class="row">${goLink('我的词本','vocabulary','btn tiny')}${btn('手动积累','v3-new-expression','','primary')}</div>`)}<div class="expression-topline"><div><span class="eyebrow">COLLECT IN CONTEXT</span><h2>${all.length} 条语境积累，${due.length} 条可以复习</h2><p>保留出处和语境，先看中文提示，再回忆英文。</p></div><div class="row wrap">${btn('复习到期表达','v3-start-expression','data-mode="due" '+(due.length?'':'disabled'),'primary')}${btn('练习全部','v3-start-expression','data-mode="all" '+(all.length?'':'disabled'),'tiny')}</div></div><div class="expression-toolbar"><div class="segmented">${[['all','全部'],['word','单词'],['phrase','搭配短语'],['sentence','句子句式'],['due','待复习'],['archived','归档']].map(([id,t])=>`<button class="segment ${filter===id?'active':''}" data-action="v3-expression-filter" data-filter="${id}">${t}</button>`).join('')}</div><input class="search" id="v3-expression-search" type="search" aria-label="搜索词汇与表达" placeholder="搜索表达、含义或语境" value="${esc(ui.v3.expressionSearch)}"></div>${list.length?`<div class="expression-grid" data-local-list>${list.map(e=>`<article class="card expression-card"><div class="row between"><div class="row wrap"><span class="badge">${expressionType(e.type)}</span><span class="small muted">${esc(e.tag)}</span></div><span class="expression-state">${e.attempts.length?(e.status==='recall'?'有答对记录':'继续练习'):'尚未复习'}</span></div><h3>${esc(e.expression)}</h3><p class="expression-meaning">${esc(e.meaning)}</p>${e.context?`<blockquote>${esc(e.context)}</blockquote>`:''}<div class="expression-source">${esc(e.source?.label||'手动积累')}${e.source?.route?` · <a href="#/${esc(e.source.route)}">回到来源</a>`:''}</div>${otherExpressionContexts(e)}<div class="expression-card-footer"><span class="small muted">${e.archived?'已归档':dueExpression(e)?'现在可复习':'下次回忆 '+date(e.dueAt)}</span><div class="row">${btn(icon('volume'),'v3-speak-expression',`data-id="${e.id}" aria-label="朗读这条表达"`,'tiny')}${btn('编辑','v3-edit-expression',`data-id="${e.id}"`,'tiny')}${btn(e.archived?'恢复':'归档','v3-archive-expression',`data-id="${e.id}"`,'tiny')}</div></div></article>`).join('')}</div>`:empty(S.expressions.length?'没有符合条件的表达':'把值得再用的表达留下来','在阅读中选词句、在精听中保存原句，或手动记录搭配。',`<div class="row wrap">${btn('去阅读中积累','v3-quick','data-focus="reading"','primary')}${btn('手动积累','v3-new-expression')}</div>`)}<div class="card expression-bridge"><div><strong>已有的生词本也可以继续使用</strong><p>词本中的复习方式保持独立。需要带着语境练习输出时，可从词本导入到这里。</p></div>${btn('从我的词本导入','v3-import-book','','tiny')}${goLink('打开词本','vocabulary','btn tiny')}</div></section>`;
}
function startExpressionPractice(mode){const entries=S.expressions.filter(e=>!e.archived&&(mode==='all'||dueExpression(e)));if(!entries.length)return toast('当前没有可练习的表达');S.expressionRun={ids:entries.map(e=>e.id),index:0,answer:'',checked:false,saved:false,results:[],started:now()};persist();navigate('expressions/practice');}
function currentExpression(){const run=S.expressionRun;return run?S.expressions.find(e=>e.id===run.ids[run.index]):null;}
function expressionPractice(){
  const run=S.expressionRun;if(!run)return `<section class="page compact">${empty('先选择一组表达','可以复习到期表达，也可以练习全部积累。',goLink('返回词汇与表达','expressions','btn primary'))}</section>`;
  if(run.index>=run.ids.length)return `<section class="page compact"><div class="card review-summary"><div class="completion-icon">${icon('check')}</div><h2>这轮表达回忆已完成</h2><p>完成 ${run.results.length} 条，其中 ${run.results.filter(r=>r.correct).length} 条记录为答对。自评与文字一致的结果分别保留；答对的表达安排在24小时后再回忆。</p>${goLink('返回积累库','expressions','btn primary')}</div></section>`;
  const entry=currentExpression();if(!entry||entry.archived){run.index++;return expressionPractice();}
  return `<section class="page compact"><div class="expression-practice">${pageTop('先回忆，再看原表达',`${run.index+1} / ${run.ids.length} · ${expressionType(entry.type)}`,goLink('退出，保留记录','expressions'))}<div class="progress"><span style="width:${run.index/run.ids.length*100}%"></span></div><div class="card expression-recall-card"><span class="eyebrow">FROM MEANING TO EXPRESSION</span><h2>${esc(entry.meaning)}</h2><p class="small muted">请写出相应的英文表达。查看前不会显示原句。</p><form data-form="v3-expression-check"><textarea aria-label="回忆英文表达" name="answer" required maxlength="2500" ${run.checked?'readonly':''} placeholder="Try to recall the expression…">${esc(run.answer)}</textarea>${!run.checked?'<button class="btn primary" type="submit">对照原表达</button>':''}</form>${run.checked?`<div class="expression-recall-answer"><span class="small muted">原表达</span><h3>${esc(entry.expression)}</h3>${entry.context?`<p>${esc(entry.context)}</p>`:''}<p class="small muted">${esc(entry.source?.label||'手动积累')}</p><strong>${run.exact?'文字与原表达一致':'表达与原记录不同，请核对含义和使用条件'}</strong><p class="small muted">不同表达也可能成立；需要自评的结果会单独标注，不自动判断同义表达。</p></div><div class="expression-recall-actions">${run.exact?btn('记录本次答对，继续','v3-expression-mark','data-correct="true" data-self="false"','primary'):`${btn('这次需要重练','v3-expression-mark','data-correct="false" data-self="false"','soft')}${btn('表达准确（自评）','v3-expression-mark','data-correct="true" data-self="true"','primary')}`}</div>`:''}</div></div></section>`;
}
function markExpressionResult(correct,selfReported){const run=S.expressionRun,entry=currentExpression();if(!run||!entry||!run.checked||run.saved)return;const attempt={answer:run.answer,correct,selfReported,exact:run.exact,at:now()};entry.attempts.push(attempt);entry.status=correct?'recall':'learning';entry.dueAt=correct?new Date(Date.now()+86400000).toISOString():now();entry.updated=now();run.results.push({id:entry.id,...attempt});run.saved=true;run.index++;run.answer='';run.checked=false;run.exact=false;run.saved=false;persist();render();}
function importBookForm(){modal('从词本导入语境积累',`<form data-form="v3-import-book"><label class="form-field"><span>选择我的词本</span><select name="book">${S.books.map(b=>`<option value="${b.id}">${esc(b.name)} · ${b.words.length}词</option>`).join('')}</select></label><p class="small muted">导入词义和已有例句；相同词形、含义和类型会合并，不改变词本中的掌握标记。</p><div class="dialog-actions"><button class="btn primary" type="submit">导入到词汇与表达</button></div></form>`);}
const v3Render=render;
render=function(preserve=false){
  ensureV3State();if(ui.v3.listenStatus==='playing')stopAudio();
  const raw=decodeURIComponent(location.hash.replace(/^#\/?/,'')),parts=raw.split('/');let jumpToReading=false;
  if(parts[0]==='analysis'&&parts[2]==='reading'){
    if(ui.v3.deepAnalysisRoute!==raw){const r=getRecord(parts[1]),id=Number(Object.keys(r?.evidence||{}).find(id=>Number(id)>=46&&Number(id)<=55))||46;ui.passage=id>=51?1:0;ui.v2.readQ=id;ui.v2.readingView='careful';ui.v2.showReference=true;ui.v3.deepAnalysisRoute=raw;jumpToReading=true;}
  }else ui.v3.deepAnalysisRoute=null;
  v3Render(preserve);
  if(jumpToReading)requestAnimationFrame(()=>$('#reading')?.scrollIntoView({block:'start'}));
  if(route.startsWith('workshop'))document.title='写译修改与对比 | 得言';if(route.startsWith('expressions'))document.title='词汇与表达 | 得言';
  const badge=$('.replica-label');if(badge)badge.innerHTML='学习工作台 <span>·</span> 本地演示';
};
const v3Result=result;
result=function(record){let html=v3Result(record);if(!record)return html;if(record.scope==='mixed')html=html.replace('专项练习参考分','多项训练参考分');return html.replace('<div class="result-actions">','<div class="result-actions">'+goLink('阅读证据复盘','analysis/'+record.id+'/reading','btn tiny'));};
const v3CreateRecord=createRecord;
createRecord=function(p,d,sample=false){const r=v3CreateRecord(p,d,sample);if(r.mode==='training'&&r.scope!=='all'){const attempted=[];if(Object.keys(r.answers).some(id=>Number(id)<=25&&r.answers[id]!==''&&r.answers[id]!==undefined))attempted.push('listening');if(Object.keys(r.answers).some(id=>Number(id)>=26&&r.answers[id]!==''&&r.answers[id]!==undefined))attempted.push('reading');if(r.writing?.trim()||r.images?.writing)attempted.push('writing');if(r.translation?.trim()||r.images?.translation)attempted.push('translation');r.focus=d.scope;if(attempted.length===1)r.scope=attempted[0];if(attempted.length>1)r.scope=completedRecord(r)?'all':'mixed';if(r.scope==='all'&&!r.endedEarly)r.complete=completedRecord(r);}return r;};
const v3RecordModeLabel=recordModeLabel;
recordModeLabel=function(r){return r.mode!=='mock'&&r.scope==='mixed'?'多项训练':v3RecordModeLabel(r);};
const v3About=about;
about=function(){v3About();$('#dialog .dialog-body').insertAdjacentHTML('afterbegin','<div class="mode-help-log"><strong>第二批工作台：</strong>精听听写与文字对照、写译初稿与二稿比较、保留来源的词汇表达积累及主动回忆。精听仍使用合成语音，修改建议由学习者填写，未接入真实模型批改。</div>');};

document.addEventListener('click',e=>{
  const el=e.target.closest('[data-action]');if(!el)return;const a=el.dataset.action,d=el.dataset;if(!a.startsWith('v3-'))return;e.preventDefault();e.stopImmediatePropagation();
  if(mockActive())return toast('模考期间不开放学习辅助，请交卷后进入工作台');
  switch(a){
  case'v3-quick':ui.exam=['cet4','cet6'].includes(ui.exam)?ui.exam:'cet4';ui.v2.pendingPaper=currentSamplePaper(ui.exam);ui.v2.pickMode='training';ui.v2.pickFocus=d.focus;ui.v3.listenView='intensive';beginRun();break;
  case'v3-listen-view':stopAudio();ui.v3.listenView=d.view;saveListeningPreferences();render(true);break;
  case'v3-listen-select':case'v3-listen-step':stopAudio();ui.v3.listenId=Math.max(1,Math.min(25,a==='v3-listen-step'?ui.v3.listenId+Number(d.step):Number(d.id)));ui.v3.listenVisible=false;saveListeningPreferences();render(true);break;
  case'v3-listen-play':playIntensive();break;
  case'v3-listen-stop':stopAudio();$('.intensive-player')?.classList.remove('playing');if($('#v3-listen-status'))$('#v3-listen-status').textContent='已停止，可以重新播放';break;
  case'v3-listen-transcript':{const entry=listeningEntry();ui.v3.listenVisible=!ui.v3.listenVisible;if(ui.v3.listenVisible)usedHelp('listeningReference');persist();render(true);break;}
  case'v3-listen-check':checkDictation();break;
  case'v3-listen-reset':{const entry=listeningEntry();entry.text='';delete entry.checkedText;ui.v3.listenVisible=false;persist();render(true);break;}
  case'v3-listen-fault':{const entry=listeningEntry();entry.faults=entry.faults.includes(d.fault)?entry.faults.filter(x=>x!==d.fault):[...entry.faults,d.fault];entry.updated=now();persist();render(true);break;}
  case'v3-listen-question':ui.v3.listenView='questions';saveListeningPreferences();render(true);jumpQuestion(ui.v3.listenId);break;
  case'v3-capture-listening':{const q=qInfo(ui.v3.listenId);expressionForm({expression:q.evidence,meaning:q.translation||'',context:q.evidence,tag:'听力',type:'sentence',label:paperTitle(currentPaper)+' · 精听片段'+ui.v3.listenId,route});break;}
  case'v3-capture-selection':expressionForm(expressionSource());break;
  case'v3-capture-paragraph':expressionForm({expression:'',context:paperBank().passages[ui.passage].paragraphs[Number(d.paragraph)],tag:'阅读',label:paperTitle(currentPaper)+' · 阅读第'+(Number(d.paragraph)+1)+'段',route});break;
  case'v3-new-workshop':newWorkshopForm();break;
  case'v3-open-revision':openRevision(d.kind);break;
  case'v3-revision-tab':{const doc=activeRevision();if(doc){doc.tab=d.tab;persist();render(true);}break;}
  case'v3-save-first':{const doc=activeRevision();if(doc)saveFirstVersion(doc);break;}
  case'v3-save-second':{const doc=activeRevision();if(doc)saveSecondVersion(doc);break;}
  case'v3-reference':{const doc=activeRevision();if(doc){doc.showReference=!doc.showReference;if(doc.showReference&&doc.source.draftKey&&S.drafts[doc.source.draftKey]){const draft=S.drafts[doc.source.draftKey];draft.helpUsage=draft.helpUsage||{};draft.helpUsage.revisionReference=(draft.helpUsage.revisionReference||0)+1;}persist();render(true);}break;}
  case'v3-suggest-goal':{const doc=activeRevision();if(doc&&!doc.goals.some(g=>g.text===d.text)){doc.goals.push({id:uid(),text:d.text,done:false});persist();render(true);}break;}
  case'v3-remove-goal':{const doc=activeRevision();if(doc){doc.goals=doc.goals.filter(g=>g.id!==d.id);persist();render(true);}break;}
  case'v3-view-version':{const doc=activeRevision(),v=doc?.versions.find(v=>v.id===d.id);if(v)modal(v.label,`<p class="small muted">${date(v.at)} · 此快照不会随着输入改变</p><div class="saved-version-text">${esc(v.text)}</div>${btn('积累其中的表达','v3-capture-revision',`data-id="${v.id}"`,'tiny')}`);break;}
  case'v3-capture-revision':{const doc=activeRevision(),v=doc?.versions.find(v=>v.id===d.id);expressionForm({context:v?.text||doc?.second||'',tag:doc?.kind==='translation'?'翻译':'写作',label:examName(doc.exam)+' · '+(doc.kind==='writing'?'写作':'翻译')+'修改稿',route:'workshop/'+doc.id});break;}
  case'v3-new-expression':expressionForm();break;
  case'v3-edit-expression':expressionForm({},d.id);break;
  case'v3-archive-expression':{const entry=S.expressions.find(x=>x.id===d.id);if(entry){entry.archived=!entry.archived;persist();render(true);}break;}
  case'v3-speak-expression':{const entry=S.expressions.find(x=>x.id===d.id);if(entry)playSpeech(entry.expression,.9);break;}
  case'v3-expression-filter':ui.v3.expressionFilter=d.filter;render(true);break;
  case'v3-start-expression':startExpressionPractice(d.mode);break;
  case'v3-expression-mark':markExpressionResult(d.correct==='true',d.self==='true');break;
  case'v3-import-book':importBookForm();break;
  default:break;
  }
},true);
document.addEventListener('submit',e=>{
  const form=e.target,kind=form.dataset.form;if(!kind?.startsWith('v3-'))return;e.preventDefault();e.stopImmediatePropagation();const f=Object.fromEntries(new FormData(form));
  if (kind==='v3-new-workshop') {
    if (!DEYAN_EXAM_TRACKS.some(([id])=>id===f.exam)) return;
    const source = {key:'school-'+f.exam+'-'+f.kind,label:examName(f.exam)+' · 写译练习'};
    const doc = createRevision(f.exam,f.kind,'',source);
    $('#dialog').close();
    navigate('workshop/'+doc.id);
  }
  if(kind==='v3-add-goal'){const doc=activeRevision();if(doc&&f.goal.trim()){doc.goals.push({id:uid(),text:f.goal.trim(),done:false});doc.updated=now();persist();render(true);}}
  if(kind==='v3-expression'){if(!/[a-z]/i.test(f.expression))return toast('请填写要积累的英文单词或表达');upsertExpression(f,ui.v3.captureSource,f.id||null);$('#dialog').close();toast('已保存表达、含义与来源');if(route.startsWith('expressions'))render(true);}
  if(kind==='v3-expression-check'){const run=S.expressionRun,entry=currentExpression();if(run&&entry){run.answer=f.answer.trim();run.checked=true;run.exact=normalizedExpression(run.answer)===normalizedExpression(entry.expression);persist();render(true);}}
  if(kind==='v3-import-book'){const book=getBook(f.book);let count=0;for(const w of book?.words||[]){if(!w.term||!w.meaning)continue;const before=S.expressions.length;upsertExpression({expression:w.term,meaning:w.meaning,type:'word',tag:'其他',context:w.example||''},{label:book.name,route:'vocabulary/book/'+book.id});if(S.expressions.length>before)count++;}$('#dialog').close();ui.v3.expressionFilter='all';render(true);toast('已导入 '+count+' 条，已有相同表达会合并');}
},true);
document.addEventListener('input',e=>{
  const t=e.target;
  if(t.id==='v3-dictation'){const entry=listeningEntry();entry.text=t.value;entry.updated=now();const b=$('[data-action="v3-listen-check"]');if(b)b.disabled=!t.value.trim();scheduleSave();}
  else if(t.id==='v3-listen-note'){listeningEntry().note=t.value;scheduleSave();}
  else if(t.id==='v3-revision-text'){const doc=activeRevision();if(doc){doc[t.dataset.field]=t.value;doc.updated=now();const st=textStats(t.value,workshopPrompt(doc.exam,doc.kind,doc.source).language);$('#v3-revision-save').textContent=st.words+' '+(workshopPrompt(doc.exam,doc.kind,doc.source).language==='zh'?'个中文字':'个英文词')+' · 自动保存';scheduleSave();}}
  else if(t.dataset.v3Pg){S.pgDrafts[t.dataset.v3Pg]=t.value;scheduleSave();}
  else if(t.id==='v3-expression-search'){ui.v3.expressionSearch=t.value;const caret=t.selectionStart;render(true);const input=$('#v3-expression-search');input.focus();try{input.setSelectionRange(caret,caret);}catch{}}
  else if(t.name==='answer'&&t.closest('[data-form="v3-expression-check"]')&&S.expressionRun){S.expressionRun.answer=t.value;scheduleSave();}
},true);
document.addEventListener('change',e=>{
  const t=e.target;if(t.id==='v3-listen-rate'){stopAudio();ui.v3.listenRate=Number(t.value);saveListeningPreferences();}
  else if(t.id==='v3-listen-repeat'){stopAudio();ui.v3.listenRepeat=Number(t.value);saveListeningPreferences();}
  else if(t.id==='v3-compare-left'){ui.v3.compareLeft=t.value;render(true);}
  else if(t.id==='v3-compare-right'){ui.v3.compareRight=t.value;render(true);}
  else if(t.dataset.v3Goal){const doc=activeRevision(),g=doc?.goals.find(g=>g.id===t.dataset.v3Goal);if(g){g.done=t.checked;doc.updated=now();persist();render(true);}}
},true);

/* Overall workflow audit and a unified place to resume learning. */
function learningDay(value){const d=new Date(value);return Number.isNaN(d.getTime())?'':new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit'}).format(d);}
function unfinishedExpressionRun(){const r=S.expressionRun;return !!(r&&r.index<r.ids.length&&r.ids.slice(r.index).some(id=>S.expressions.some(e=>e.id===id&&!e.archived)));}
function unfinishedReviewRun(){const r=S.activeReview;return !!(r&&r.index<r.keys.length&&r.keys.slice(r.index).some(k=>reviewUnits().some(u=>u.key===k)));}
function learningOverview(){
  const today=learningDay(Date.now()),isToday=v=>learningDay(v)===today;
  const records=S.history.filter(r=>!r.sample&&isToday(r.at));
  const listening=Object.values(S.listeningPractice).flatMap(e=>e.attempts||[]).filter(a=>isToday(a.at));
  const expressions=S.expressions.flatMap(e=>e.attempts||[]).filter(a=>isToday(a.at));
  const versions=Object.values(S.revisions).flatMap(d=>d.versions||[]).filter(v=>isToday(v.at));
  const reviews=reviewUnits().flatMap(u=>u.meta.attempts||[]).filter(a=>isToday(a.at));
  return {records:records.length,listening:listening.length,expressions:expressions.length,versions:versions.length,reviews:reviews.length};
}
function todayPage(){
  ensureV3State();const stats=learningOverview(),due=reviewUnits().filter(reviewDue).length,words=S.expressions.filter(dueExpression).length;
  const drafts=Object.values(S.drafts).filter(d=>d.paper).sort((a,b)=>b.started-a.started);
  const docs=Object.values(S.revisions).filter(d=>d.exam==='junior'||d.exam==='gaokao').sort((a,b)=>new Date(b.updated)-new Date(a.updated));
  return `<section class="page compact">${pageTop('今日学习','先接着上次的内容，再安排新的练习。',goLink('选择科目','subjects','btn tiny'))}<div class="expression-topline"><div><span class="eyebrow">YOUR NEXT STEP</span><h2>${due||words?'还有 '+due+' 道错题、'+words+' 条表达到期':'今天可以从一次有重点的练习开始'}</h2><p>到期数量用于安排复习，不代表必须完成的任务量。</p></div><div class="row wrap">${goLink('复习错题','review','btn primary')}${goLink('复习表达','expressions','btn tiny')}</div></div>${unfinishedReviewRun()||unfinishedExpressionRun()?`<div class="card history-card"><h2>继续未完成的复习</h2><div class="row wrap">${unfinishedReviewRun()?goLink('继续上轮错题复习','review/session','btn primary'):''}${unfinishedExpressionRun()?goLink('继续上轮表达回忆','expressions/practice','btn primary'):''}</div></div>`:''}<h2 style="font-size:22px;margin:30px 0 18px">今天实际留下了什么</h2><div class="today-stat-grid">${[[stats.records,'份提交答卷'],[stats.listening,'次听写对照'],[stats.reviews,'次错题检查'],[stats.expressions,'次表达回忆'],[stats.versions,'个写译保存版本']].map(([n,t])=>`<div class="card today-stat"><strong>${n}</strong><span>${t}</span></div>`).join('')}</div><p class="small muted">按北京时间的当天记录统计。重复检查计作多次操作；这些数量不等于掌握程度，也不包含单纯打开页面的时间。</p><div class="today-columns"><div class="card history-card"><h2>继续答题草稿</h2>${drafts.length?drafts.map(d=>`<article class="today-resume"><div><b>${paperTitle(d.paper)}</b><p>${d.mode==='mock'?'限时模考 · 离开页面不暂停计时':'自由训练 · 文字与选项已保留'}</p></div>${goLink('继续','exam/'+d.paper.exam+'/'+d.paper.year+'/'+d.paper.month+'/'+d.paper.set+'/'+(d.mode==='mock'?'mock':'training'),'btn tiny primary')}</article>`).join(''):'<p class="muted">没有未提交的答题草稿。</p>'}</div><div class="card history-card"><h2>继续写作与翻译修改</h2>${docs.length?docs.slice(0,5).map(d=>`<article class="today-resume"><div><b>${examName(d.exam)} · ${d.kind==='writing'?'写作':'翻译'}</b><p>${d.versions.length} 个版本 · ${date(d.updated)}</p></div>${goLink('继续','workshop/'+d.id,'btn tiny primary')}</article>`).join(''):'<p class="muted">从初稿开始，保留自己的修改过程。</p>'}${goLink('全部修改记录','workshop','btn tiny')}</div></div><div class="row wrap" style="margin-top:24px">${btn('开始阅读训练','v3-quick','data-focus="reading"','primary')}${btn('开始逐句精听','v3-quick','data-focus="listening"')}${btn('开始写译修改','v3-new-workshop')}${btn('备份学习数据','export-all','','tiny')}</div></section>`;
}
const v4Home=home;
home=function(){return v4Home().replace('<div class="hero-actions">','<div class="hero-actions">'+goLink('继续今日学习','today','btn primary')).replace('AI 批改','写译修改');};
const v4Profile=profile;
profile=function(){v4Profile();$('#dialog .profile-links').insertAdjacentHTML('afterbegin',goLink('今日学习与继续进度','today','btn'));};
const v4ExpressionsPage=expressionsPage;
expressionsPage=function(sub){const html=v4ExpressionsPage(sub);if(sub==='practice'||!unfinishedExpressionRun())return html;return html.replace('<div class="expression-topline">',`<div class="card history-card"><div class="row between wrap"><span>上轮表达回忆还未完成，输入和进度已保留。</span>${goLink('继续上轮回忆','expressions/practice','btn primary tiny')}</div></div><div class="expression-topline">`);};
const v4ReviewPage=reviewPage;
reviewPage=function(sub){const html=v4ReviewPage(sub);if(sub==='session'||!unfinishedReviewRun())return html;return html.replace('<div class="review-dashboard">',`<div class="card history-card"><div class="row between wrap"><span>上轮错题复习还未完成。</span>${goLink('继续上轮复习','review/session','btn tiny primary')}</div></div><div class="review-dashboard">`);};
const v4StartExpression=startExpressionPractice;
startExpressionPractice=function(mode){if(unfinishedExpressionRun()){confirmBox('开始新一轮回忆？','上一轮尚未完成。已完成的记录会保留，未提交的当前输入与本轮队列将被新一轮替换。也可取消后选择“继续上轮回忆”。',()=>{$('#dialog').close();v4StartExpression(mode);},'开始新一轮');return;}v4StartExpression(mode);};
const v4StartReview=startReview;
startReview=function(keys){if(unfinishedReviewRun()){confirmBox('开始新一轮错题复习？','上一轮尚未完成。已完成的检查会保留，当前队列将被新一轮替换。也可取消后继续上轮复习。',()=>{$('#dialog').close();v4StartReview(keys);},'开始新一轮');return;}v4StartReview(keys);};
document.addEventListener('input',e=>{if(e.target.id==='v3-dictation'){const entry=listeningEntry(),stale=entry.checkedText&&entry.checkedText!==e.target.value.trim(),feedback=$('.listening-feedback');if(stale&&feedback&&!feedback.querySelector('.stale-feedback'))feedback.insertAdjacentHTML('afterbegin','<p class="stale-feedback">输入已修改；下方为上一次对照结果，请重新点击“检查听写”。</p>');else if(!stale)feedback?.querySelector('.stale-feedback')?.remove();}},false);
document.addEventListener('click',e=>{const el=e.target.closest('[data-action="feature"]');if(el?.dataset.feature==='ai-intro'){e.preventDefault();e.stopImmediatePropagation();newWorkshopForm();}},true);

/* Focused English platform and a complete, evidence-based reading sample. */
S.readingLessons=S.readingLessons||[];
const v5EnsureState=ensureV3State;
ensureV3State=function(){v5EnsureState();S.readingLessons=S.readingLessons||[];};
const READING_LESSONS=[
{id:'scope',name:'辨别范围扩大',text:'Several students found the weekly discussion helpful. They said that explaining their views made the main ideas clearer. The report did not compare their exam scores.',stem:'Which conclusion is supported by the report?',options:['All students improved their exam scores.','Some students found discussion useful for understanding ideas.','Weekly discussion guarantees higher marks.','Students understood every idea immediately.'],answer:1,reasons:['some 对应 several；收益是理解观点，未涉及成绩。','出现了 students，所以可以概括所有学生。','讨论有帮助，因此考试分数一定提高。','helpful 表示所有学习困难都解决了。'],reason:0,evidence:'Several students found the weekly discussion helpful.',explanations:['All 将部分人扩大为所有人，成绩变化也未被测量。','Some 与 several 对应；后一句进一步说明理解上的帮助。','guarantees 把可能的帮助改成必然的成绩提升。','every 和 immediately 都增加了原文没有的信息。'],method:'圈出数量、频率和程度词。先核对“谁、多少、在什么条件下”，再判断结果是否被扩大。',practice:{text:'Some residents used the new bus route during its first week. No data on later use are available.',stem:'Which statement stays within the evidence?',options:['Every resident now travels by bus.','Some residents tried the route in its first week.','The route will remain popular for years.'],answer:1,explain:'保留 some 和 first week，不把短期观察推成长期结论。'},transfer:{text:'In one small trial, a reminder helped a few learners return to unfinished exercises. The researchers have not tested whether it improves long-term retention.',stem:'What can be concluded?',options:['Reminders improve long-term memory for all learners.','The trial proves that reminders always work.','A reminder helped some learners resume exercises in this trial.'],answer:2,explain:'a few、one small trial 与 return to exercises 都保留了；长期记忆尚未检验。'}},
{id:'contrast',name:'读懂转折后的限制',text:'Digital tools can make information easier to find. However, whether learners understand it depends on what they do with that information. Comparing examples and explaining an idea may require further effort.',stem:'What does the writer emphasise?',options:['Finding information guarantees understanding.','Digital tools have no value.','Easy access alone does not ensure understanding.','Learners should avoid comparing examples.'],answer:2,reasons:['第一句是全文唯一观点。','However 后补充了理解所需的条件，限制了第一句的作用。','出现 effort，说明工具完全没有帮助。','may 表示比较例子没有意义。'],reason:1,evidence:'whether learners understand it depends on what they do with that information.',explanations:['将获取信息与理解混为一谈。','原文承认工具便于查找信息，没有否定全部价值。','保留前句的帮助，也保留后句对理解的限制。','最后一句提出需要投入精力，没有要求回避比较。'],method:'把转折前后的意思分别写出来，再确定后句是在否定、限制，还是补充条件。不要只抓一个关键词。',practice:{text:'The app provides useful explanations. However, students still need to test whether they can solve a new problem without hints.',stem:'Which summary reflects both sentences?',options:['Explanations help, but independent performance still needs checking.','Useful explanations make independent practice unnecessary.','The app has no useful explanations.'],answer:0,explain:'既保留 useful explanations，也保留 still need 的限制。'},transfer:{text:'A short summary may help readers recall the topic. Nevertheless, distinguishing the author’s claim from an example requires careful reading of the passage itself.',stem:'Which view does the author support?',options:['A summary replaces careful reading.','A summary can help recall, while some judgments still require the passage.','Summaries never help readers.'],answer:1,explain:'转折保留摘要的有限作用，强调某些判断仍需阅读原文。'}},
{id:'paraphrase',name:'核对同义转述',text:'The community centre allows local people to reach essential services within a short walk of their homes. Its purpose is to reduce the time residents spend on everyday journeys.',stem:'Which statement best restates the main information?',options:['All services are provided inside each home.','Residents can conveniently access basic services nearby.','Residents no longer travel for any purpose.','Only medical services are available.'],answer:1,reasons:['within a short walk 对应 nearby / conveniently；essential 对应 basic。','出现 homes，表示服务就在每户屋内。','reduce the time 表示完全不用出行。','essential services 只能表示医疗。'],reason:0,evidence:'reach essential services within a short walk of their homes.',explanations:['within a short walk 不等于 inside each home，all 也缺乏依据。','动作、对象和距离条件都与原文对应。','reduce 与 eliminate 不同；any purpose 扩大了范围。','原文没有 only，也没有将服务限定为医疗。'],method:'核对主语、动作、对象与条件。词语相似不是依据；意思对应且没有增减关键条件，才是可靠转述。',practice:{text:'The library extended its opening hours so that people with daytime jobs could visit after work.',stem:'Which statement preserves the meaning?',options:['The library is now open all night.','Only people with jobs can enter the library.','Longer opening hours make after-work visits possible.'],answer:2,explain:'extended 对应 longer；保留了 after work，没有增加整夜或仅限上班族。'},transfer:{text:'The course asks learners to explain a new concept in their own words rather than repeat the textbook sentence.',stem:'What does the course encourage?',options:['Expressing an idea using one’s own wording.','Memorising the exact textbook sentence.','Changing the concept into a different claim.'],answer:0,explain:'in their own words 对应 own wording；表达方式变化，概念本身不能改变。'}}
];
function readingRun(){return S.readingLessonRun;}
function readingLessonPage(){
 const run=readingRun(),lesson=run&&READING_LESSONS.find(l=>l.id===run.lesson);
 if(!lesson)return `<section class="page compact">${pageTop('阅读方法训练','每次解决一个具体问题，再用新材料检查。',goLink('返回今日学习','today','btn tiny'))}<div class="resource-grid">${READING_LESSONS.map(l=>`<article class="card resource-card"><span class="badge">原创教学样例</span><h2>${l.name}</h2><p>${l.method}</p>${btn('开始这一项','v5-start-reading',`data-id="${l.id}"`,'primary tiny')}</article>`).join('')}</div><p class="small muted">这些短材料用于演示教学流程，不是标准化能力测评或真题成绩。</p></section>`;
 const stages=['独立作答','解释依据','针对性练习','换题验证','本轮建议'];
 let body='';
 if(run.stage===0){body=`<h2>${lesson.stem}</h2><div class="reading-teaching-source">${esc(lesson.text)}</div><form data-form="v5-reading"><div class="question-options">${lesson.options.map((o,i)=>`<label class="option"><input type="radio" name="answer" value="${i}" required ${String(run.answer)===String(i)?'checked':''}><span>${'ABCD'[i]}. ${o}</span></label>`).join('')}</div><label class="form-field"><span>你根据哪句话作出判断？（可选，自己组织表达）</span><textarea name="note" maxlength="1200" placeholder="写下原文线索，以及它怎样支持你的选择。">${esc(run.note||'')}</textarea></label><button class="btn primary" type="submit">保留选择，检查推理</button></form>`;}
 else if(run.stage===1){body=`<h2>答案之外，再核对一次理由</h2><div class="reading-teaching-source">${esc(lesson.text)}</div><p>你的选择：${'ABCD'[run.answer]}。${run.answer===lesson.answer?'选项与参考一致，接着检查推理是否成立。':'先保留原来的判断，下面检查关键依据。'}</p>${run.reasonChecked?`<div class="reference"><h3>${run.reason===lesson.reason?'本次理由选择正确':'本次理由仍需调整'}</h3><p>参考理由：${lesson.reasons[lesson.reason]}</p><p>关键原文：${esc(lesson.evidence)}</p></div><div class="option-audit">${lesson.options.map((o,i)=>`<p><b>${'ABCD'[i]}${i===lesson.answer?' ✓':''}.</b> ${esc(lesson.explanations[i])}</p>`).join('')}</div><div class="hint-box"><b>下次怎样检查</b><p>${lesson.method}</p></div>${run.note?`<details><summary>回看我写的理由</summary><p>${esc(run.note)}</p><p class="small muted">自由表述保留供你对照，不做自动语义判分。</p></details>`:''}${btn('按这个方法练一题','v5-reading-next','','primary')}`:`<form data-form="v5-reading-reason"><p>下面哪一种理由真正能支撑答案？</p>${lesson.reasons.map((r,i)=>`<label class="option"><input type="radio" name="reason" value="${i}" required><span>${esc(r)}</span></label>`).join('')}<button class="btn primary" type="submit">对照理由与选项</button></form>`}`;}
 else if(run.stage===2||run.stage===3){const task=run.stage===2?lesson.practice:lesson.transfer,key=run.stage===2?'practice':'transfer';body=`<span class="badge">${run.stage===2?'针对性练习 · 可以回看方法':'新材料验证 · 作答前收起方法'}</span><h2>${task.stem}</h2><div class="reading-teaching-source">${esc(task.text)}</div>${run.stage===2?`<details><summary>需要时回看方法</summary><p>${lesson.method}</p></details>`:''}${run[key+'Checked']?`<div class="reference"><h3>${run[key]===task.answer?'本次选择正确':'本次选择还需调整'}</h3><p>你的选择：${'ABCD'[run[key]]}；参考选择：${'ABCD'[task.answer]}。</p><p>${task.explain}</p></div>${btn(run.stage===2?'换一段材料验证':'查看本轮建议','v5-reading-next','','primary')}`:`<form data-form="v5-reading-task">${task.options.map((o,i)=>`<label class="option"><input type="radio" name="answer" value="${i}" required><span>${'ABCD'[i]}. ${esc(o)}</span></label>`).join('')}<button class="btn primary" type="submit">保存并对照</button></form>`}`;}
 else{const passed=run.transfer===lesson.transfer.answer,reason=run.reason===lesson.reason;body=`<h2>${passed?'这次新材料判断正确':'下一次仍应练习这个问题'}</h2><p>${reason?'本轮理由选择正确。':'本轮理由选择有偏差，建议先回看证据与选项的对应。'}${passed?'你在本轮新材料中作出了正确选择，仍需后续材料继续验证。':'新材料未答对，下一项建议继续练习“'+lesson.name+'”。'}</p><div class="hint-box">${lesson.method}</div><p>原题：${run.answer===lesson.answer?'正确':'需调整'} · 理由检查：${reason?'正确':'需调整'} · 针对性练习：${run.practice===lesson.practice.answer?'正确':'需调整'} · 换题验证：${passed?'正确':'需调整'}</p><div class="row wrap">${btn('选择下一项训练','v5-reading-library','','primary')}${goLink('返回今日学习','today','btn tiny')}</div>`;}
 return `<section class="page compact"><div class="teaching-shell">${pageTop(lesson.name,'作答与理由分别记录，先检查方法，再更换材料。',goLink('退出并保留进度','today','btn tiny'))}<div class="reading-lesson-steps">${stages.map((s,i)=>`<span class="${run.stage===i?'current':''}">${i+1} ${s}</span>`).join('')}</div><div class="card history-card reading-lesson-body">${body}</div></div></section>`;
}
header=function(){const part=route.split('/')[0];$('#navigation').innerHTML=`<nav class="nav" aria-label="主要导航">${[['今日学习','today'],['练习','subjects'],['复习','review'],['积累','expressions'],['笔记','notes']].map(([label,path])=>`<a href="#/${path}" class="${part===path||path==='review'&&part==='mistakes'||path==='expressions'&&part==='vocabulary'?'active':''}">${label}</a>`).join('')}<span class="divider"></span><button class="icon-button" data-action="theme" aria-label="切换明暗主题">${icon(S.theme==='dark'?'sun':'moon')}</button><button class="avatar" data-action="profile" aria-label="个人学习空间">${esc(S.profile.emoji)}</button></nav>`;};
home=function(){return `<section class="hero"><h1>得言</h1><p class="tagline">围绕问题练习，把理解带到下一题</p><div class="hero-actions">${goLink('进入今日学习','today','btn primary')}${goLink('体验阅读方法训练','reading-lesson','btn')}</div><div class="learning-entry-grid">${[['阅读方法','reading-lesson','找依据，辨转述，再换题验证'],['整卷与专项','subjects','四级、六级与考研英语'],['写译修改','workshop','保留初稿，检查修改目标'],['词汇与表达','expressions','带着语境积累，主动回忆']].map(([t,path,d])=>`<a href="#/${path}"><strong>${t}</strong><small>${d}</small></a>`).join('')}</div><p class="hero-footnote">本地交互原型 · 原创样例与录屏节选</p></section>`;};
function schoolCatalog(track, grade='') {
  const params = new URLSearchParams({track});
  if (grade) params.set('q', grade);
  return '/learn/courses?' + params.toString();
}
subjects = function() {
  const track = deyanExamTrack();
  const catalog = {
    junior: [
      ['七年级','在社团、读书会和同桌的对话里练习。'],
      ['八年级','读懂计划的变化，把校园故事讲清楚。'],
      ['九年级','找出阅读证据，用英语解释和建议。']
    ],
    gaokao: [
      ['高考真题模拟','从公开卷选题，或上传自己的试卷。','/learn/banks/papers?stage=senior'],
      ['高考专项','按题型练习、分享资料，查看大家的作答。','/learn/banks/specials?stage=senior']
    ]
  };
  return `<section class="page compact deyan-exam-catalog">
    ${pageTop('分学段练习','选择年级或题型，找到适合今天的一节练习。')}
    <nav class="deyan-track-tabs" aria-label="选择学段">
      ${[['','全部'],...DEYAN_EXAM_TRACKS].map(([id,label])=>`<a href="#/subjects${id?'/'+id:''}" ${(track||'')===id?'aria-current="page"':''}>${label}</a>`).join('')}
    </nav>
    ${DEYAN_EXAM_TRACKS.filter(([id])=>!track||track===id).map(([id,label,glyph])=>`<section class="deyan-track">
      <h2>${icon(glyph)}${label}</h2><div class="deyan-track-cards">
        ${catalog[id].map(([title,desc,path])=>`<article class="card deyan-track-card"><h3>${title}</h3><p>${desc}</p>
          <a class="btn primary tiny" href="${path||schoolCatalog(label,title)}">${path?'进入练习':'查看'+title+'课程'}</a></article>`).join('')}
      </div><p class="deyan-track-note"><a href="${schoolCatalog(label)}">查看全部${label}课程 ${icon('arrow')}</a>${id==='junior'?'<a href="/learn/banks/papers?stage=junior">试卷题库</a><a href="/learn/banks/specials?stage=junior">专项题库</a>':''}</p>
    </section>`).join('')}
  </section>`;
};
const v5LocalFeedback=localFeedback;
localFeedback=function(text,kind,image){if(image)return {score:null,text:'手写稿已保存，尚待识别与人工或模型审核。'};return {score:null,text:'已保存 '+wordCount(text)+' 个英文词。请检查任务回应、信息准确性、句子关系与表达，再进入修改工作台保留二稿。'};};
const v5CreateRecord=createRecord;
createRecord=function(p,d,sample=false){const r=v5CreateRecord(p,d,sample);r.writingScore=null;r.translationScore=null;r.total=null;r.pending=true;return r;};
result=function(r){if(!r)return missing();const attempted=Object.keys(r.answers).filter(id=>r.answers[id]!==''&&r.answers[id]!==undefined),correct=attempted.filter(id=>isCorrect(id,r.answers,r.paper)).length;return `<section class="page compact">${pageTop('本次练习记录',paperTitle(r.paper)+' · '+recordModeLabel(r),goLink('全部记录','history/'+r.paper.exam,'btn tiny'))}<div class="card history-card"><h2>已答 ${attempted.length} 道客观题，参考答案一致 ${correct} 道</h2><p>写作 ${wordCount(r.writing)} 词 · 翻译 ${wordCount(r.translation)} 词。写译保留内容与检查反馈，不提供演示分数或整卷总分。</p><div class="row wrap">${goLink('查看答卷与写译反馈','analysis/'+r.id,'btn primary')}${goLink('阅读证据复盘','analysis/'+r.id+'/reading','btn')}${btn('整理已答错题','v2-collect-record',`data-id="${r.id}"`,'tiny')}${goLink('练习阅读方法','reading-lesson','btn tiny')}</div></div></section>`;};
historyPage=function(){const rows=S.history.filter(r=>r.paper.exam===ui.exam&&!r.sample);return `<section class="page compact">${pageTop(examName(ui.exam)+'练习记录','按实际作答与参考答案核对；旧版演示分数也不再展示。',goLink('返回练习','subjects'))}${rows.map(r=>{const ids=Object.keys(r.answers).filter(id=>r.answers[id]!==undefined&&r.answers[id]!==''),correct=ids.filter(id=>isCorrect(id,r.answers,r.paper)).length;return `<article class="card history-card"><h2>${paperTitle(r.paper)}</h2><p>${date(r.at)} · ${recordModeLabel(r)} · ${r.assisted?'使用过辅助':'无辅助记录'} · ${r.complete?'完整作答':'未完整作答'}</p><p>已答客观题 ${ids.length} 道，参考一致 ${correct} 道；写译内容单独查看。</p>${goLink('查看记录','result/'+r.id,'btn tiny primary')}</article>`;}).join('')||empty('还没有练习记录','完成一次练习后，在这里查看答案与修改过程。',goLink('开始练习','subjects','btn primary'))}</section>`;};
const v5AnswerSheet=answerSheet;
answerSheet=function(review,r){return v5AnswerSheet(review,r).replace(/本次练习参考分：[^<]*/,'本次答卷 · 参考答案对照');};
const v5ReviewPage=reviewPage;
reviewPage=function(sub){const html=v5ReviewPage(sub);return sub==='session'?html:html.replace('<div class="review-dashboard">',`<div class="row wrap" style="margin-bottom:20px">${goLink('复习队列','review','btn primary tiny')}${goLink('收藏与错题合集','mistakes','btn tiny')}</div><div class="review-dashboard">`);};
const v5TodayPage=todayPage;
todayPage=function(){const html=v5TodayPage(),run=readingRun(),last=S.readingLessons[S.readingLessons.length-1];return html.replace('<div class="expression-topline">',`<div class="card history-card"><h2>下一项阅读训练</h2><p>${run&&run.stage<4?'上轮阅读方法训练尚未完成，可以继续原来的进度。':last?'上轮“'+esc(READING_LESSONS.find(l=>l.id===last.lesson)?.name||'阅读')+'”换题验证'+(last.transferCorrect?'选择正确，可选择下一项继续检查。':'未通过，建议继续该方法训练。'):'先选择一种具体阅读问题，完成一轮作答与换题验证。'}</p>${goLink(run&&run.stage<4?'继续阅读训练':'选择阅读方法','reading-lesson','btn primary tiny')}</div><div class="expression-topline">`);};
document.addEventListener('click',e=>{const el=e.target.closest('[data-action]');if(!el||!el.dataset.action.startsWith('v5-'))return;e.preventDefault();e.stopImmediatePropagation();const d=el.dataset;if(d.action==='v5-start-reading'){S.readingLessonRun={lesson:d.id,stage:0,started:now(),answer:null,note:''};persist();navigate('reading-lesson');render();}if(d.action==='v5-reading-next'){const run=readingRun();run.stage++;if(run.stage===4){const lesson=READING_LESSONS.find(l=>l.id===run.lesson);S.readingLessons.push({lesson:run.lesson,at:now(),answerCorrect:run.answer===lesson.answer,reasonCorrect:run.reason===lesson.reason,practiceCorrect:run.practice===lesson.practice.answer,transferCorrect:run.transfer===lesson.transfer.answer});}persist();render();}if(d.action==='v5-reading-library'){S.readingLessonRun=null;persist();render();}},true);
document.addEventListener('submit',e=>{const form=e.target,kind=form.dataset.form;if(!['v5-reading','v5-reading-reason','v5-reading-task'].includes(kind))return;e.preventDefault();e.stopImmediatePropagation();const f=Object.fromEntries(new FormData(form)),run=readingRun();if(kind==='v5-reading'){run.answer=Number(f.answer);run.note=f.note;run.stage=1;}else if(kind==='v5-reading-reason'){run.reason=Number(f.reason);run.reasonChecked=true;}else{const key=run.stage===2?'practice':'transfer';run[key]=Number(f.answer);run[key+'Checked']=true;}persist();render();},true);
document.addEventListener('input',e=>{const f=e.target.closest('[data-form="v5-reading"]');if(f&&readingRun()){if(e.target.name==='note')readingRun().note=e.target.value;if(e.target.name==='answer')readingRun().answer=Number(e.target.value);scheduleSave();}},true);

/* Reading task space: local updates, explicit reasoning, controlled experiments. */
const LABS={
scope:{suspect:'All students found the weekly discussion helpful.',chunks:['All students','found','the weekly discussion helpful.'],fault:0,why:'原文 several 只覆盖部分学生；All 将范围扩大。',repair:['All students','Some students','No students'],before:'',after:' found the weekly discussion helpful.',repairAnswer:1,changed:'All students found the weekly discussion helpful.',changedSource:'All students found the weekly discussion helpful. They said that explaining their views made the main ideas clearer.',experiment:['现在有依据','仍然没有依据'],experimentAnswer:0,experimentWhy:'当原文的范围改为 All students，原先有问题的 All 才获得支持；仍不能据此推断考试成绩。'},
contrast:{suspect:'Easy access always ensures understanding.',chunks:['Easy access','always ensures','understanding.'],fault:1,why:'原文 depends on 补充了条件，always ensures 把有条件的过程改为必然结果。',repair:['always ensures','alone does not ensure','makes no contribution to'],before:'Easy access ',after:' understanding.',repairAnswer:1,changed:'Easy access guarantees understanding.',changedSource:'Digital tools make information easier to find. In this simplified scenario, access to the information is sufficient for learners to understand it.',experiment:['在修改后的情境中有依据','在修改后的情境中仍无依据'],experimentAnswer:0,experimentWhy:'仅在这个人为设定的情境中，sufficient 支持 guarantees。这不是对现实学习规律的断言；实验要求随证据更新判断。'},
paraphrase:{suspect:'Residents can access services inside every home.',chunks:['Residents','can access services','inside every home.'],fault:2,why:'within a short walk 表示附近步行可达，不等于服务进入每一户屋内。',repair:['inside every home','within a short walk','only at hospitals'],before:'Residents can access services ',after:'.',repairAnswer:1,changed:'Residents can access services inside every home.',changedSource:'In this imagined community, essential services are delivered inside every home. Residents do not need to leave their homes to receive these services.',experiment:['在修改后的原文中成立','在修改后的原文中不成立'],experimentAnswer:0,experimentWhy:'地点条件已由步行可达改成入户提供，原先不成立的 inside every home 现在有依据。只根据本段证据判断。'}
};
const LAB_STEPS=['独立判断','干扰项侦探','最小改动','条件实验','新材料验证','本轮回顾'];
ui.v6={panel:'',mobile:'task'};
function labRun(){return S.readingLab;}
function labParts(){const r=labRun();return {r,l:READING_LESSONS.find(l=>l.id===r?.lesson),x:LABS[r?.lesson]};}
function labOption(name,value,label,selected){return `<label class="lab-option"><input type="radio" name="${name}" value="${value}" ${String(selected)===String(value)?'checked':''} required><span>${esc(label)}</span></label>`;}
function labFeedback(correct,text){return `<div class="lab-feedback ${correct?'good':'adjust'}" role="status"><strong>${correct?'这次判断有依据':'再核对这个条件'}</strong><p>${esc(text)}</p></div>`;}
function labTask(){
 const {r,l,x}=labParts();if(!r||!l)return '';
 if(r.stage===5){const confidentWrong=r.confidence==='evidence'&&r.answer!==l.answer,passed=r.transfer===l.transfer.answer;return `<span class="eyebrow">REVIEW THE DECISIONS</span><h2>把本轮判断带到下一题</h2><p>${confidentWrong?'你原先很有把握但选择有偏差，建议优先复查自己的依据。':r.confidence==='guess'?'原题主要靠猜，答对也值得回看理由。':'将判断与依据分别记录，有助于回看自己的思路。'}</p><div class="lab-outcomes">${[['原题',r.answer===l.answer],['定位错误片段',r.detective===x.fault],['最小改动',r.repair===x.repairAnswer],['条件实验',r.experiment===x.experimentAnswer],['新材料',passed]].map(([t,v])=>`<div><span>${t}</span><b>${v?'本次正确':'需再练习'}</b></div>`).join('')}</div><p>${passed?'本次新材料选择正确；这是一条练习记录，不等于已经稳定掌握。':'新材料仍有偏差，下一步建议继续练习“'+l.name+'”。'}</p><div class="lab-method">${l.method}</div>${r.note?`<details><summary>回看自己的解释</summary><p>${esc(r.note)}</p><small>自由解释不自动语义判分。</small></details>`:''}<div class="lab-actions">${btn('选择其他问题','v6-library','','primary')}${goLink('返回今日学习','today','btn')}</div>`;}
 const done=!!r.checked[r.stage];let html='';
 if(r.stage===0){html=`<span class="eyebrow">FIRST DECISION</span><h2>${l.stem}</h2><form data-form="v6-answer">${l.options.map((o,i)=>labOption('answer',i,'ABCD'[i]+'. '+o,r.answer)).join('')}<fieldset class="lab-confidence"><legend>这次选择主要依据什么？</legend>${[['evidence','有明确依据'],['elimination','排除后选择'],['guess','主要靠猜']].map(([v,t])=>labOption('confidence',v,t,r.confidence)).join('')}</fieldset><label class="form-field"><span>用一句话解释你的依据（可选）</span><textarea name="note" maxlength="1200" placeholder="原文中的哪一条信息支持你的判断？">${esc(r.note||'')}</textarea></label><button class="btn primary" type="submit">保存判断，开始侦探任务</button></form>`;}
 if(r.stage===1){html=`<span class="eyebrow">DISTRACTOR DETECTIVE</span><h2>哪个片段改变了原文的意思？</h2><p>点击最需要检查的一处，再核对它改变了什么。</p><form data-form="v6-task">${x.chunks.map((c,i)=>labOption('choice',i,c,r.detective)).join('')}${done?labFeedback(r.detective===x.fault,x.why):'<button class="btn primary" type="submit">核对这个片段</button>'}</form>${done?`<details class="lab-audit"><summary>展开原题的逐项解析</summary>${l.explanations.map((t,i)=>`<p><b>${'ABCD'[i]}${i===l.answer?' ✓':''}</b> ${esc(t)}</p>`).join('')}</details>`:''}`;}
 if(r.stage===2){html=`<span class="eyebrow">CHANGE ONE PART</span><h2>只改一处，让句子有依据</h2><p>保留其他部分，只替换标出的短语。</p><div class="lab-repair">${esc(x.before)}<mark>${esc(x.repair[Number.isInteger(r.repair)?r.repair:0])}</mark>${esc(x.after)}</div><form data-form="v6-task">${x.repair.map((c,i)=>labOption('choice',i,c,r.repair)).join('')}${done?labFeedback(r.repair===x.repairAnswer,'参考修改：'+x.before+x.repair[x.repairAnswer]+x.after+' 核对这处替换是否恢复原文条件。'):'<button class="btn primary" type="submit">核对修改</button>'}</form><p class="small muted">本题只核对提供的替换方案；其他合理改写不在此自动判分。</p>`;}
 if(r.stage===3){html=`<span class="eyebrow">WHEN THE EVIDENCE CHANGES</span><h2>原文条件变化后，判断要不要变？</h2><p>这是一个人为修改的情境，请点击左侧“变化后”阅读新条件。</p><blockquote>${esc(x.changed)}</blockquote><form data-form="v6-task">${x.experiment.map((c,i)=>labOption('choice',i,c,r.experiment)).join('')}${done?labFeedback(r.experiment===x.experimentAnswer,x.experimentWhy):'<button class="btn primary" type="submit">检查新判断</button>'}</form>`;}
 if(r.stage===4){html=`<span class="eyebrow">FRESH MATERIAL</span><h2>${l.transfer.stem}</h2><p class="small muted">本题使用另一段材料。提交前收起方法提示。</p><form data-form="v6-task">${l.transfer.options.map((o,i)=>labOption('choice',i,'ABCD'[i]+'. '+o,r.transfer)).join('')}${done?labFeedback(r.transfer===l.transfer.answer,l.transfer.explain):'<button class="btn primary" type="submit">保存并检查</button>'}</form>`;}
 if(done)html=html.replaceAll('type="radio"','type="radio" disabled');
 if(done)html+=`<div class="lab-actions">${btn(r.stage===4?'查看本轮回顾':'继续下一项','v6-next','','primary')}</div>`;
 return html;
}
function labSource(){const {r,l,x}=labParts();const text=r.stage===4?l.transfer.text:r.stage===3&&r.sourceChanged?x.changedSource:l.text;return `<div class="lab-source-head"><strong>${r.stage===4?'新材料':r.stage===3?'条件变化实验':'原始材料'}</strong><span class="badge">原创教学样例</span></div>${r.stage===3?`<div class="segmented">${btn('原始条件','v6-source','data-changed="false"','tiny '+(!r.sourceChanged?'primary':''))}${btn('变化后','v6-source','data-changed="true"','tiny '+(r.sourceChanged?'primary':''))}</div>`:''}<article class="lab-source-text">${text.split(/(?<=[.!?])\s+/).map((sentence,i)=>`<section><p>${esc(sentence)}</p><button data-action="v6-evidence" data-index="${i}" class="text-link">${r.evidence?.includes(sentence)?'✓ 已标记依据':'标记这句为依据'}</button></section>`).join('')}</article><div class="lab-source-foot">标记帮助保留判断过程，不自动证明选项正确。</div>`;}
function labPanel(){const {r,l}=labParts();if(ui.v6.panel==='evidence')return `<h3>我的判断依据</h3>${r.evidence?.length?r.evidence.map(t=>`<blockquote>${esc(t)}</blockquote>`).join(''):'<p>在正文中标记一句话，再解释它与选项的关系。</p>'}<label class="form-field"><span>我的解释</span><textarea id="v6-note" maxlength="1200">${esc(r.note||'')}</textarea></label><p class="small muted">原始材料和变化后材料的标记均保留，回看时请核对条件。</p>`;return `<h3>需要时再展开提示</h3>${r.stage===4&&!r.checked[4]?'<p>新材料验证提交前不展开方法。可以返回正文核对条件。</p>':`<p>${l.method}</p><p>依次核对主语、动作、对象、范围与条件，尤其留意选项增加的信息。</p>`}`;}
function readingLabPage(){
 const {r,l}=labParts();if(!r||!l)return `<section class="page compact">${pageTop('阅读任务空间','选一个问题，连续完成判断、修复与新材料验证。',goLink('返回今日学习','today'))}<div class="resource-grid">${READING_LESSONS.map(l=>`<article class="card resource-card"><span class="badge">约一轮短练习 · 原创材料</span><h2>${l.name}</h2><p>${l.method}</p>${btn('进入任务空间','v6-start',`data-id="${l.id}"`,'primary')}</article>`).join('')}</div></section>`;
 return `<section class="page lab-page">${pageTop(l.name,'同一任务内完成学习，输入与步骤自动保留。',goLink('退出并保留','today','btn tiny'))}<div id="lab-steps" class="reading-lesson-steps">${LAB_STEPS.map((t,i)=>`<span class="${r.stage===i?'current':''}">${i+1} ${t}</span>`).join('')}</div><div class="lab-mobile-tabs" role="group" aria-label="阅读区域切换">${btn('正文','v6-mobile','data-view="source"','tiny')}${btn('任务','v6-mobile','data-view="task"','tiny primary')}</div><div class="lab-space ${ui.v6.panel?'with-panel':''}" data-mobile="${ui.v6.mobile}"><section class="card lab-source" aria-label="阅读正文">${labSource()}</section><section class="card lab-task" aria-label="当前学习任务" tabindex="-1">${labTask()}</section><aside class="card lab-panel" ${ui.v6.panel?'':'hidden'} aria-label="学习辅助"><div class="row between"><span>学习辅助</span>${btn('关闭','v6-panel','data-panel=""','tiny')}</div><div id="lab-panel-body">${labPanel()}</div></aside></div><div class="lab-toolbar"><div class="row">${btn('我的依据','v6-panel','data-panel="evidence"','tiny')}${btn('提示','v6-panel','data-panel="hint"','tiny')}${btn('积累表达','v6-expression','','tiny')}</div><span id="lab-save" role="status" aria-live="polite">已保存进度</span></div></section>`;
}
function updateLab({source=false,focus=false}={}){const {r}=labParts();const task=$('.lab-task');if(!task)return;task.innerHTML=labTask();$('#lab-steps').innerHTML=LAB_STEPS.map((t,i)=>`<span class="${r.stage===i?'current':''}">${i+1} ${t}</span>`).join('');if(source)$('.lab-source').innerHTML=labSource();$('#lab-panel-body').innerHTML=labPanel();persist();if(focus)task.focus({preventScroll:true});}
const v6Today=todayPage;
todayPage=function(){const html=v6Today().replace(/<div class="card history-card"><h2>下一项阅读训练<\/h2>[\s\S]*?<\/div>/,''),r=labRun(),last=S.readingLabHistory?.at(-1);return html.replace('<div class="expression-topline">',`<div class="card history-card"><h2>阅读任务空间</h2><p>${r&&r.stage<5?'继续上轮的“'+esc(READING_LESSONS.find(l=>l.id===r.lesson)?.name||'阅读任务')+'”。':last?'上轮新材料'+(last.transferCorrect?'选择正确，建议换一种阅读问题继续练习。':'未通过，建议继续检查同类条件。'):'通过找错、最小修改与条件变化，检查自己的判断。'}</p>${goLink(r&&r.stage<5?'继续阅读任务':'进入阅读任务空间','reading-lab','btn primary tiny')}</div><div class="expression-topline">`);};
const v6Home=home;home=function(){return v6Home().replaceAll('reading-lesson','reading-lab').replace('体验阅读方法训练','体验干扰项侦探').replace('找依据，辨转述，再换题验证','找错、改一处，再改变条件验证');};
document.addEventListener('click',e=>{const el=e.target.closest('[data-action]'),d=el?.dataset;if(!d?.action.startsWith('v6-'))return;e.preventDefault();e.stopImmediatePropagation();const {r,l,x}=labParts();
 if(d.action==='v6-start'){S.readingLab={lesson:d.id,stage:0,checked:{},answer:null,confidence:'',note:'',evidence:[],started:now()};ui.v6.panel='';ui.v6.mobile='task';persist();render();}
 if(d.action==='v6-next'){if(!r.checked[r.stage])return;r.stage++;ui.v6.panel='';ui.v6.mobile='task';$('.lab-panel').hidden=true;$('.lab-space').classList.remove('with-panel');if(r.stage===5){S.readingLabHistory=S.readingLabHistory||[];S.readingLabHistory.push({lesson:r.lesson,at:now(),answerCorrect:r.answer===l.answer,confidence:r.confidence,detectiveCorrect:r.detective===x.fault,repairCorrect:r.repair===x.repairAnswer,experimentCorrect:r.experiment===x.experimentAnswer,transferCorrect:r.transfer===l.transfer.answer});}updateLab({source:true,focus:true});}
 if(d.action==='v6-library'){S.readingLab=null;persist();render();}
 if(d.action==='v6-source'){r.sourceChanged=d.changed==='true';$('.lab-source').innerHTML=labSource();persist();}
 if(d.action==='v6-evidence'){const text=r.stage===4?l.transfer.text:r.stage===3&&r.sourceChanged?x.changedSource:l.text,sentence=text.split(/(?<=[.!?])\s+/)[Number(d.index)];const index=r.evidence.indexOf(sentence);if(index<0)r.evidence.push(sentence);else r.evidence.splice(index,1);const top=$('.lab-source').scrollTop;$('.lab-source').innerHTML=labSource();$('.lab-source').scrollTop=top;$('#lab-panel-body').innerHTML=labPanel();persist();}
 if(d.action==='v6-panel'){const previous=ui.v6.panel;ui.v6.panel=d.panel;$('.lab-panel').hidden=!d.panel;$('.lab-space').classList.toggle('with-panel',!!d.panel);$('#lab-panel-body').innerHTML=labPanel();if(d.panel)$('.lab-panel button').focus({preventScroll:true});else $('.lab-toolbar [data-panel="'+previous+'"]')?.focus({preventScroll:true});}
 if(d.action==='v6-mobile'){ui.v6.mobile=d.view;$('.lab-space').dataset.mobile=d.view;$$('.lab-mobile-tabs button').forEach(b=>b.classList.toggle('primary',b.dataset.view===d.view));}
 if(d.action==='v6-expression')expressionForm({expression:'',context:r.stage===4?l.transfer.text:l.text,tag:'阅读',label:l.name+' · 阅读任务空间',route:'reading-lab'});
},true);
document.addEventListener('submit',e=>{const form=e.target,kind=form.dataset.form;if(!['v6-answer','v6-task'].includes(kind))return;e.preventDefault();e.stopImmediatePropagation();const f=Object.fromEntries(new FormData(form)),{r}=labParts();if(kind==='v6-answer'){r.answer=Number(f.answer);r.confidence=f.confidence;r.note=f.note;r.checked[0]=true;r.stage=1;updateLab({focus:true});}else{const key=['','detective','repair','experiment','transfer'][r.stage];r[key]=Number(f.choice);r.checked[r.stage]=true;updateLab({focus:true});}},true);
document.addEventListener('input',e=>{const r=labRun();if(!r)return;const t=e.target;if(t.id==='v6-note'||t.name==='note'&&t.closest('[data-form="v6-answer"]')){r.note=t.value;const other=t.id==='v6-note'?$('.lab-task textarea[name="note"]'):$('#v6-note');if(other)other.value=t.value;}else if(t.closest('[data-form="v6-answer"]')&&['answer','confidence'].includes(t.name))r[t.name]=t.name==='answer'?Number(t.value):t.value;else return;scheduleSave();if($('#lab-save'))$('#lab-save').textContent='输入已保留 · 自动保存';},true);

const v6Result=result;result=function(r){return v6Result(r).replaceAll('reading-lesson','reading-lab');};

/* A reading activity should be understandable without learning game rules. */
const SIMPLE_READING={scope:{title:'讨论有帮助，就一定能提分吗？',meaning:'原文只说部分学生觉得讨论有帮助，而且帮助体现在理解观点。报告没有比较考试成绩。'},contrast:{title:'查到信息，就等于理解了吗？',meaning:'工具方便查找信息，但能否理解，还取决于学生怎样处理这些信息。'},paraphrase:{title:'服务就在附近，是什么意思？',meaning:'基本服务步行一小段路就能到达，意思是方便、就近获得服务，不是每项服务都送进家中。'}};
function simpleRun(){const r=S.readingLab;return r?.simple?r:null;}
function simpleTask(){const r=simpleRun(),l=READING_LESSONS.find(l=>l.id===r?.lesson);if(!r||!l)return '';
 if(r.stage===0||r.stage===2&&!r.transferChecked){const task=r.stage===2?l.transfer:l,answer=r.stage===2?r.transfer:r.answer;return `<span class="eyebrow">${r.stage===0?'先读，再选':'换一段材料试试'}</span><h2>${task.stem}</h2><p class="small muted">读旁边的短文，选择原文能够支持的一项。</p><form id="simple-reading-form" data-form="v7-answer">${task.options.map((o,i)=>labOption('answer',i,'ABCD'[i]+'. '+o,answer)).join('')}</form>`;}
 if(r.stage===1){const correct=r.answer===l.answer;return `<h2>${correct?'你选对了。看看依据在哪里':'这次应该选 '+ 'ABCD'[l.answer]+'。看看原文怎样说'}</h2><div class="simple-answer">你的选择：${'ABCD'[r.answer]}<br>参考答案：${'ABCD'[l.answer]}. ${esc(l.options[l.answer])}</div><p>${SIMPLE_READING[l.id].meaning}</p><div class="simple-why"><strong>为什么这项成立</strong><p>${esc(l.explanations[l.answer])}</p></div>${!correct?`<div class="simple-why"><strong>你选的这一项，问题在哪里</strong><p>${esc(l.explanations[r.answer])}</p></div>`:''}<details><summary>其他选项为什么不成立？</summary>${l.options.map((o,i)=>i===l.answer?'':`<p><b>${'ABCD'[i]}.</b> ${esc(l.explanations[i])}</p>`).join('')}</details><p class="small muted">旁边已标出参考依据。理解这处区别后，换一道短题试试。</p>`;}
 if(r.stage===2){const t=l.transfer;return `<h2>${r.transfer===t.answer?'这次选择正确':'这次还需要核对'}</h2><div class="simple-answer">你的选择：${'ABCD'[r.transfer]}<br>参考答案：${'ABCD'[t.answer]}. ${esc(t.options[t.answer])}</div><p>${t.explain}</p>`;}
 return `<h2>这一轮完成了</h2><div class="simple-answer">第一题：${r.answer===l.answer?'选对':'已看过讲解'}<br>第二题：${r.transfer===l.transfer.answer?'选对':'还需要练习'}</div><p>${r.transfer===l.transfer.answer?'你在另一段材料中也作出了正确判断。以后遇到类似题目，再核对一次原文的条件。':'下次可以继续练习这一类题。先找原文说了什么，再检查选项有没有多加内容。'}</p><div class="row wrap">${btn('再选一篇短阅读','v7-library','','primary')}${goLink('返回今日学习','today','btn')}</div>`;
}
function simpleSource(){const r=simpleRun(),l=READING_LESSONS.find(l=>l.id===r.lesson),text=r.stage>=2?l.transfer.text:l.text;return `<div class="lab-source-head"><strong>${r.stage>=2?'第二段短文':'第一段短文'}</strong><span class="badge">原创练习</span></div><article class="simple-source-text">${text.split(/(?<=[.!?])\s+/).map(s=>`<p>${r.stage===1&&s.includes(l.evidence)?'<mark>'+esc(s)+'</mark>':esc(s)}</p>`).join('')}</article>${r.stage===1?'<p class="small muted">标色的是参考依据，可以对照右侧讲解。</p>':''}`;}
function simpleFooter(){const r=simpleRun();if(r.stage===0||r.stage===2&&!r.transferChecked)return '<span>选好一项后，点击查看讲解。</span><button class="btn primary" type="submit" form="simple-reading-form">选好了，看讲解</button>';if(r.stage===1)return '<span>不用额外找错或改句子，理解后继续。</span>'+btn('换一道试试','v7-next','','primary');if(r.stage===2)return '<span>看看两次作答，再安排下一次练习。</span>'+btn('完成这一轮','v7-next','','primary');return '<span>记录已保留，可以随时回看。</span>'+goLink('回到今日学习','today','btn tiny');}
readingLabPage=function(){const r=simpleRun(),l=r&&READING_LESSONS.find(l=>l.id===r.lesson);if(!r||!l)return `<section class="page compact">${pageTop('短阅读练习','只需三步：选答案 → 看讲解 → 换一道试试。',goLink('返回今日学习','today','btn tiny'))}<div class="simple-intro card"><h2>像平时做阅读一样开始</h2><p>先读一小段英文，选出答案。提交后，页面会指出依据、解释选项，再给你一道新题。标注、写理由和信心选择都不是必做步骤。</p></div><div class="resource-grid">${READING_LESSONS.map(l=>`<article class="card resource-card"><h2>${SIMPLE_READING[l.id].title}</h2><p>两段短文，每段一道选择题。</p>${btn('开始阅读','v7-start',`data-id="${l.id}"`,'primary')}</article>`).join('')}</div></section>`;
 return `<section class="page simple-page">${pageTop(SIMPLE_READING[l.id].title,'读一小段、做一道题，提交后再看讲解。',goLink('退出并保留','today','btn tiny'))}<div class="reading-lesson-steps">${['选答案','看讲解','换一道试试'].map((t,i)=>`<span class="${Math.min(r.stage,2)===i?'current':''}">${i+1} ${t}</span>`).join('')}</div><div class="simple-reading-grid"><section class="card simple-source" aria-label="阅读短文">${simpleSource()}</section><section class="card simple-task" aria-label="作答与讲解" tabindex="-1">${simpleTask()}</section></div><div class="simple-footer">${simpleFooter()}</div></section>`;
};
function refreshSimple(){const top=$('.simple-source')?.scrollTop||0;$('.simple-source').innerHTML=simpleSource();$('.simple-source').scrollTop=top;$('.simple-task').innerHTML=simpleTask();$('.simple-footer').innerHTML=simpleFooter();$$('.simple-page .reading-lesson-steps span').forEach((e,i)=>e.classList.toggle('current',i===Math.min(simpleRun().stage,2)));persist();$('.simple-task').focus({preventScroll:true});}
home=function(){return `<section class="hero"><h1>得言</h1><p class="tagline">练习、复盘与表达积累</p><div class="hero-actions">${goLink('开始英语练习','subjects','btn primary')}${goLink('继续今日学习','today','btn')}</div><div class="learning-entry-grid paused-home-grid">${[['整卷与专项','subjects','四级、六级与考研英语'],['写译修改','workshop','保留初稿，完成第二稿'],['词汇与表达','expressions','保留语境，练习回忆']].map(([t,p,d])=>`<a href="#/${p}"><strong>${t}</strong><small>${d}</small></a>`).join('')}</div></section>`;};
const v7Today=todayPage;
todayPage=function(){const r=simpleRun();return v7Today().replace(/<div class="card history-card"><h2>阅读任务空间<\/h2>[\s\S]*?<\/div>/,`<div class="card history-card"><h2>短阅读练习</h2><p>${r?r.stage===3?'上轮练习已完成，可以回看结果或再选一篇。':'上次的作答和进度已保留，可以接着读。':'读一小段，选择答案，再看原文依据。'}</p>${goLink(r?r.stage===3?'查看上次结果':'继续上次阅读':'开始短阅读','reading-lab','btn primary tiny')}</div>`);};
document.addEventListener('click',e=>{const el=e.target.closest('[data-action]'),d=el?.dataset;if(!d?.action.startsWith('v7-'))return;e.preventDefault();e.stopImmediatePropagation();if(d.action==='v7-start'){S.readingLab={simple:true,lesson:d.id,stage:0,answer:null,transfer:null,transferChecked:false,started:now()};persist();render();}if(d.action==='v7-library'){S.readingLab=null;persist();render();}if(d.action==='v7-next'){const r=simpleRun();if(r.stage===1)r.stage=2;else if(r.stage===2&&r.transferChecked){r.stage=3;S.readingSimpleHistory=S.readingSimpleHistory||[];const l=READING_LESSONS.find(l=>l.id===r.lesson);S.readingSimpleHistory.push({lesson:r.lesson,at:now(),firstCorrect:r.answer===l.answer,secondCorrect:r.transfer===l.transfer.answer});}refreshSimple();}},true);
document.addEventListener('submit',e=>{if(e.target.dataset.form!=='v7-answer')return;e.preventDefault();e.stopImmediatePropagation();const r=simpleRun(),answer=Number(new FormData(e.target).get('answer'));if(r.stage===0){r.answer=answer;r.stage=1;}else if(r.stage===2){r.transfer=answer;r.transferChecked=true;}refreshSimple();},true);
document.addEventListener('input',e=>{if(e.target.name!=='answer'||e.target.closest('form')?.dataset.form!=='v7-answer')return;const r=simpleRun();if(r.stage===0)r.answer=Number(e.target.value);else r.transfer=Number(e.target.value);scheduleSave();},true);

/* Retired activity: preserve saved work while removing its entry points. */
function pausedReadingPage(){return `<section class="page compact">${empty('这项练习已暂时下架','可以继续使用整卷与专项练习，已有学习记录保留。',goLink('前往英语练习','subjects','btn primary'))}</section>`;}
const beforeRetiredToday=todayPage;
todayPage=function(){return beforeRetiredToday().replace(/<div class="card history-card"><h2>短阅读练习<\/h2>[\s\S]*?<\/div>/,'');};
function withoutRetiredLinks(html){return html.replace(/<a[^>]*href="#\/reading-(?:lab|lesson)"[^>]*>[\s\S]*?<\/a>/g,'');}
const beforeRetiredResult=result;result=function(r){return withoutRetiredLinks(beforeRetiredResult(r));};

/* Editorial study desk: a quiet shell and task-oriented page hierarchy. */
const DEYAN_EXAM_TRACKS = [
  ['junior','初中英语','openbook'],
  ['gaokao','高中英语','cap']
];
let editorExamExpanded = null;
let editorFocusDestination = '';

function deyanExamTrack() {
  const [root,id] = route.split('/');
  if (root==='subjects') return DEYAN_EXAM_TRACKS.find(([track])=>track===id)?.[0];
  if (root==='gaokao') return 'gaokao';
  if (root==='workshop' && id) return S.revisions?.[id]?.exam;
}

header = function() {
  const rail = $('#study-rail-template');
  if (!rail) return;
  S.theme = document.documentElement.dataset.studyAppearance || S.theme;
  document.body.classList.add('editor-shell','study-legacy');
  document.body.classList.toggle('dark', S.theme === 'dark');
  $('#navigation').replaceChildren(rail.content.cloneNode(true));
  window.DeyanStudy?.syncRail();
};
function editorialDrafts(){return Object.values(S.drafts).filter(d=>d.paper).sort((a,b)=>(b.started||0)-(a.started||0));}
function draftPath(d){return cetRunPath(d.paper,d.mode==='mock'?'mock':'training');}
todayPage=function(){ensureV3State();const drafts=editorialDrafts(),docs=Object.values(S.revisions).sort((a,b)=>new Date(b.updated)-new Date(a.updated)),due=reviewUnits().filter(reviewDue).length,expressions=S.expressions.filter(dueExpression).length,stats=learningOverview();let task={label:'选择这次的英语练习',description:'从整卷或听读写译专项开始，保存自己的作答与修改过程。',path:'subjects',action:'选择练习',kind:'开始新的练习'};
 if(drafts[0])task={label:paperTitle(drafts[0].paper),description:drafts[0].mode==='mock'?'上次模考尚未结束，离开页面期间计时继续。':'上次的答案和文字已保留，接着完成当前练习。',path:draftPath(drafts[0]),action:'继续作答',kind:drafts[0].mode==='mock'?'继续限时模考':'继续上次练习'};
 else if(docs[0])task={label:examName(docs[0].exam)+' · '+(docs[0].kind==='writing'?'写作':'翻译')+'修改',description:'初稿与修改稿分别保留，继续完成你的修改目标。',path:'workshop/'+docs[0].id,action:'继续修改',kind:'继续写译修改'};
 if(unfinishedExpressionRun())task={label:'继续上轮表达回忆',description:'队列和当前输入已保留，回到刚才停下的位置。',path:'expressions/practice',action:'继续回忆',kind:'未完成的复习'};
 if(unfinishedReviewRun())task={label:'继续上轮错题复习',description:'已完成的检查分别记录，接着处理当前的问题。',path:'review/session',action:'继续复习',kind:'未完成的复习'};
 return `<section class="page editorial-today"><div class="editorial-page-head"><span class="editorial-kicker">YOUR STUDY DESK</span><h1>今天，从哪里继续？</h1><p>接着上次的内容，或留一点时间处理还没弄懂的问题。</p></div><div class="editorial-today-layout"><div class="editorial-today-main"><section class="editorial-feature"><div class="editorial-section-label"><span class="editorial-dot"></span>${task.kind}<span class="editorial-index">01 / CONTINUE</span></div><h2>${esc(task.label)}</h2><p>${esc(task.description)}</p><div class="row wrap">${goLink(task.action+' '+icon('arrow'),task.path,'btn primary')}${goLink('查看全部练习','subjects','editorial-text-link')}</div></section><section class="editorial-section"><div class="editorial-section-title"><h2>留给下一次理解</h2><span>REVISIT</span></div><a class="editorial-study-row" href="#/review"><div><strong>错题复习</strong><p>对照判断依据，再独立重做。</p></div><span class="editorial-row-count">${due}<small>道到期</small></span>${icon('arrow')}</a><a class="editorial-study-row" href="#/expressions"><div><strong>词汇与表达</strong><p>先回忆，再放回语境使用。</p></div><span class="editorial-row-count">${expressions}<small>条到期</small></span>${icon('arrow')}</a></section><section class="editorial-section"><div class="editorial-section-title"><h2>继续进行</h2><span>SAVED WORK</span></div>${drafts.slice(0,3).map(d=>`<a class="editorial-study-row" href="#/${draftPath(d)}"><div><strong>${paperTitle(d.paper)}</strong><p>${d.mode==='mock'?'限时模考':'自由训练'} · 未提交草稿</p></div><span class="editorial-row-action">继续</span>${icon('arrow')}</a>`).join('')}${docs.slice(0,3).map(d=>`<a class="editorial-study-row" href="#/workshop/${d.id}"><div><strong>${examName(d.exam)} · ${d.kind==='writing'?'写作':'翻译'}修改</strong><p>${d.versions.length} 个保存版本 · ${date(d.updated)}</p></div><span class="editorial-row-action">继续</span>${icon('arrow')}</a>`).join('')}${!drafts.length&&!docs.length?'<p class="editorial-empty">这里会保留你未完成的作答和写译修改。</p>':''}</section></div><aside class="editorial-today-aside"><div class="editorial-section-title"><h2>今日记录</h2><span>TODAY</span></div><dl class="editorial-daily">${[[stats.records,'提交答卷'],[stats.listening,'听写对照'],[stats.reviews,'错题检查'],[stats.expressions,'表达回忆'],[stats.versions,'写译保存版本']].map(([n,t])=>`<div><dt>${t}</dt><dd>${n}</dd></div>`).join('')}</dl><p class="editorial-caption">按北京时间当天记录统计。重复检查计作多次操作，数量不等于掌握程度。</p><div class="editorial-aside-note"><span class="editorial-kicker">A SMALL STEP</span><p>把一个没弄懂的地方说明白，也是一份学习进展。</p></div>${btn('备份学习数据','export-all','','tiny')}</aside></div></section>`;};
home=todayPage;
papers=function(){const p={exam:ui.exam,year:ui.year,month:ui.month,set:ui.set},count=S.history.filter(r=>r.paperKey===paperKey(p)&&!r.sample).length,trainingDraft=S.drafts[paperKey(p)];return `<section class="page editorial-papers"><div class="editorial-page-head"><span class="editorial-kicker">PRACTICE LIBRARY</span><h1>${examName(ui.exam)}练习</h1><p>先选练习方式，再按自己的节奏完成。</p></div><div class="editorial-library-toolbar"><div class="editorial-filters">${[['year','年份',[2026,2025,2024,2023,2022,2021,2020]],['month','月份',[6,12]],['set','套次',[1,2,3]]].map(([k,t,values])=>`<label><span>${t}</span><select data-editor-filter="${k}" aria-label="${t}">${values.map(v=>`<option value="${v}" ${ui[k]===v?'selected':''}>${k==='year'?v+'年':k==='month'?v+'月':'第'+v+'套'}</option>`).join('')}</select></label>`).join('')}</div>${goLink('我的练习记录','history/'+ui.exam,'editorial-text-link')}</div><div class="editorial-library-heading"><span>试卷与练习</span><span>01 个本地内容样例</span></div><article class="editorial-paper-row"><div class="editorial-paper-number">01</div><div class="editorial-paper-main"><span class="editorial-kicker">${ui.exam.toUpperCase()} / ${ui.year}</span><h2>${paperTitle(p)}</h2><p>听力 · 阅读 · 写作 · 翻译 <span>／ 已提交 ${count} 次</span></p><div class="editorial-paper-tags"><span>自由训练</span><span>限时模考</span>${trainingDraft?'<span class="editorial-draft-tag">有训练草稿</span>':''}</div></div><div class="editorial-paper-actions">${btn(trainingDraft?'继续 / 选择模式':'选择练习方式 '+icon('arrow'),'start-exam','','primary')}${btn('查看示例解析','open-sample-analysis','','tiny')}</div></article><div class="editorial-library-note"><strong>关于当前内容</strong><p>年份与套次用于体验筛选流程，当前使用录屏节选与原创补充样例，不代表已收录对应年份的完整真题。</p></div><div class="row wrap">${goLink('专项练习','training/'+ui.exam,'btn')}${goLink('切换考试','subjects','editorial-text-link')}</div></section>`;};
const editorialExam=exam;
exam=function(review=false,record=null){let html=editorialExam(review,record);const mock=!review&&mockActive(),actions=`<div class="editorial-exam-actions"><span>${review?'对照原文，检查自己的判断':'选项与文字自动保存'}</span><div class="row">${review||mock?'':btn(icon('pen')+' 笔迹','toggle-ink','','tiny')}${btn(icon('clipboard')+' 答题卡','v9-sheet','aria-controls="deyan-answer-sheet" aria-expanded="false"','tiny')}${review?record.sample?goLink('返回试卷列表','papers/'+record.paper.exam,'btn tiny'):goLink('返回练习记录','result/'+record.id,'btn tiny'):mock?btn('提交当前阶段','v2-next-stage','','primary tiny'):btn('提交本次练习','submit-exam','','primary tiny')}</div></div>`;return html.replace('<div class="exam-content">',actions+'<div class="exam-content">');};
const editorialRender=render;
const editorialAnswerSheet=answerSheet;
answerSheet=function(review,record){return editorialAnswerSheet(review,record).replace('<aside class="card answer-sheet">','<aside class="card answer-sheet" id="deyan-answer-sheet">'+btn(icon('close'),'v9-sheet','aria-label="关闭答题卡"','editorial-sheet-close'));};
render=function(preserve=false){document.body.classList.remove('editor-sheet-open');editorialRender(preserve);};
document.addEventListener('click', e => {
  const button = e.target.closest('[data-action]');
  const action = button?.dataset.action;
  if (['v9-collapse','deyan-exam-menu'].includes(action)) {
    e.preventDefault();
    e.stopImmediatePropagation();
    if (action==='v9-collapse') {
      S.editorCollapsed = !S.editorCollapsed;
      persist();
    } else {
      editorExamExpanded = button.getAttribute('aria-expanded') !== 'true';
    }
    header();
    $(`[data-action="${action}"]`, $('#navigation'))?.focus({preventScroll:true});
  } else if (action==='v9-sheet') {
    e.preventDefault();
    e.stopImmediatePropagation();
    const open = document.body.classList.toggle('editor-sheet-open');
    const trigger = $('.editorial-exam-actions [data-action="v9-sheet"]');
    trigger?.setAttribute('aria-expanded',String(open));
    if (open) $('.answer-sheet button,.answer-sheet a')?.focus({preventScroll:true});
    else trigger?.focus({preventScroll:true});
  } else if (['jump-question','jump-section'].includes(action)) {
    document.body.classList.remove('editor-sheet-open');
    $('.editorial-exam-actions [data-action="v9-sheet"]')?.setAttribute('aria-expanded','false');
  }
},true);

function focusStudyHeading() {
  const target = $('#main h1') || $('#main');
  target.tabIndex = -1;
  target.focus({preventScroll:true});
}

document.addEventListener('click', e => {
  const link = e.target.closest('.editor-links a, .editor-brand');
  if (!link || e.button!==0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
  editorExamExpanded = null;
  const destination = link.getAttribute('href');
  if (destination===location.hash) {
    e.preventDefault();
    if (destination==='#/subjects') header();
    scrollTo({top:0,behavior:'instant'});
    focusStudyHeading();
  } else {
    editorFocusDestination = destination;
  }
});
document.addEventListener('change',e=>{const key=e.target.dataset.editorFilter;if(!['year','month','set'].includes(key))return;ui[key]=Number(e.target.value);render(true);});
document.addEventListener('keydown', e => {
  if (e.key!=='Escape' || $('#dialog').open || !document.body.classList.contains('editor-sheet-open')) return;
  document.body.classList.remove('editor-sheet-open');
  const trigger = $('.editorial-exam-actions [data-action="v9-sheet"]');
  trigger?.setAttribute('aria-expanded','false');
  trigger?.focus({preventScroll:true});
});

const editorialReadingSection=readingSection;
readingSection=function(review,record){return editorialReadingSection(review,record).replace(/<div class="reading-discovery">[\s\S]*?<\/p><\/div>/,'<p class="editorial-reading-hint">正文与题目可分别滚动。需要时，在原文旁标记答题依据。</p>');};

/* Public entry and explicitly local demonstration session. No passwords collected. */
const publicNavigation = document.querySelector('#navigation').innerHTML;
let entrySession=Boolean(window.DEYAN_BOOTSTRAP.user);
const studyRender=render,studyHeader=header,studyProfile=profile;
function entryHeader(){return publicNavigation;}
function welcomePage(){return `<div class="public-page"><section class="entry-hero"><div class="entry-hero-copy"><span class="entry-eyebrow">为四级、六级与考研英语而学</span><h1>做过一道题，<br>更要弄懂一道题。</h1><p class="entry-lead">从作答到复盘，把阅读依据、错题和有用的表达留在同一个学习空间。下次回来，接着上次的进度继续。</p><div class="entry-cta">${goLink(entrySession?'进入我的学习空间':'登录，开始学习',entrySession?'today':'login','btn primary') }<button class="entry-text-button" data-action="entry-method">先了解学习方式 ${icon('arrow')}</button></div><p class="entry-caption">单文件交互演示 · 学习记录保存到当前账号</p><div class="entry-exams"><span>英语四级</span><span>英语六级</span><span>考研英语一 / 二</span></div></div><div class="entry-preview" aria-label="阅读学习方式示意"><div class="entry-preview-top"><span>READING / 阅读复盘</span><span>学习方式示意</span></div><p class="entry-preview-question">答案，为什么选这一项？</p><blockquote>Several students found the weekly discussion helpful.</blockquote><div class="entry-evidence"><span>回到原文找依据</span><p><mark>Several students</mark> 指部分学生。选项里的 <s>all students</s> 扩大了范围。</p></div><div class="entry-preview-bottom"><span>读原文</span><span>找依据</span><span>再判断</span></div></div></section><section class="entry-method" id="entry-method" aria-labelledby="entry-method-title"><div class="entry-section-head"><span class="entry-eyebrow">让学习有后续</span><h2 id="entry-method-title">从完成作答，到知道如何改进。</h2></div><div class="entry-method-grid"><article><span class="entry-number">01</span><h3>专注完成一次练习</h3><p>按学段进入练习。阅读时对照原文与题目，标记判断依据，保留作答草稿。</p></article><article><span class="entry-number">02</span><h3>回看没弄懂的地方</h3><p>把需要复查的题目留给复习，在写作与翻译中保存修改版本，对照自己的变化。</p></article><article><span class="entry-number">03</span><h3>把表达带回语境</h3><p>积累词汇与表达，先回忆，再检查。让下一次学习有明确的起点。</p></article></div></section><section class="entry-end"><div><h2>准备好了，就从今天开始。</h2><p>进入学习空间，选择你要继续的内容。</p></div>${goLink(entrySession?'进入学习空间':'登录并进入',entrySession?'today':'login','btn primary')}</section><footer class="entry-footer"><strong>得言</strong><span>当前为本地演示，示例内容不代表完整真题库。</span></footer></div>`;}
function loginPage(){return `<section class="entry-login"><div class="entry-login-intro"><span class="entry-eyebrow">WELCOME BACK</span><h1>回到你的学习空间。</h1><p>未完成的作答、需要复查的错题，<br>都可以从这里继续。</p><div class="entry-login-note"><strong>让每一次学习，都有下一步。</strong><p>先完成，再复盘；把没弄懂的地方留下来。</p></div></div><div class="entry-login-panel"><span class="entry-login-badge">本地演示登录</span><h2>登录学习空间</h2><p>输入学习昵称，即可体验完整的页面流程。</p><form data-form="entry-login"><label class="form-field" for="entry-name"><span>学习昵称</span><input id="entry-name" name="nickname" required maxlength="30" autocomplete="nickname" placeholder="请输入你的学习昵称" value="${S.profile.name==='学习者'?'':esc(S.profile.name)}"></label><button class="btn primary" type="submit">登录并进入今日学习 ${icon('arrow')}</button></form><div class="entry-login-disclosure"><strong>演示登录，无需真实账号或密码</strong><p>这不是正式身份验证。学习数据保存到当前账号，同一浏览器中的不同昵称共用本地记录。刷新后保持本次会话，退出登录会保留学习数据。</p></div>${goLink('返回首页','welcome','entry-text-button')}</div></section>`;}
header = function() {
  if (document.body.classList.contains('public-shell')) {
    $('#navigation').innerHTML = entryHeader();
    return;
  }
  studyHeader();
};
profile=function() {
  studyProfile();
  const links = $('#dialog .profile-links');
  links.append($('#account-course-link').content.cloneNode(true));
  links.insertAdjacentHTML('beforeend', btn('退出登录','entry-logout','','danger'));
};
render=function(preserve=false){let requested=location.hash.replace(/^#\/?/,'').split('/')[0];const publicRoute=['welcome','login'].includes(requested);if(!entrySession&&!publicRoute){history.replaceState(null,'','#/welcome');requested='welcome';}if(entrySession&&requested==='login'){history.replaceState(null,'','#/today');requested='today';}if(['welcome','login'].includes(requested)){clearInterval(clockTimer);stopAudio();$('#ink-canvas')?.remove();inkCanvas=null;ui.ink=false;$('#word-popup').hidden=true;document.body.classList.remove('editor-shell','editor-collapsed','editor-sheet-open');document.body.classList.add('public-shell');document.body.classList.remove('dark');route=requested;header();$('#main').innerHTML=requested==='login'?loginPage():welcomePage();document.title=(requested==='login'?'登录学习空间':'得一分知，言一分明')+' | 得言 Deyan';if(!preserve)scrollTo({top:0,behavior:'instant'});return;}document.body.classList.remove('public-shell');studyRender(preserve);};
document.addEventListener('click',e=>{const action=e.target.closest('[data-action]')?.dataset.action;if(action==='entry-method'){e.preventDefault();e.stopImmediatePropagation();if(!$('#entry-method')){history.replaceState(null,'','#/welcome');render();}$('#entry-method')?.scrollIntoView({behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'});}if(action==='entry-logout'){e.preventDefault();e.stopImmediatePropagation();if($('#note-content'))saveNote();clearTimeout(saveTimer);persist();window.DeyanStore.logout();}},true);

document.addEventListener('input',e=>{if(e.target.id==='entry-name')e.target.setCustomValidity('');});

document.addEventListener('click',e=>{if(e.target.closest('.skip-link')){e.preventDefault();e.stopImmediatePropagation();$('#main').focus();$('#main').scrollIntoView();}},true);

/* A typographic page that explains a single sentence through scroll. */
const paperSentence=()=>`<span class="paper-clause clause-subject">What you <em>learn</em></span> <span class="paper-clause clause-main">becomes yours</span> <span class="paper-clause clause-time">when you <em>use</em> it<span class="paper-period">.</span></span>`;
welcomePage=function(){return `<div class="paper-home"><section class="paper-hero" aria-labelledby="paper-title"><div class="paper-overline"><span>面向初高中学生、家长与老师的英语学习空间</span></div><h1 id="paper-title" lang="en">What you learn<br>becomes yours<br>when you <em>use it.</em></h1><div class="paper-hero-bottom"><div><h2><span>学到的知识，用起来，</span><span>才真正属于你。</span></h2></div><div class="paper-hero-enter">${goLink(entrySession?'进入学习空间':'开始学习',entrySession?'today':'login','btn primary') }<button class="paper-scroll" data-action="entry-method">向下，读懂这一句 ${icon('arrow')}</button></div></div><div class="paper-hero-foot"><span>原创教学示例</span></div></section><section class="paper-story" id="entry-method" aria-labelledby="paper-story-title"><div class="paper-story-heading"><h2 id="paper-story-title">意思，结构，然后是表达。</h2><p>向下浏览，看看同一句话怎样被逐步读懂。</p></div><div class="paper-story-grid"><div class="paper-sticky"><div class="paper-study" data-paper-stage="0"><div class="paper-study-meta"><span>一句英文的三次阅读</span><span class="paper-progress-label">01 / 03</span></div><p class="paper-study-sentence" lang="en">${paperSentence()}</p><div class="paper-stage-caption" data-caption="0"><strong>learn → use</strong><p>从“学到”走到“使用”，才真正成为自己的。</p></div><div class="paper-stage-caption" data-caption="1" hidden><div class="paper-structure-key"><span>主语从句</span><span>主句谓语 + 表语</span><span>时间状语从句</span></div><p>先找到主句：什么成为你的？什么时候成为你的？</p></div><div class="paper-stage-caption" data-caption="2" hidden><strong>What you … becomes … when …</strong><p>保留句式，换成你真正想表达的意思。</p></div><nav class="paper-stage-nav" aria-label="学习演示步骤"><button data-action="paper-stage" data-stage="0" aria-current="step"><span>01</span> 读清意思</button><button data-action="paper-stage" data-stage="1"><span>02</span> 理清结构</button><button data-action="paper-stage" data-stage="2"><span>03</span> 试着表达</button></nav></div></div><div class="paper-notes"><article class="paper-note" id="paper-note-0" data-stage="0"><span class="paper-note-index">第一遍 / 读清意思</span><h3>每个词都认识，<br>还要读懂它们的关系。</h3><p>learn 是学到，use 是使用。这里的 yours 不只是“你的东西”，而是说知识真正成为你掌握的能力。</p><blockquote>学到的东西，<br>用起来，才成为自己的。</blockquote><div class="paper-mobile-example"><p lang="en">What you <mark>learn</mark> becomes yours when you <mark>use</mark> it.</p><span>学到 → 使用 → 真正掌握</span></div></article><article class="paper-note" id="paper-note-1" data-stage="1"><span class="paper-note-index">第二遍 / 理清结构</span><h3>长一点的句子，<br>也有清楚的骨架。</h3><p><b>What you learn</b> 是主语从句，表示“你学到的东西”；<b>becomes yours</b> 是主句的谓语和表语；<b>when you use it</b> 补充时间条件。</p><blockquote>什么成为自己的？<br>什么时候，才成为自己的？</blockquote><div class="paper-mobile-example"><p lang="en">[What you learn]<br>becomes yours<br>[when you use it].</p><span>主语从句 / 谓语与表语 / 时间状语从句</span></div></article><article class="paper-note" id="paper-note-2" data-stage="2"><span class="paper-note-index">第三遍 / 试着表达</span><h3>再走一步，<br>写出你想说的话。</h3><p>沿用主语从句与 when 从句，把“学以致用”换成“坚持练习”：你练习的事情，在经常做之后，会变得更容易。</p><blockquote lang="en">What you practise becomes easier when you do it regularly.</blockquote><p class="paper-note-translation">经常练习，事情就会变得更容易。</p><div class="paper-mobile-example"><p lang="en">What you …<br>becomes …<br>when …</p><span>读懂一个句式，再表达一个自己的意思。</span></div></article></div></div></section><section class="paper-closing"><h2>从这里，开始你的学习。</h2><div class="paper-closing-bottom"><p>进入学习空间，继续你的练习与复盘。<br><small>高考英语 · 英语四级 · 英语六级 · 考研英语</small></p>${goLink(entrySession?'进入学习空间':'登录，开始学习',entrySession?'today':'login','btn primary')}</div></section><footer class="paper-footer"><strong>得言 <span lang="en">Deyan</span></strong><p>本地交互演示 · 原创句子示意，非真题<br>示例内容不代表完整题库。</p></footer></div>`;};
let paperObserver=null;
function setPaperStage(stage){const panel=$('.paper-study');if(!panel)return;panel.dataset.paperStage=String(stage);$('.paper-progress-label').textContent='0'+(stage+1)+' / 03';$$('[data-caption]').forEach(x=>x.hidden=Number(x.dataset.caption)!==stage);$$('.paper-stage-nav button').forEach((b,i)=>{if(i===stage)b.setAttribute('aria-current','step');else b.removeAttribute('aria-current');});}
function initPaperStory(){paperObserver?.disconnect();paperObserver=null;const notes=$$('.paper-note');if(!notes.length)return;setPaperStage(0);if(!('IntersectionObserver' in window))return;paperObserver=new IntersectionObserver(entries=>{const visible=entries.filter(x=>x.isIntersecting).sort((a,b)=>b.intersectionRatio-a.intersectionRatio);if(visible[0])setPaperStage(Number(visible[0].target.dataset.stage));},{rootMargin:'-22% 0px -38% 0px',threshold:[0,.1,.3,.6]});notes.forEach(n=>paperObserver.observe(n));}
const paperBaseRender=render;
render=function(preserve=false){paperObserver?.disconnect();paperBaseRender(preserve);if(document.body.classList.contains('public-shell')&&$('#entry-method'))initPaperStory();};
document.addEventListener('click',e=>{const button=e.target.closest('[data-action="paper-stage"]');if(!button)return;e.preventDefault();e.stopImmediatePropagation();const stage=Number(button.dataset.stage);setPaperStage(stage);$('#paper-note-'+stage)?.scrollIntoView({block:'center',behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'});},true);

const deyanRender=render;render=function(preserve=false){deyanRender(preserve);document.title=document.title.replaceAll('得言','得言 Deyan');};

/* Compact, reference-inspired public entry; no changes to learning records. */
const entryFeatures=[
 ['book','阅读分屏','原文与题目，对照着读。','阅读时将原文与题目放在两侧，分别滚动，方便来回查找信息。'],
 ['pen','证据标注','把判断依据留在原文里。','在阅读练习中标记相关段落，再对照自己的选择，检查判断是否有依据。'],
 ['clock','错题复习','回到还没弄懂的地方。','把需要复查的题目加入复习，重新作答，再检查原因与原文依据。'],
 ['note','词汇积累','放回语境，再记一次。','保存词汇与表达，结合例句回忆意思，再检查和积累。'],
 ['translate','写译修改','留住每一版表达。','保存作文与译文的修改版本，前后对照，逐步调整内容与语言。'],
 ['calendar','进度续学','下次回来，接着学。','自动保留作答草稿，在今日学习中继续未完成的任务。数据保存在当前浏览器。']
];
welcomePage=function(){return `<div class="deyan-entry"><section class="deyan-entry-hero" aria-labelledby="deyan-entry-title"><p class="deyan-entry-audience">面向初高中学生、家长与老师的英语学习空间</p><h1 id="deyan-entry-title">得言<span lang="en">DEYAN</span></h1><h2>得一分知，言一分明</h2><p class="deyan-entry-description">练习、复盘、积累，让每一次学习都有所得。</p><div class="deyan-entry-actions">${goLink(entrySession?'进入学习空间':'开始学习',entrySession?'today':'login','btn primary') }<button class="btn deyan-entry-secondary" data-action="entry-method">了解学习方式 ${icon('arrow')}</button></div><section class="deyan-entry-features" id="entry-method" aria-label="学习方式">${entryFeatures.map(([i,t,desc],n)=>`<button class="deyan-entry-feature" data-action="entry-feature-detail" data-feature-index="${n}" aria-label="了解${t}"><span class="deyan-entry-feature-icon">${icon(i)}</span><strong>${t}</strong><span>${desc}</span></button>`).join('')}</section><p class="deyan-entry-note"><span></span>读有所懂，练有所得。</p></section><footer class="deyan-entry-footer"><span>得言 · Deyan</span><p>本地交互演示，学习数据保存到当前账号。<br>示例不代表完整题库。</p></footer></div>`;};
document.addEventListener('click',e=>{const el=e.target.closest('[data-action="entry-feature-detail"]');if(!el)return;e.preventDefault();e.stopImmediatePropagation();const item=entryFeatures[Number(el.dataset.featureIndex)];if(!item)return;modal(item[1],`<p class="deyan-feature-description">${item[3]}</p><div class="deyan-feature-dialog-actions">${goLink(entrySession?'进入学习空间':'登录并开始学习',entrySession?'today':'login','btn primary')}${btn('返回首页','close-dialog','','soft')}</div>`);},true);

/* Public product walkthrough. Demonstrations are separate from saved study data. */
const showcaseLines=[['Small steps can make a lasting difference.','小小的行动，也能带来持久的改变。'],['Regular practice helps us build confidence.','经常练习有助于我们建立信心。'],['What matters is putting what we learn into use.','重要的是把学到的东西用起来。']];
const showcaseWriting={translation:{label:'翻译',prompt:'坚持练习有助于学生建立信心，并将所学知识用于实际生活。',before:'Regular practice help students build confidence and use knowledge in real life.',after:'Regular practice helps students build confidence and apply what they have learned to real life.',feedback:'主语 practice 为单数，谓语应使用 helps；apply what they have learned 更准确地表达“运用所学知识”。'},writing:{label:'写作',prompt:'用两句话说明阅读对学习的帮助。',before:'Reading help us understand the world. It also improve our writing.',after:'Reading helps us understand the world. It also improves our writing.',feedback:'Reading 作主语时谓语使用单数形式；两句分别使用 helps 与 improves，使主谓保持一致。'}};
let showcaseState={line:0,gloss:false,writing:'translation',revised:false,archive:'mistakes',mastered:false},showcaseSpeechToken=0,showcaseSpeaking=false;
function showcaseListening(){return `<div class="sc-screen"><div class="sc-window-top"><span class="sc-window-dots"><i></i><i></i><i></i></span><strong>得言 · 听力精读</strong><span>交互示例</span></div><div class="sc-screen-body"><div class="sc-screen-heading"><h3>一句一句，听清楚。</h3><span>原创语音示例</span></div><div class="sc-audio-bar"><button data-action="sc-play" aria-label="${showcaseSpeaking?'停止示例播放':'播放听力示例'}">${icon(showcaseSpeaking?'pause':'play')}</button><div class="sc-audio-progress"><span style="width:${(showcaseState.line+1)/3*100}%"></span></div><span>${showcaseState.line+1} / 3</span></div><div class="sc-transcript">${showcaseLines.map(([en,zh],i)=>`<button class="sc-sentence ${i===showcaseState.line?'active':''}" data-action="sc-line" data-line="${i}" aria-pressed="${i===showcaseState.line}"><span>${String(i+1).padStart(2,'0')}</span><div><p lang="en">${en}</p>${i===showcaseState.line?`<small>${zh}</small>`:''}</div></button>`).join('')}</div><div class="sc-word-row"><span>语境词汇</span><button data-action="sc-gloss" aria-expanded="${showcaseState.gloss}">confidence ${icon('arrow')}</button></div>${showcaseState.gloss?'<div class="sc-gloss"><strong>confidence</strong><span>/ˈkɒnfɪdəns/ · n. 信心</span><p>build confidence：建立信心</p></div>':''}<div class="sc-screen-foot"><span>语音合成演示 · 非真题音频</span><span>点击句子定位</span></div></div></div>`;}
function showcaseRevision(){const d=showcaseWriting[showcaseState.writing];return `<div class="sc-screen"><div class="sc-window-top"><span class="sc-window-dots"><i></i><i></i><i></i></span><strong>得言 · 写译反馈</strong><span>固定示例</span></div><div class="sc-screen-body"><div class="sc-tabs" aria-label="写译示例类型">${[['translation','翻译'],['writing','写作']].map(([k,n])=>`<button data-action="sc-writing" data-kind="${k}" aria-pressed="${showcaseState.writing===k}">${n}</button>`).join('')}<span>AI 反馈界面演示</span></div><div class="sc-prompt"><span>${d.label}题目 · 原创示例</span><p>${d.prompt}</p></div><div class="sc-draft-top"><h3>${showcaseState.revised?'修改后':'修改前'}</h3><button data-action="sc-revise">${showcaseState.revised?'查看原稿':'查看修改'}</button></div><p class="sc-english-draft ${showcaseState.revised?'revised':''}" lang="en">${showcaseState.revised?d.after:d.before}</p><div class="sc-feedback"><span>${icon('pen')} 问题与建议</span><p>${d.feedback}</p></div><details class="sc-reference"><summary>参考表达</summary><p lang="en">${d.after}</p></details><div class="sc-screen-foot"><span>预设反馈示例 · 未连接在线 AI 批改</span></div></div></div>`;}
function showcaseArchive(){const mistakes=showcaseState.archive==='mistakes';return `<div class="sc-screen"><div class="sc-window-top"><span class="sc-window-dots"><i></i><i></i><i></i></span><strong>得言 · 复习与积累</strong><span>示例记录</span></div><div class="sc-archive-layout"><aside><span class="sc-archive-label">我的积累</span><button data-action="sc-archive" data-kind="mistakes" aria-pressed="${mistakes}">${icon('book')} 错题本</button><button data-action="sc-archive" data-kind="words" aria-pressed="${!mistakes}">${icon('note')} 生词本</button><div class="sc-archive-small">练习之后<br>再理解一次。</div></aside><div class="sc-archive-content"><div class="sc-screen-heading"><h3>${mistakes?'回到判断依据':'放回原句记忆'}</h3><span>${mistakes?'阅读示例':'语境词汇'}</span></div>${mistakes?`<p class="sc-mini-question" lang="en">What helped the students build confidence?</p><div class="sc-answer wrong"><span>A</span> Avoiding difficult tasks.</div><div class="sc-answer correct"><span>B</span> Practising regularly.</div><div class="sc-evidence"><strong>原文依据</strong><p lang="en">Regular practice helps us build confidence.</p><p>关键是 regular practice，而不是回避困难。</p></div><button class="sc-mastered ${showcaseState.mastered?'checked':''}" data-action="sc-mastered" aria-pressed="${showcaseState.mastered}">${showcaseState.mastered?'✓ 已标记理解':'标记为已理解'}</button>`:`<div class="sc-vocab"><strong>confidence</strong><span>n. 信心</span><p lang="en">Regular practice helps us build confidence.</p><small>搭配：build confidence / have confidence in</small></div><div class="sc-vocab"><strong>lasting</strong><span>adj. 持久的</span><p lang="en">Small steps can make a lasting difference.</p></div>`}<p class="sc-demo-note">仅为交互示例，不计入学习记录。</p></div></div></div>`;}
function showcaseSections(){return `<div class="sc-walkthrough" id="entry-method"><section class="sc-scene" aria-labelledby="sc-title-1"><div class="sc-copy"><span>01 / 听力</span><h2 id="sc-title-1">听力播放，<br>字幕同步。</h2><p>逐句听，逐句看。点击字幕定位句子，结合语境查看词义，让听力练习更有依据。</p></div><div class="sc-product" id="sc-listening">${showcaseListening()}</div></section><section class="sc-scene" aria-labelledby="sc-title-2"><div class="sc-copy"><span>02 / 写作与翻译</span><h2 id="sc-title-2">作文翻译，<br>看见如何改。</h2><p>把原稿、问题与修改放在一起。切换前后版本，查看逐句建议，再积累可复用的表达。</p></div><div class="sc-product" id="sc-revision">${showcaseRevision()}</div></section><section class="sc-scene" aria-labelledby="sc-title-3"><div class="sc-copy"><span>03 / 复习与积累</span><h2 id="sc-title-3">错题生词，<br>有处可循。</h2><p>把需要复查的题目与表达留下来。对照原文检查判断，把词汇放回句子中记忆。</p></div><div class="sc-product" id="sc-archive">${showcaseArchive()}</div></section></div>`;}
const showcaseOldWelcome=welcomePage;
welcomePage=function(){const html=showcaseOldWelcome();const hero=html.slice(0,html.indexOf('<section class="deyan-entry-features"'));return hero+'</section>'+showcaseSections()+'</div>';};
function stopShowcaseSpeech(){showcaseSpeechToken++;if(showcaseSpeaking&&'speechSynthesis' in window)speechSynthesis.cancel();showcaseSpeaking=false;}
function updateShowcaseListening(){const host=$('#sc-listening');if(host)host.innerHTML=showcaseListening();}
function playShowcaseSentence(token){if(token!==showcaseSpeechToken||!$('#sc-listening'))return;const utterance=new SpeechSynthesisUtterance(showcaseLines[showcaseState.line][0]);utterance.lang='en-US';utterance.rate=.85;utterance.onend=()=>{if(token!==showcaseSpeechToken)return;if(showcaseState.line<2){showcaseState.line++;updateShowcaseListening();playShowcaseSentence(token);}else{showcaseSpeaking=false;updateShowcaseListening();}};utterance.onerror=()=>{if(token===showcaseSpeechToken){showcaseSpeaking=false;updateShowcaseListening();toast('当前环境无法播放语音，可点击句子查看字幕');}};speechSynthesis.speak(utterance);}
const showcaseBaseRender=render;render=function(preserve=false){stopShowcaseSpeech();showcaseBaseRender(preserve);};
document.addEventListener('click',e=>{const b=e.target.closest('[data-action]');if(!b||!b.dataset.action.startsWith('sc-'))return;e.preventDefault();e.stopImmediatePropagation();switch(b.dataset.action){case'sc-play':if(showcaseSpeaking)stopShowcaseSpeech();else if('speechSynthesis' in window&&'SpeechSynthesisUtterance' in window){showcaseSpeaking=true;const token=++showcaseSpeechToken;playShowcaseSentence(token);}else toast('当前浏览器不支持语音，可点击句子查看字幕');updateShowcaseListening();break;case'sc-line':stopShowcaseSpeech();showcaseState.line=Number(b.dataset.line);updateShowcaseListening();break;case'sc-gloss':showcaseState.gloss=!showcaseState.gloss;updateShowcaseListening();break;case'sc-writing':showcaseState.writing=b.dataset.kind==='writing'?'writing':'translation';showcaseState.revised=false;$('#sc-revision').innerHTML=showcaseRevision();break;case'sc-revise':showcaseState.revised=!showcaseState.revised;$('#sc-revision').innerHTML=showcaseRevision();break;case'sc-archive':showcaseState.archive=b.dataset.kind==='words'?'words':'mistakes';$('#sc-archive').innerHTML=showcaseArchive();break;case'sc-mastered':showcaseState.mastered=!showcaseState.mastered;$('#sc-archive').innerHTML=showcaseArchive();break;}},true);

/* Gaokao learning: original starter lessons, local drafts and immutable review snapshots. */
const GK={reading:{title:'阅读理解：社区花园里的改变',paragraphs:[`When the unused land beside Westbridge School was turned into a garden, most students expected a place to grow vegetables. Their science teacher, Ms Hall, had a different aim. She wanted students to discover how careful observation could change the way they worked together. Each group received a small plot, a notebook and a few packets of seeds.`,`At first, Daniel's group divided the jobs without discussing them. Daniel watered the plants every afternoon, while another member watered them each morning. Several seedlings soon turned yellow. Instead of giving the group a solution, Ms Hall asked them to compare their notes. They realised that their plants were receiving too much water. The group then made a shared schedule and agreed to record every change.`,`By the end of the term, their plot was not the most productive one. Yet Daniel considered the project a success. He had once believed that good teamwork meant everyone completing a separate task. Now he understood that sharing information mattered just as much. When younger students visited, he showed them the notebook before the vegetables. The garden, he explained, had taught his group to listen before acting.`],questions:[{id:'r1',stem:'What was Ms Hall’s main purpose in starting the garden project?',options:['To produce the largest possible amount of food.','To help students learn through observation and cooperation.','To prepare students for a gardening competition.','To give students a place to spend their afternoons.'],answer:1,paragraph:0,why:'第一段明确说明老师希望学生发现细致观察怎样改变合作方式。种菜是活动载体，不是唯一目的。A 和 C 没有依据；D 也不是文中说明的目标。'},{id:'r2',stem:'Why did several seedlings turn yellow?',options:['The group had planted the wrong seeds.','The students forgot to keep records.','Different members watered the same plants too often.','Ms Hall asked the students to change the soil.'],answer:2,paragraph:1,why:'第二段中，一人早上浇水，一人下午浇水，造成浇水过量。C 是对这一原因的概括；A、B、D 都与原文不符。'},{id:'r3',stem:'What did Daniel learn from the project?',options:['Sharing information is an important part of teamwork.','The most productive group is always the most successful.','Students should solve every problem without help.','A clear division of work makes communication unnecessary.'],answer:0,paragraph:2,why:'第三段用 sharing information mattered just as much 表明：分工之外还需要信息共享。B 违背他的评价，C 扩大为“所有问题”，D 与他的认识相反。'}]},writing:{title:'应用文：给校园阅读角提建议',prompt:'假定你是李华，学校计划改造图书馆旁的阅读角，外教 Alex 正在征求建议。请给他写一封邮件：提出一项具体建议；说明理由；表示愿意协助。词数约 80。此为原创教学示例。',hints:['先明确建议是什么、放在哪里或怎样实施，避免只写“改得更好”。','理由解释这项建议对使用阅读角的同学有什么帮助。','协助应是可以完成的小事，如收集书籍或制作标签。'],reference:`Dear Alex,\nI’m writing to suggest adding a small book-sharing shelf to our reading corner. Students could leave books they have enjoyed and borrow others that interest them. This would give us more choices without requiring everyone to buy new books. Short recommendation cards beside the books could also encourage students to talk about their reading.\nI would be happy to help collect the first group of books and make clear labels for the shelf. I hope you will consider my suggestion.\nYours,\nLi Hua`,checks:['我提出了一项具体、可操作的建议','我说明了建议与阅读角使用需求之间的联系','我写清楚自己愿意怎样协助','称呼、结尾及语气适合给老师的邮件']},continuation:{title:'读后续写：走到人群前面',passage:[`Mia and Leo had spent two weeks preparing a book-swap event for their school. Mia enjoyed speaking to people, while Leo preferred working quietly. He could repair a damaged book with remarkable care, but he often struggled to get his words out when a crowd was watching. They agreed that Mia would welcome the students and Leo would organise the books.`,`The evening before the event, heavy rain forced them to move everything from the courtyard into the library. The room was smaller than they had expected. While Mia discussed the change with a teacher, Leo made coloured signs and arranged the boxes so visitors could find different kinds of books. He placed a favourite book, which he had repaired with his father, on the front table.`,`On the morning of the event, Mia arrived with a painful throat. She could barely speak. In ten minutes, students would begin coming through the door, and the teachers were still busy arranging seats. Leo looked at the short welcome message Mia had written on a card. He knew what every line meant: this was their event, and these were the books he loved. Mia held out the card without saying anything. For a moment, he kept his hands in his pockets.`],openings:['Leo took the card and stepped towards the waiting students.','When the event ended, Mia found Leo beside the empty boxes.'],hints:['第一段从“接过卡片并走向学生”开始，写他怎样完成欢迎与介绍；到第一段结束时，活动应已能顺利进行。','第二段开头已给出活动结束，因此不需要再安排一次开幕。可以用具体回应表现 Mia 的感谢与 Leo 的变化。','可以回扣彩色标牌、修补过的书或卡片。先让线索推动事件，再决定是否需要表达感悟。'],reference:`Leo took the card and stepped towards the waiting students. His first words came slowly, and he held the card tightly. Then he noticed the book he had repaired with his father. Lifting it from the table, he explained how they had saved its torn pages. The students moved closer. With something familiar to talk about, he found the next sentence easier. He pointed to the coloured signs and invited everyone to choose a book. Soon the library was filled with quiet conversations.\n\nWhen the event ended, Mia found Leo beside the empty boxes. She wrote “Thank you for giving our books a voice” on the back of the card and handed it to him. Leo smiled. He had not spoken perfectly, but he had helped the students discover books worth reading. He slipped the card into his favourite book, ready to keep it for their next event.`,checks:['第一段承接了接卡片、走向学生的动作','第一段结束能自然接上活动结束后的第二段','人物行动与原文中的性格、能力和情境一致','结尾通过具体行动或回应表现变化，没有突然拔高']}};
function gkState(){if(!S.gaokao||typeof S.gaokao!=='object')S.gaokao={};const g=S.gaokao;g.reading=g.reading||{answers:{},evidence:[],checked:false,attempts:[]};g.reading.answers=g.reading.answers||{};g.reading.evidence=g.reading.evidence||[];g.reading.attempts=g.reading.attempts||[];g.docs=g.docs||{};g.records=g.records||[];for(const k of ['writing','continuation'])g.docs[k]=g.docs[k]||{outline:['','',''],draft:'',paragraphs:['',''],checks:[],hint:false,reference:false,versions:[]};return g;}
function gkSource(){return '<p class="gk-source">原创教学示例 · 非高考真题 · 本期覆盖部分题型，请结合所在地区卷型使用。</p>';}
function gkHome(){const g=gkState(),r=g.reading,done=r.attempts.length,docs=['writing','continuation'];return `<section class="page compact gk-page">${pageTop('高考英语','从一个具体任务开始，保留自己的判断与表达。',goLink('返回分学段练习','subjects/gaokao','btn tiny'))}${gkSource()}<div class="gk-overview"><div><strong>${done}</strong><span>次阅读核对</span></div><div><strong>${g.records.length}</strong><span>份写作自查记录</span></div><div><strong>${g.reading.attempts.length?g.reading.attempts.at(-1).wrong.length:0}</strong><span>道最近待复查题</span></div></div><div class="gk-courses">${[['reading','阅读理解','社区花园里的改变','3 道题 · 目的、细节与推断','在原文中标记依据，独立选择后再查看逐项讲解。'],['writing','应用文写作','给校园阅读角提建议','邮件 · 约 80 词','先安排建议、理由与协助，再完成邮件并检查任务回应。'],['continuation','读后续写','走到人群前面','短篇入门示例 · 两段合计约 150 词','围绕两段开头安排经过，让人物行动与原文线索相连。']].map(([k,t,title,meta,desc],i)=>{const started=k==='reading'?Object.keys(r.answers).length:!!(g.docs[k].draft||g.docs[k].paragraphs.some(Boolean)||g.docs[k].outline.some(Boolean));return `<article class="card gk-course"><span class="gk-label">0${i+1} / ${t}</span><h2>${title}</h2><p class="gk-meta">${meta}</p><p>${desc}</p>${goLink(started?'继续学习':'开始学习','gaokao/'+k,'btn primary tiny')}</article>`;}).join('')}</div><div class="gk-links">${goLink('查看阅读复习','gaokao/review','btn')}${goLink('查看写作记录','gaokao/history','btn')}</div><p class="gk-note">统计只记录实际核对与保存，不等同于掌握程度；写作采用自查与参考讲解，不自动评分。</p></section>`;}
function gkReadingReview(reading) {
  return reading.reviewDraft ||= {ids:[...(reading.attempts.at(-1)?.wrong||[])],answers:{},checked:false};
}

function gkReading(review=false){const reading=gkState().reading,last=reading.attempts.at(-1),r=review?gkReadingReview(reading):reading,ids=review?r.ids:GK.reading.questions.map(q=>q.id);return `<section class="page gk-page">${pageTop(review?'阅读复习':'阅读理解',GK.reading.title,goLink('返回专项练习','gaokao/special','btn tiny'))}${gkSource()}${review&&!ids.length?`<div class="card gk-panel"><h2>${last?'最近一次没有待复查题':'还没有阅读核对记录'}</h2><p>${last?'可以回到全文再次独立判断。':'先完成阅读，再根据实际答案生成复习内容。'}</p>${goLink('进入阅读','gaokao/reading','btn primary')}</div>`:`<div class="gk-reading-grid"><article class="card gk-passage"><h2>原文</h2><p class="gk-note">点击段落下方按钮，保留你选择的依据。</p>${GK.reading.paragraphs.map((p,i)=>`<section class="gk-paragraph ${reading.evidence.includes(i)?'marked':''}"><span>0${i+1}</span><p lang="en">${p}</p>${btn(reading.evidence.includes(i)?icon('check')+' 已标记依据':'标记此段为依据','gk-evidence',`data-index="${i}" aria-pressed="${reading.evidence.includes(i)}"`,'tiny')}</section>`).join('')}</article><div class="card gk-questions"><form data-form="gk-reading">${GK.reading.questions.filter(q=>ids.includes(q.id)).map(q=>`<fieldset><legend>${GK.reading.questions.indexOf(q)+1}. ${q.stem}</legend>${q.options.map((o,i)=>`<label class="gk-option"><input type="radio" name="${q.id}" data-gk-answer="${q.id}" value="${i}" required ${Number(r.answers[q.id])===i&&r.answers[q.id]!==undefined?'checked':''}><span>${'ABCD'[i]}. ${o}</span></label>`).join('')}${r.checked?`<div class="gk-feedback"><strong>${Number(r.answers[q.id])===q.answer?'与参考答案一致':'这题需要再检查'} · 参考 ${'ABCD'[q.answer]}</strong><p>${q.why}</p><small>依据：第 ${q.paragraph+1} 段。标记本身不代表答案正确。</small></div>`:''}</fieldset>`).join('')}<button class="btn primary" type="submit">核对本次作答</button><p class="gk-note">先完成当前题目；核对后显示参考答案与讲解。</p></form>${r.checked?`<div class="gk-after"><p>已保存本次核对记录。${review?'复习核对只更新本次所答题目的结果。':'可回看最近仍需复查的题目。'}</p>${review?(last?.wrong.length?btn('再练仍需复查的题','gk-review-again','','tiny'):goLink('返回专项练习','gaokao/special','btn tiny')):goLink('查看待复查题','gaokao/review','btn tiny')+btn('重新独立作答','gk-reading-reset','','tiny')}</div>`:''}</div></div>`}</section>`;}
function gkDoc(kind){const c=GK[kind],d=gkState().docs[kind],continuing=kind==='continuation',count=wordCount(continuing?d.paragraphs.join(' '):d.draft);return `<section class="page gk-page">${pageTop(continuing?'读后续写':'应用文写作',c.title,goLink('返回专项练习','gaokao/special','btn tiny'))}${gkSource()}<div class="gk-workspace"><aside class="card gk-task"><h2>本次任务</h2>${continuing?`<p class="gk-note">短篇入门示例，重点练习两段承接。</p><div class="gk-story">${c.passage.map(p=>`<p lang="en">${p}</p>`).join('')}</div><div class="gk-openings">${c.openings.map((p,i)=>`<p><strong>第 ${i+1} 段开头</strong><span lang="en">${p}</span></p>`).join('')}</div>`:`<p>${c.prompt}</p>`}<button class="btn tiny" data-action="gk-hint" data-kind="${kind}" aria-expanded="${d.hint}">${d.hint?'收起':'查看'}构思提示</button>${d.hint?`<div class="gk-hints">${c.hints.map((p,i)=>`<p><strong>${i+1}.</strong> ${p}</p>`).join('')}</div>`:''}</aside><div class="gk-compose"><section class="card gk-panel"><div class="gk-section-title"><h2>先安排要写的内容</h2><span>提纲可选，随输入保存</span></div>${(continuing?['第一段：怎样完成欢迎与介绍？','第一段在哪里结束，才能接上第二段？','第二段：怎样回应并表现人物变化？']:['建议：具体增加或改变什么？','理由：这能帮助同学解决什么问题？','协助：我愿意具体做什么？']).map((p,i)=>`<label class="form-field"><span>${p}</span><input data-gk-kind="${kind}" data-gk-field="outline" data-index="${i}" value="${esc(d.outline[i])}" maxlength="600" placeholder="先用中文写清楚也可以"></label>`).join('')}</section><section class="card gk-panel"><div class="gk-section-title"><h2>完成自己的表达</h2><span><b id="gk-word-count">${count}</b> 词 · <span id="gk-save-status" role="status">草稿自动保存</span></span></div>${continuing?c.openings.map((o,i)=>`<label class="form-field"><span>第 ${i+1} 段开头（已提供，不计入输入词数）</span><strong class="gk-opening" lang="en">${o}</strong><textarea lang="en" aria-label="第${i+1}段续写" data-gk-kind="${kind}" data-gk-field="paragraphs" data-index="${i}" maxlength="9000" placeholder="接着所给段首句继续写…">${esc(d.paragraphs[i])}</textarea></label>`).join(''):`<label class="form-field"><span>邮件正文与格式</span><textarea aria-label="应用文草稿" lang="en" data-gk-kind="${kind}" data-gk-field="draft" maxlength="12000" placeholder="Dear Alex, …">${esc(d.draft)}</textarea></label>`}${continuing?'<p class="gk-note">两段合计约 150 词，包含所给段首句；这里只统计你输入的文字，供自查参考。</p>':'<p class="gk-note">约 80 词是本示例的任务要求；词数仅供自查，不作为自动评分。</p>'}${btn('保存一个版本','gk-version',`data-kind="${kind}"`,'tiny')}<span class="gk-version-count">已保存 ${d.versions.length} 个版本</span>${d.versions.length?`<details class="gk-versions"><summary>查看已保存版本</summary>${d.versions.map((v,i)=>`<article><strong>版本 ${i+1} · ${date(v.at)}</strong><pre>${esc(v.text)}</pre></article>`).join('')}</details>`:''}</section><section class="card gk-panel"><h2>逐项自查</h2><p class="gk-note">自查只记录自己的判断，不等同于教师评分。</p>${c.checks.map((t,i)=>`<label class="gk-check"><input type="checkbox" data-gk-check="${kind}" data-index="${i}" ${d.checks.includes(i)?'checked':''}><span>${t}</span></label>`).join('')}<div class="row wrap">${btn('保存自查记录','gk-record',`data-kind="${kind}"`,'primary')}${btn(d.reference?'收起参考讲解':'查看参考讲解','gk-reference',`data-kind="${kind}" aria-expanded="${d.reference}"`)}</div>${d.reference?`<div class="gk-reference"><h3>参考表达 · 一种可能的写法</h3><pre lang="en">${esc(c.reference)}</pre><h3>为什么这样安排？</h3><p>${continuing?'第一段用 Leo 熟悉的修书经历帮助他开始介绍，再通过标牌引导交换活动，顺接第二段的“活动结束”。第二段用卡片回应他的付出，并让卡片进入书中，回扣原文线索。合理的其他情节也可以成立。':'先明确书架建议，再解释不用人人买新书也能获得更多选择；推荐卡进一步连接交流需求。最后具体说明收书和做标签，完成协助任务。其他有针对性的建议同样可以成立。'}</p></div>`:''}</section></div></div></section>`;}
function gkHistory(id){const records=gkState().records,r=records.find(x=>x.id===id);if(id&&!r)return `<section class="page compact">${empty('记录不存在','可返回高考英语查看已有记录。',goLink('返回高考英语','gaokao'))}</section>`;if(r)return `<section class="page compact gk-page">${pageTop('写作自查记录',GK[r.kind].title+' · '+date(r.at),goLink('全部记录','gaokao/history','btn tiny'))}<div class="card gk-panel"><p class="gk-note">这是保存时的快照；后续编辑草稿不会覆盖它。无自动评分。</p><pre class="gk-record-text" lang="en">${esc(r.text)}</pre><h2>当时的自查</h2>${GK[r.kind].checks.map((t,i)=>`<p>${r.checks.includes(i)?'✓':'○'} ${t}</p>`).join('')}${goLink('继续修改当前草稿','gaokao/'+r.kind,'btn primary')}</div></section>`;return `<section class="page compact gk-page">${pageTop('高考英语学习记录','保存已完成的表达与当时的自查，不生成模拟分数。',goLink('返回高考英语','gaokao','btn tiny'))}${records.map(r=>`<article class="card gk-panel gk-history-row"><div><h2>${GK[r.kind].title}</h2><p>${date(r.at)} · 输入 ${r.words} 词 · 自查 ${r.checks.length} / 4 项</p></div>${goLink('查看记录','gaokao/record/'+r.id,'btn tiny')}</article>`).join('')||empty('还没有写作记录','完成一份草稿，保存自查记录后会出现在这里。',goLink('开始应用文','gaokao/writing','btn primary'))}</section>`;}
function gkRoutePage(parts){const kind=parts[1];if(!kind)return gkHome();if(kind==='reading'||kind==='review')return gkReading(kind==='review');if(kind==='writing'||kind==='continuation')return gkDoc(kind);if(kind==='history'||kind==='record')return gkHistory(parts[2]);return gkHome();}
const gkBaseRender=render;
render = function(preserve=false) {
  const sameReading = preserve && /^gaokao\/(reading|review)$/.test(route)
    && location.hash==='#/'+route;
  const passageScroll = sameReading ? $('.gk-passage')?.scrollTop : undefined;
  const questionScroll = sameReading ? $('.gk-questions')?.scrollTop : undefined;
  gkBaseRender(preserve);
  if (passageScroll!==undefined && $('.gk-passage')) $('.gk-passage').scrollTop=passageScroll;
  if (questionScroll!==undefined && $('.gk-questions')) $('.gk-questions').scrollTop=questionScroll;
  if (!entrySession || route.split('/')[0]!=='gaokao') return;
  const [,kind] = route.split('/');
  const title = {writing:'应用文',continuation:'读后续写',reading:'阅读理解',review:'阅读复习',
    paper:'真题作答',papers:'真题练习',record:'作答记录'}[kind] || '真题练习';
  document.title='高考英语 · '+title+' | 得言 Deyan';
};
function gkText(kind){const d=gkState().docs[kind];return kind==='continuation'?d.paragraphs.map((p,i)=>GK.continuation.openings[i]+'\n'+p).join('\n\n'):d.draft;}
document.addEventListener('input',e=>{const t=e.target,kind=t.dataset.gkKind;if(!['writing','continuation'].includes(kind))return;const d=gkState().docs[kind],field=t.dataset.gkField;if(field==='draft')d.draft=t.value;else if(['outline','paragraphs'].includes(field))d[field][Number(t.dataset.index)]=t.value;else return;const ok=persist();if($('#gk-word-count'))$('#gk-word-count').textContent=wordCount(kind==='continuation'?d.paragraphs.join(' '):d.draft);if($('#gk-save-status'))$('#gk-save-status').textContent=ok?'已保存':'保存失败，请备份';},true);
document.addEventListener('change', e => {
  const input = e.target;
  if (input.dataset.gkAnswer) {
    const reading = gkState().reading;
    const run = route==='gaokao/review'?gkReadingReview(reading):reading;
    run.answers[input.dataset.gkAnswer] = Number(input.value);
    if (run.checked) $$('.gk-questions .gk-feedback,.gk-questions .gk-after').forEach(node=>node.remove());
    run.checked = false;
    persist();
  } else if (input.dataset.gkCheck) {
    const doc = gkState().docs[input.dataset.gkCheck];
    const index = Number(input.dataset.index);
    doc.checks = input.checked?[...new Set([...doc.checks,index])]:doc.checks.filter(i=>i!==index);
    persist();
  }
},true);
document.addEventListener('submit', e => {
  if (e.target.dataset.form!=='gk-reading') return;
  e.preventDefault();
  e.stopImmediatePropagation();
  const reading = gkState().reading;
  const review = route==='gaokao/review';
  const run = review ? gkReadingReview(reading) : reading;
  const ids = review ? run.ids : GK.reading.questions.map(q=>q.id);
  const answers = Object.fromEntries(new FormData(e.target));
  if (ids.some(id=>answers[id]===undefined)) return toast('请先完成当前所有题目');
  for (const id of ids) run.answers[id] = Number(answers[id]);
  run.checked = true;
  const wrong = new Set(review ? reading.attempts.at(-1)?.wrong : []);
  for (const q of GK.reading.questions.filter(q=>ids.includes(q.id))) {
    if (run.answers[q.id]===q.answer) wrong.delete(q.id);
    else wrong.add(q.id);
  }
  if (!review) delete reading.reviewDraft;
  reading.attempts.push({at:now(),review,ids,answers:{...run.answers},wrong:[...wrong]});
  persist();
  render(true);
},true);
document.addEventListener('click',e=>{const b=e.target.closest('[data-action]'),a=b?.dataset.action;if(!a?.startsWith('gk-'))return;e.preventDefault();e.stopImmediatePropagation();const kind=b.dataset.kind,g=gkState(),d=g.docs[kind];switch(a){case'gk-evidence':{const i=Number(b.dataset.index);g.reading.evidence=g.reading.evidence.includes(i)?g.reading.evidence.filter(x=>x!==i):[...g.reading.evidence,i];persist();render(true);break;}case'gk-review-again':delete g.reading.reviewDraft;gkReadingReview(g.reading);persist();render(true);break;case'gk-reading-reset':g.reading.answers={};g.reading.evidence=[];g.reading.checked=false;delete g.reading.reviewDraft;persist();navigate('gaokao/reading');break;case'gk-hint':d.hint=!d.hint;persist();render(true);break;case'gk-reference':d.reference=!d.reference;persist();render(true);break;case'gk-version':case'gk-record':{const valid=kind==='continuation'?d.paragraphs.every(x=>x.trim()):d.draft.trim();if(!valid)return toast(kind==='continuation'?'请先写出两段自己的续写内容':'请先写出自己的邮件草稿');const text=gkText(kind);if(a==='gk-version'){if(d.versions.at(-1)?.text===text)return toast('当前文字与最近版本相同');d.versions.push({text,at:now()});persist();render(true);toast('版本已保存');}else{g.records.unshift({id:uid(),kind,text,outline:[...d.outline],checks:[...d.checks],words:wordCount(kind==='continuation'?d.paragraphs.join(' '):d.draft),at:now()});persist();navigate('gaokao/record/'+g.records[0].id);}break;}}},true);

const gkOldToday=todayPage;todayPage=function(){const html=gkOldToday(),g=gkState(),items=['writing','continuation'].filter(k=>{const d=g.docs[k];return d.draft||d.paragraphs.some(Boolean)||d.outline.some(Boolean);});if(!items.length)return html;const section='<section class="editorial-section"><div class="editorial-section-title"><h2>高考英语 · 继续学习</h2></div>'+items.map(k=>'<a class="editorial-study-row" href="#/gaokao/'+k+'"><div><strong>'+GK[k].title+'</strong><p>提纲与草稿已保留</p></div><span class="editorial-row-action">继续</span>'+icon('arrow')+'</a>').join('')+'</section>';return html.replace('</div><aside class="editorial-today-aside">',section+'</div><aside class="editorial-today-aside">');};home=todayPage;

const gkOldOverview=learningOverview;learningOverview=function(){const stats=gkOldOverview(),g=gkState(),today=learningDay(Date.now());stats.versions+=Object.values(g.docs).flatMap(d=>d.versions||[]).filter(v=>learningDay(v.at)===today).length;stats.reviews+=g.reading.attempts.filter(a=>a.review&&learningDay(a.at)===today).length;return stats;};

/* Gaokao specialties and an honest AI handoff: no client-side API secrets. */
const GXT={listening:{title:'听力专项：活动时间调整',note:'原创短通知 · 内置合成音频，非真题录音',audio:'Hello, everyone. Our school book club will meet on Thursday this week, not Wednesday. The meeting will start at four thirty in the afternoon in Room Two Oh Five. Please bring a book you would like to recommend. If you cannot come, email me before Tuesday evening. We will choose the next book together at the meeting.',questions:[{stem:'When will the book club meet this week?',options:['On Tuesday.','On Wednesday.','On Thursday.'],answer:2,why:'通知明确将本周活动从 Wednesday 改为 Thursday。先出现的日期不是最终安排。'},{stem:'What should students bring?',options:['A book they want to recommend.','A written report on the meeting.','A list of email addresses.'],answer:0,why:'原文 Please bring a book you would like to recommend 直接说明需要带的物品。'}]},cloze:{title:'完形填空：一次主动的帮助',intro:'阅读短文，为每个空选择最符合上下文的选项。原创短篇入门练习，共 3 空，不是完整模拟卷。',parts:['I used to leave group work to the most confident students. One day, our group was asked to make a short film. When a classmate said she could not edit the video, I nearly stayed ','. Then I remembered the editing skills my cousin had taught me. I offered to help. At first, I made several mistakes, but my classmates waited ','. We tried different ideas together. When the film was finished, I realised that confidence sometimes grows after we take ','.'],questions:[{stem:'第 1 空',options:['silent','awake','safe','busy'],answer:0,why:'前文说自己习惯把小组工作留给自信的同学；这里差点继续保持沉默，后文 offered to help 与之形成转变。'},{stem:'第 2 空',options:['angrily','patiently','secretly','carelessly'],answer:1,why:'同学在“我”犯错后仍一起尝试，patiently 与支持性的情境一致。'},{stem:'第 3 空',options:['notes','money','action','photos'],answer:2,why:'全文围绕主动提供帮助并实践技能展开，take action 概括这一过程。'}]},grammar:{title:'语法填空：校园观鸟活动',intro:'根据提示词或句子结构填空。原创短篇入门练习，共 3 空。',parts:['Last Saturday, our class joined a bird-watching activity in a park. A guide showed us how ', ' (use) a simple map to find the best places. We watched two birds that ', ' (build) a nest at that moment. The experience helped me understand the importance of ', ' (protect) their natural homes.'],questions:[{stem:'第 1 空：use',answers:['to use'],why:'how + 不定式构成 how to use，表示“如何使用”。'},{stem:'第 2 空：build',answers:['were building'],why:'at that moment 与叙事语境说明当时正在发生；先行词 two birds 为复数，关系从句谓语用 were building。'},{stem:'第 3 空：protect',answers:['protecting'],why:'介词 of 后用动名词 protecting，构成 the importance of protecting …。'}]},matching:{title:'七选五：把阅读习惯坚持下去',intro:'从 A–G 中选择合适的句子填入 5 个空，有两项多余。每项最多使用一次。原创教学示例。',parts:[['Building a reading habit does not require a perfect plan. It helps to start with a book that interests you.','If you enjoy the subject, opening the book will feel less like another task.'],['You do not have to read for an hour every day.','A few minutes before bed can be enough to begin with.'],['It is also helpful to connect reading with something you already do.','Keeping the book beside your cup will remind you to open it.'],['Not every book will hold your attention.','Trying another title is better than giving up reading completely.'],['Finally, notice small changes instead of counting only finished books.','These signs can show that your habit is becoming part of everyday life.']],options:['For example, read a page while you drink your morning tea.','Choose something you are genuinely curious about.','You may find it easier to focus or look forward to the next chapter.','A short, regular reading time is a more manageable first step.','Buy every book that your friends recommend.','You are allowed to put an unsuitable book aside.','Finish the longest book first, whatever it is about.'],answers:[1,3,0,5,2],why:['后句 If you enjoy the subject 回应兴趣，B 衔接开头的 interests you。','后句 A few minutes 给短时间示例，D 先提出短而固定的阅读时间。','前句要求与已有行为连接，后句 cup 与 A 中 morning tea 对应。','后句 Trying another title 表明可放下不适合的书，F 承上启下。','后句 These signs 指注意力变好、期待下一章等变化，C 提供具体所指。']}};
function gxState(){const g=gkState();g.specialties=g.specialties||{};g.ai=g.ai||{original:'Reading help us understand the world.',context:'说明阅读对学习的帮助。',goal:'accuracy',feedback:'',feedbackSource:'',revision:'',promptOpen:false};g.aiRuns=g.aiRuns||[];return g;}
function gxRun(k){const g=gxState();return g.specialties[k]||(g.specialties[k]={answers:{},checked:false,transcript:false,attempts:[]});}
const gxKinds=[['listening','听力','先听后答，检查时间与关键信息。','语音合成 · 2 题'],['reading','阅读理解','对照原文，检查选项判断依据。','3 道题'],['matching','七选五','从指代、衔接与段落关系中选择。','5 空 / 7 选项'],['cloze','完形填空','根据情境与事件发展选择词语。','短篇入门 · 3 空'],['grammar','语法填空','结合结构、词形与语境完成句子。','短篇入门 · 3 空'],['writing','应用文','安排任务内容，再写清楚理由。','邮件写作'],['continuation','读后续写','围绕段首句安排人物行动与回应。','两段续写']];
function gxTrainingHome(){return `<section class="page compact gk-page">${pageTop('高考英语 · 专项练习','一次聚焦一种题型，按自己的需要进入。',goLink('返回高考英语','gaokao','btn tiny'))}${gkSource()}<div class="gx-ai-banner"><div><span class="gk-label">新增陪练</span><h2>一句微改</h2><p>只改一个问题，比较前后表达。可体验示例，也可带着自己的句子向 AI 提问。</p></div>${goLink('进入陪练','gaokao/ai','btn primary')}</div><div class="gx-specialties">${gxKinds.map(([k,t,desc,meta])=>`<article class="card gk-course"><span class="gk-label">${meta}</span><h2>${t}</h2><p>${desc}</p>${goLink('开始训练',['reading','writing','continuation'].includes(k)?'gaokao/'+k:'gaokao/special/'+k,'btn primary tiny')}</article>`).join('')}</div>${goLink('查看专项记录','gaokao/special-history','btn') }<p class="gk-note">当前每类提供一份原创入门任务，非完整题库。专项记录与原有阅读、写作记录分别查看。</p></section>`;}
function gxChoice(k,q,i){const r=gxRun(k);return `<fieldset><legend>${i+1}. ${q.stem}</legend>${q.options.map((o,j)=>`<label class="gk-option"><input type="radio" data-gx-kind="${k}" name="q${i}" value="${j}" required ${String(r.answers[i])===String(j)?'checked':''}><span>${'ABCD'[j]}. ${o}</span></label>`).join('')}${r.checked?`<div class="gk-feedback"><strong>${Number(r.answers[i])===q.answer?'与参考答案一致':'需要再检查'} · 参考 ${'ABCD'[q.answer]}</strong><p>${q.why}</p></div>`:''}</fieldset>`;}
function gxSpecial(k){const data=GXT[k];if(!data)return gxTrainingHome();const r=gxRun(k);let main='';if(k==='listening')main=`<p class="gk-note">${data.note}</p><div class="gx-listen-controls">${btn(icon(gxSpeaking?'pause':'play')+(gxSpeaking?' 停止播放':' 播放通知'),'gx-listen','','primary')}${btn(r.transcript?'隐藏原文':'显示原文','gx-transcript') }<span id="gx-listen-status" role="status">${gxSpeaking?'正在播放':'可播放示例音频'}</span></div><p class="gx-transcript" lang="en" ${r.transcript?'':'hidden'}>${data.audio}</p>${data.questions.map((q,i)=>gxChoice(k,q,i)).join('')}`;else if(k==='cloze')main=`<p>${data.intro}</p><p class="gx-long-text" lang="en">${data.parts.map((p,i)=>esc(p)+(i<data.questions.length?` <b class="gx-blank">(${i+1})</b> `:'')).join('')}</p>${data.questions.map((q,i)=>gxChoice(k,q,i)).join('')}`;else if(k==='grammar')main=`<p>${data.intro}</p><p class="gx-long-text" lang="en">${data.parts.map((p,i)=>esc(p)+(i<data.questions.length?` <b class="gx-blank">(${i+1})</b> `:'')).join('')}</p>${data.questions.map((q,i)=>`<label class="form-field"><span>${q.stem}</span><input data-gx-kind="${k}" name="q${i}" value="${esc(r.answers[i]||'')}" required maxlength="80" autocomplete="off" spellcheck="false"></label>${r.checked?`<div class="gk-feedback"><strong>${gxCorrect(k,i,r.answers[i])?'与参考答案一致':'需要再检查'} · 参考 ${q.answers.join(' / ')}</strong><p>${q.why}</p></div>`:''}`).join('')}`;else main=`<p>${data.intro}</p><div class="gx-matching-options">${data.options.map((o,i)=>`<p lang="en"><b>${'ABCDEFG'[i]}.</b> ${o}</p>`).join('')}</div>${data.parts.map(([before,after],i)=>`<section class="gx-match-paragraph"><p lang="en">${before}</p><label class="gx-match-label"><span>第 ${i+1} 空</span><select name="q${i}" data-gx-kind="${k}" required><option value="">选择句子</option>${data.options.map((o,j)=>`<option value="${j}" ${String(r.answers[i])===String(j)?'selected':''}>${'ABCDEFG'[j]}. ${o}</option>`).join('')}</select></label><p lang="en">${after}</p>${r.checked?`<div class="gk-feedback"><strong>${gxCorrect(k,i,r.answers[i])?'与参考答案一致':'需要再检查'} · 参考 ${'ABCDEFG'[data.answers[i]]}</strong><p>${data.why[i]}</p></div>`:''}</section>`).join('')}`;return `<section class="page compact gk-page">${pageTop(data.title,'独立作答后再核对；答案与草稿保存在当前浏览器。',goLink('返回专项练习','gaokao/special','btn tiny'))}${gkSource()}<div class="card gk-panel gx-special"><form data-form="gx-special" data-kind="${k}">${main}<div class="row wrap"><button type="submit" class="btn primary">核对本次训练</button>${btn('重新作答','gx-reset',`data-kind="${k}"`)}</div></form>${r.checked?`<p class="gk-note">已保存第 ${r.attempts.length} 次核对。${k==='listening'&&r.transcript?'本次已查看原文。':''}${goLink('查看专项记录','gaokao/special-history','editorial-text-link')}</p>`:''}</div></section>`;}
function gxCorrect(k,i,value){if(value===undefined||value==='')return false;if(k==='grammar')return GXT[k].questions[i].answers.includes(String(value).trim().toLowerCase().replace(/\s+/g,' '));return Number(value)===(k==='matching'?GXT[k].answers[i]:GXT[k].questions[i].answer);}
function gxSpecialHistory(){const rows=Object.entries(gxState().specialties).flatMap(([k,r])=>r.attempts.map(a=>({...a,kind:k}))).sort((a,b)=>b.at.localeCompare(a.at));return `<section class="page compact gk-page">${pageTop('高考英语 · 专项记录','按实际作答核对，不换算考试总分。',goLink('返回专项练习','gaokao/special','btn tiny'))}${rows.map(r=>`<article class="card gk-panel"><h2>${GXT[r.kind].title}</h2><p class="gk-note">${date(r.at)} · 参考一致 ${r.correct} / ${r.total}${r.transcript?' · 查看过原文':''}</p><details><summary>查看当次答案</summary>${Object.entries(r.answers).map(([i,a])=>`<p>第 ${Number(i)+1} 题：${r.kind==='grammar'?esc(a):'ABCDEFG'[Number(a)]} · ${gxCorrect(r.kind,Number(i),a)?'与参考一致':'需复查'}</p>`).join('')}</details>${goLink('继续此专项','gaokao/special/'+r.kind,'btn tiny')}</article>`).join('')||empty('还没有专项核对记录','完成一次听力、七选五、完形或语法填空训练后查看。',goLink('选择专项','gaokao/special','btn primary'))}</section>`;}
const GXGOALS={accuracy:'表达准确：只处理一处影响准确性的错误',detail:'内容具体：补出一个与任务有关的具体信息',connection:'句子衔接：让意思之间的关系更清楚'};
function gxPrompt(){const a=gxState().ai;return `你是一名高中英语教师。请进行“一句微改”陪练，不评分，不代写整篇文章。\n任务情境：${a.context||'未提供，请先询问学生想表达的意思。'}\n学生原句：${a.original}\n本轮目标：${GXGOALS[a.goal]}\n请核对语境，只选一个最值得修改的问题。按以下三段回复：\n1. 观察：引用原句中的具体片段，指出问题；如果无法判断，说明缺少什么。\n2. 追问：只问一个能帮助学生自己修改的问题。\n3. 建议：给一个简短提示，先不要给完整改写。\n不要编造学生未提供的经历或承诺提分；保留学生原意。`;}
function gxAiPage(){const a=gxState().ai,runs=gxState().aiRuns;return `<section class="page compact gk-page">${pageTop('AI 陪练 · 一句微改','一次只改一个问题，保留自己的原意与表达。',goLink('返回专项练习','gaokao/special','btn tiny'))}<div class="gx-ai-status"><strong>当前未连接在线模型</strong><span>示例建议为预设内容。真实 AI 陪练可复制任务到你使用的 AI，取得回复后粘贴回来。</span></div><div class="gx-ai-grid"><section class="card gk-panel"><span class="gk-label">01 / 选一句</span><h2>这次想把哪一句改好？</h2><label class="form-field"><span>任务情境 / 想表达的意思</span><input data-gxai="context" value="${esc(a.context)}" maxlength="800"></label><label class="form-field"><span>原句</span><textarea data-gxai="original" aria-label="微改原句" maxlength="2500" lang="en">${esc(a.original)}</textarea></label><label class="form-field"><span>本轮只关注</span><select data-gxai="goal">${Object.entries(GXGOALS).map(([k,t])=>`<option value="${k}" ${a.goal===k?'selected':''}>${t}</option>`).join('')}</select></label><div class="row wrap">${btn('从应用文取一句','gxai-source','data-kind="writing"','tiny')}${btn('从续写取一句','gxai-source','data-kind="continuation"','tiny')}</div><div class="row wrap">${btn('生成 AI 陪练任务','gxai-prompt','','primary')}${btn('体验示例建议','gxai-demo')}</div>${a.promptOpen?`<div class="gx-prompt"><label class="form-field"><span>复制到你使用的 AI</span><textarea readonly aria-label="AI陪练任务">${esc(gxPrompt())}</textarea></label>${btn('复制任务','gxai-copy','','tiny')}</div>`:''}</section><section class="card gk-panel"><span class="gk-label">02 / 看建议，再自己改</span><h2>把建议变成你的下一稿</h2><p class="gk-note" id="gxai-feedback-source">${a.feedbackSource==='demo'?'预设示例建议，非真实模型回复':a.feedbackSource==='external'?'你粘贴的外部回复，尚未经教师审核':'可以先体验示例，或粘贴外部 AI 的回复。'}</p><label class="form-field"><span>AI 回复 / 示例建议</span><textarea data-gxai="feedback" aria-label="陪练反馈" maxlength="10000">${esc(a.feedback)}</textarea></label><label class="form-field"><span>根据提示，自己修改这一句</span><textarea data-gxai="revision" aria-label="我的微改句子" maxlength="2500" lang="en">${esc(a.revision)}</textarea></label>${btn('保存前后对比','gxai-save','','primary')}<p class="gk-note">记录修改过程，不自动判断是否正确或打分。示例反馈只适用于示例原句。</p></section></div><section class="gk-panel card"><h2>我的微改记录</h2>${runs.length?runs.map(r=>`<article class="gx-ai-record"><span>${date(r.at)} · ${r.feedbackSource==='demo'?'预设示例':'外部回复 / 自填反馈'}</span><div><p><b>修改前</b><span lang="en">${esc(r.original)}</span></p><p><b>修改后</b><span lang="en">${esc(r.revision)}</span></p></div><details><summary>查看当时的建议</summary><p class="gx-feedback-text">${esc(r.feedback)}</p></details></article>`).join(''):'<p class="gk-note">完成一次修改后，这里会保留原句、新句与当时的建议。</p>'}</section></section>`;}
const gxBaseRoute=gkRoutePage;gkRoutePage=function(parts){if(parts[1]==='special')return parts[2]?gxSpecial(parts[2]):gxTrainingHome();if(parts[1]==='special-history')return gxSpecialHistory();if(parts[1]==='ai')return gxAiPage();return gxBaseRoute(parts);};
const gxBaseHome=gkHome;gkHome=function(){return gxBaseHome().replace('<div class="gk-courses">',`<div class="gx-ai-banner"><div><span class="gk-label">按题型学习</span><h2>高考英语专项练习</h2><p>听力、阅读、七选五、完形、语法填空与写作，选择这次要练的一项。</p></div><div class="row wrap">${goLink('进入专项练习','gaokao/special','btn primary')}${goLink('一句微改陪练','gaokao/ai','btn')}</div></div><div class="gk-courses">`);};
let gxSpeaking=false;
function gxStopSpeech(){if(gxSpeaking)stopPracticeAudio();gxSpeaking=false;}
const gxBaseRender=render;render=function(preserve=false){gxStopSpeech();gxBaseRender(preserve);if(entrySession&&route.includes('gaokao/special'))document.title='高考英语 · 专项练习 | 得言 Deyan';if(entrySession&&route==='gaokao/ai')document.title='高考英语 · 一句微改 | 得言 Deyan';};
document.addEventListener('input',e=>{const t=e.target;if(t.dataset.gxKind){const r=gxRun(t.dataset.gxKind),i=t.name.slice(1);r.answers[i]=t.value;r.checked=false;persist();$$('.gk-feedback').forEach(x=>x.remove());}if(t.dataset.gxai){const a=gxState().ai,field=t.dataset.gxai;a[field]=t.value;if(field==='feedback'){a.feedbackSource='external';if($('#gxai-feedback-source'))$('#gxai-feedback-source').textContent='你粘贴或填写的回复，尚未经教师审核';}if(['original','context'].includes(field)&&a.feedback){a.feedback='';a.feedbackSource='';const f=$('[data-gxai="feedback"]');if(f)f.value='';if($('#gxai-feedback-source'))$('#gxai-feedback-source').textContent='原句或情境已更新，请重新取得对应建议。';}if(a.promptOpen&&$('[aria-label="AI陪练任务"]'))$('[aria-label="AI陪练任务"]').value=gxPrompt();persist();}},true);
document.addEventListener('change',e=>{const t=e.target;if(t.dataset.gxKind&&(t.tagName==='SELECT'||t.type==='radio')){const r=gxRun(t.dataset.gxKind);r.answers[t.name.slice(1)]=t.value;r.checked=false;persist();$$('.gk-feedback').forEach(x=>x.remove());}if(t.dataset.gxai==='goal'){const a=gxState().ai;a.goal=t.value;a.feedback='';a.feedbackSource='';persist();render(true);}},true);
document.addEventListener('submit',e=>{if(e.target.dataset.form!=='gx-special')return;e.preventDefault();e.stopImmediatePropagation();const k=e.target.dataset.kind,r=gxRun(k),values=Object.fromEntries(new FormData(e.target)),total=k==='matching'?5:GXT[k].questions.length;if(Object.values(values).some(v=>!String(v).trim()))return toast('请先完成当前所有题目');if(k==='matching'&&new Set(Object.values(values)).size<5)return toast('七选五的每个选项最多使用一次，请检查重复选择');r.answers=Object.fromEntries(Object.entries(values).map(([n,v])=>[n.slice(1),v]));r.checked=true;r.attempts.push({at:now(),answers:{...r.answers},correct:Array.from({length:total},(_,i)=>gxCorrect(k,i,r.answers[i])).filter(Boolean).length,total,transcript:k==='listening'&&r.transcript});persist();render(true);},true);
document.addEventListener('click',async e=>{const b=e.target.closest('[data-action]'),action=b?.dataset.action;if(!action||!action.startsWith('gx-')&&!action.startsWith('gxai-'))return;e.preventDefault();e.stopImmediatePropagation();if (action==='gx-listen') {
  const status = $('#gx-listen-status');
  const reset = text => {
    gxStopSpeech();
    b.innerHTML = icon('play')+' 播放通知';
    status.textContent = text;
  };
  if (gxSpeaking) {
    reset('已停止');
    return;
  }
  stopAudio();
  gxSpeaking = true;
  const audio = practiceAudio = new Audio();
  b.innerHTML = icon('pause')+' 停止播放';
  status.textContent = '正在播放';
  audio.onended = () => reset('播放结束');
  const fail = () => {
    if (practiceAudio===audio) reset('音频暂无法播放，可查看原文');
  };
  audio.onerror = fail;
  playPracticeClip(audio,25).catch(fail);
  return;
}
if (action==='gx-transcript') {
  const r = gxRun('listening');
  r.transcript = !r.transcript;
  $('.gx-transcript').hidden = !r.transcript;
  b.textContent = r.transcript?'隐藏原文':'显示原文';
  persist();
  return;
}
if(action==='gx-reset'){const r=gxRun(b.dataset.kind);r.answers={};r.checked=false;r.transcript=false;persist();render(true);return;}const a=gxState().ai;switch(action){case'gxai-source':{const d=gkState().docs[b.dataset.kind],text=b.dataset.kind==='writing'?d.draft:d.paragraphs.find(p=>p.trim())||'';if(!text.trim())return toast('对应草稿还没有文字，先写一句再回来');a.original=text.replace(/^Dear[^\n]*\n/i,'').trim().match(/[^.!?]+[.!?]?/)?.[0]?.trim()||text.trim();a.context=b.dataset.kind==='writing'?GK.writing.prompt:'读后续写：'+GK.continuation.title;a.feedback='';a.feedbackSource='';a.revision='';persist();render(true);break;}case'gxai-prompt':if(!a.original.trim())return toast('请先输入一句自己的英文');a.promptOpen=true;persist();render(true);break;case'gxai-copy':try{await navigator.clipboard.writeText(gxPrompt());toast('AI陪练任务已复制');}catch(_){modal('复制 AI 陪练任务',`<label class="form-field"><span>当前环境无法直接复制，请选中下方文字手动复制。</span><textarea readonly class="gx-copy-fallback">${esc(gxPrompt())}</textarea></label>`);}break;case'gxai-demo':if(a.original.trim()!=='Reading help us understand the world.'||a.goal!=='accuracy')return toast('示例适用于默认原句与“表达准确”目标；自己的句子请生成AI任务取得对应建议');a.feedback='观察：原句中的 Reading 作主语，help 的形式需要检查。\n追问：当动名词短语作主语时，一般现在时的谓语应使用什么形式？\n建议：本轮只改谓语形式，保留原句想表达的意思。';a.feedbackSource='demo';persist();render(true);break;case'gxai-save':if(!a.original.trim()||!a.revision.trim()||!a.feedback.trim())return toast('请保留原句、建议和你自己修改后的句子');if(a.original.trim()===a.revision.trim())return toast('前后文字相同，先完成一处修改再保存');gxState().aiRuns.unshift({id:uid(),at:now(),original:a.original,revision:a.revision,context:a.context,goal:a.goal,feedback:a.feedback,feedbackSource:a.feedbackSource});persist();render(true);toast('前后对比已保存，不自动判分');break;}},true);

/* Word practice: authored contexts, explicit hints, and browser-local recall history. */
const WL_BANKS = {
  junior: {name:'初中英语',focus:'校园用语 · 熟词换义'},
  gaokao: {name:'高中英语',focus:'熟词语境义 · 常用搭配'}
};
const WL_WORDS=[
{id:'address',bank:'gaokao',term:'address',meaning:'地址；处理；向……讲话',senses:[['Please write your address on the form.',['地址','演讲','处理'],'地址是这里需要填写的信息。',0],['The school will address the problem of food waste.',['记录地址','处理问题','发表演讲'],'address the problem 表示处理这一问题。',1],['The head teacher will address the students this morning.',['向学生讲话','给学生写信','管理学生住址'],'address 后接听众，表示向他们讲话。',0]],warm:'We need to address this problem together.',gloss:'我们需要一起处理这个问题。',test:'The new plan will help us ____ the problem of food waste.',answer:'address',hint:'处理、应对；与 the problem 搭配',note:'address a problem：处理问题。此处 help us 后用动词原形。'},
{id:'charge',bank:'gaokao',term:'charge',meaning:'收费；充电；负责',senses:[['They charge ten pounds for a ticket.',['充电','收费','指控'],'charge … for … 表示为某事收取费用。',1],['I need to charge my phone.',['给手机充电','买手机','使用手机'],'charge a phone 表示给手机充电。',0],['Who is in charge of the school library?',['支付费用','提出指控','负责管理'],'in charge of 是固定搭配，表示负责。',2]],warm:'Who is in charge of the meeting?',gloss:'谁负责这次会议？',test:'Ms Li is in ____ of the reading club.',answer:'charge',hint:'in … of：负责',note:'in charge of 表示负责某项工作或活动。'},
{id:'manage',bank:'gaokao',term:'manage',meaning:'管理；设法做到',senses:[['She manages a small bookshop.',['参观','管理','购买'],'manage a business 表示管理一家企业。',1],['Did you manage to finish the report?',['设法完成','计划取消','拒绝完成'],'manage to do 强调最终设法做到了某事。',0],['He can manage on his own.',['独自离开','独自睡觉','独自应付'],'manage 在这里表示能够应付。',2]],warm:'I managed to finish the work on time.',gloss:'我设法按时完成了工作。',test:'With a little help, you can ____ to finish the task today.',answer:'manage',hint:'设法做到；… to do',note:'can 后接原形；manage to do 表示设法完成。'},
{id:'turn',bank:'junior',term:'turn',meaning:'转弯；轮次；变得',
 senses:[['Turn left at the library.',['轮到','向左转','离开'],'地点前的 turn left 指向左转弯。',1],["It is your turn to read.",['轮到你','让你转弯','你改变了'],'your turn 表示轮到你。',0],['The leaves turn yellow in autumn.',['转身','轮流','变成'],'turn 接颜色表示变化。',2]],
 warm:'It is my turn to clean the board.',gloss:'轮到我擦黑板了。',test:'It is your ____ to read the story.',answer:'turn',hint:'物主代词 + 表示轮次的名词',note:'It is your turn to do something 表示轮到你做某事。'},
{id:'save',bank:'junior',term:'save',meaning:'节省；救助；保存',
 senses:[['We can save water at school.',['浪费','流动','节省'],'save water 表示节约用水。',2],['The boy helped save a small bird.',['救助','饲养','观察'],'save a bird 在这里指挽救小鸟。',0],['Please save your work before you leave.',['展示','保存','借出'],'在电脑上 save your work 表示保存文件。',1]],
 warm:'A short shower can save water.',gloss:'缩短淋浴时间可以省水。',test:'Turn off the tap to ____ water.',answer:'save',hint:'关掉水龙头可以节约什么？',note:'to 后接动词原形，save water 是节约用水。'},
{id:'light',bank:'junior',term:'light',meaning:'光；轻的；点燃',
 senses:[['This schoolbag is light.',['浅色的','不重的','明亮的'],'这里描述书包的重量。',1],['We read by the light of the window.',['光','重量','声音'],'the light of the window 指窗边的光线。',0],['Dad will light the candles.',['收起','吹灭','点燃'],'light 作动词，表示点燃。',2]],
 warm:'My bag is light today.',gloss:'我今天的书包很轻。',test:'This box is ____ enough for me to carry.',answer:'light',hint:'和 heavy 相反',note:'light enough to carry 表示轻到可以拿动。'}
];
D.vocab = WL_WORDS.map(word=>[word.term, word.meaning, word.warm]);
function wlState() {
  const state = S.wordLab ||= {bank:'junior',saved:[],stats:{},history:[],run:null};
  if (!Object.hasOwn(WL_BANKS,state.bank)) state.bank = 'junior';
  if (state.run && state.run.bank!=='mine' && !Object.hasOwn(WL_BANKS,state.run.bank)) {
    state.archivedRun = state.run;
    state.run = null;
  }
  return state;
}
function wlNorm(v){return String(v||'').trim().toLowerCase().replace(/\s+/g,' ');}
function wlKey(t){return wlNorm(t);}
function wlContextKey(item) {
  return 'ctx:' + JSON.stringify([item.term,item.meaning,item.example||'',item.source||''].map(wlNorm));
}
function wlMine() {
  const saved = wlState().saved.map(id => WL_WORDS.find(word => word.id === id)).filter(Boolean)
    .map(word => ({term:word.term,meaning:word.meaning,example:word.warm,source:'词语练场 · 原创例句'}));
  const books = S.books.flatMap(book => book.words.map(word => ({...word,source:word.source||book.name})));
  const expressions = (S.expressions||[]).filter(entry => !entry.archived && entry.type==='word')
    .flatMap(entry => [{context:entry.context,source:entry.source},...(entry.contexts||[])].map(context =>
      ({term:entry.expression,meaning:entry.meaning,example:context.context,source:context.source?.label||'词汇与表达'})));
  return [...new Map([...saved,...books,...expressions].filter(item => item.term && item.meaning)
    .map(item => [wlContextKey(item),item])).values()];
}
function wlDue(item) {
  const stat = wlState().stats[wlContextKey(item)];
  return !stat?.due || Date.parse(stat.due) <= Date.now();
}
function wlMark(term,result,contextKey) {
  const stats = wlState().stats, key = contextKey || wlKey(term);
  const streak = result==='independent'?(stats[key]?.streak||0)+1:0;
  const days = result==='independent'?(streak>=2?3:1):0;
  stats[key] = {last:now(),result,streak,due:new Date(Date.now()+days*86400000).toISOString()};
}
function wlBadge(result){return {independent:'独立答出',hinted:'提示后答出',revealed:'看答案后完成',wrong:'需要再练'}[result]||'尚未训练';}
function wlTop(title,desc,back=true){return `<div class="wl-heading"><div><span class="editorial-kicker">WORD PRACTICE / 词语练场</span><h1>${title}</h1><p>${desc}</p></div>${back?goLink('返回词语练场','word-lab','btn tiny'):''}</div>`;}
function wlHome(initialBank){const w=wlState(),recent=w.history.find(item=>item.bank==='mine'||Object.hasOwn(WL_BANKS,item.bank)),bank=initialBank||(WL_BANKS[w.bank]?w.bank:'gaokao'),mine=wlMine(),due=mine.filter(wlDue).length,run=w.run,hasRun=run&&run.index<run.tasks.length;return `<section class="page compact wl-page">${wlTop('认识一个词，再往前一步。','换个语境读懂，离开提示想起。每一轮，从三个词开始。',false)}<div class="wl-bank-tabs" role="group" aria-label="选择训练方向">${Object.entries(WL_BANKS).map(([k,v])=>`<button data-action="wl-bank" data-bank="${k}" class="${bank===k?'is-active':''}" aria-pressed="${bank===k}">${v.name}</button>`).join('')}</div><div class="wl-home-grid"><article class="wl-feature"><span class="wl-eyebrow">01 / 今天，练三个词</span><h2>熟悉的词，<br>换个句子还认识吗？</h2><p>${WL_BANKS[bank].focus}。先判断语境中的意思，再把词用回新的句子。</p><div class="wl-word-strip">${WL_WORDS.filter(x=>x.bank===bank).map(x=>`<span lang="en">${x.term}</span>`).join('')}</div><div class="row wrap">${btn('开始今日训练 '+icon('arrow'),'wl-start',`data-bank="${bank}"`,'primary')}${hasRun?goLink('继续未完成的一轮','word-lab/practice','btn'):''}</div><span class="wl-footnote">3 个词 · 6 道任务 · 原创教学示例</span></article><aside class="wl-side"><span class="wl-eyebrow">02 / 练习我的生词</span><h2>让自己的词，<br>再见一次。</h2><p>阅读中收藏的词与练场里留下的词，都回到这里。</p><div class="wl-personal-count"><strong>${due}</strong><span>个待回练 <small>共收藏 ${mine.length} 个词</small></span></div>${goLink('查看并回练 '+icon('arrow'),'word-lab/mine','btn')}<p class="wl-footnote">未独立答出的词保留待练；独立答出后，1 天再见。</p></aside></div><div class="wl-methods"><div><span>读懂</span><h3>熟词换场</h3><p>在具体句子里判断词义，查看为什么。</p></div><div><span>想起</span><h3>一句唤醒</h3><p>先读一句，再换一个句子填回目标词。</p></div><div><span>留下</span><h3>我的词，再见一次</h3><p>保留原句与来源，按需回练。</p></div></div><div class="wl-footer-links">${goLink('选择词库','word-lab/banks','editorial-text-link')}${goLink('管理生词本','vocabulary','editorial-text-link')}${goLink('词汇与表达','expressions','editorial-text-link')}<span>当前 ${WL_WORDS.length} 个精选示例词 · 未接入在线 AI</span></div>${recent?`<section class="wl-recent"><h2>最近一轮</h2><p>${date(recent.at)} · ${recent.name} · ${recent.independent} 次独立答出，${recent.assisted} 次借助提示或答案</p><p class="wl-footnote">训练表现不等同于长期掌握程度。</p></section>`:''}</section>`;}
function wlBanks(){return `<section class="page compact wl-page">${wlTop('选一个方向，练得具体。','按训练重点组织的精选示例词，不是完整考试词表。')}<div class="wl-bank-grid">${Object.entries(WL_BANKS).map(([k,v])=>`<article class="card wl-bank-card"><span class="wl-eyebrow">${v.focus}</span><h2>${v.name}</h2><p class="wl-bank-words" lang="en">${WL_WORDS.filter(x=>x.bank===k).map(x=>x.term).join(' / ')}</p><p>3 个词 · 多语境辨义与句子填词</p>${btn('开始这一组','wl-start',`data-bank="${k}"`,'primary')}</article>`).join('')}</div></section>`;}
function wlMakeRun(bank){const w=wlState(),round=w.history.filter(h=>h.bank===bank).length,words=WL_WORDS.filter(x=>x.bank===bank),tasks=words.flatMap(d=>{const sense=d.senses[round%d.senses.length];return [{mode:'sense',id:d.id,term:d.term,sentence:sense[0],options:sense[1],why:sense[2],correct:sense[3],source:WL_BANKS[bank].name+' · 原创例句'},{mode:'recall',id:d.id,term:d.term,warm:d.warm,gloss:d.gloss,test:d.test,answer:d.answer,hint:d.hint,note:d.note,source:WL_BANKS[bank].name+' · 原创例句'}];});w.run={id:uid(),bank,name:WL_BANKS[bank].name+' · 三词训练',tasks,index:0,phase:'question',input:'',choice:null,hint:0,feedback:null,results:[],started:now()};persist();navigate('word-lab/practice');}
function wlMyRun(all=false){const list=wlMine().filter(x=>all||wlDue(x)).slice(0,6);if(!list.length)return toast('暂时没有待回练词，可查看全部收藏词');const tasks=list.map(d=>{const escaped=d.term.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'),rx=new RegExp('\\b'+escaped+'\\b','i'),context=d.example||'',has=rx.test(context);return {mode:'personal',contextKey:wlContextKey(d),term:d.term,meaning:d.meaning,test:has?context.replace(rx,'____'):'',original:context,answer:d.term,hint:d.meaning,note:'个人词条参考：'+d.meaning,source:d.source};});wlState().run={id:uid(),bank:'mine',name:'我的生词回练',tasks,index:0,phase:'question',input:'',choice:null,hint:0,feedback:null,results:[],started:now()};persist();navigate('word-lab/practice');}
function wlMinePage(){const items=wlMine(),due=items.filter(wlDue).length;return `<section class="page compact wl-page">${wlTop('我的词，再见一次。','从阅读与训练里留下的词，带着自己的语境回来。')}<div class="wl-mine-toolbar"><p><strong>${due}</strong> 条语境待回练 / 共 ${items.length} 条</p><div class="row wrap">${items.length?btn(due?'开始待回练':'全部再练一次','wl-mine-start',due?'':'data-all="true"','primary'):''}${due>0&&due<items.length?btn('全部再练','wl-mine-start','data-all="true"'):''}${goLink('添加或管理生词','vocabulary/book/my','btn')}</div></div>${items.length?`<div class="wl-mine-list" data-local-list>${items.map(x=>{const st=wlState().stats[wlContextKey(x)];return `<article><div><h2 lang="en">${esc(x.term)}</h2><p>${esc(x.meaning)}</p>${x.example?`<p class="wl-original" lang="en">${esc(x.example)}</p>`:'<p class="wl-footnote">未保存例句，本轮将根据释义回忆拼写。</p>'}<span class="wl-footnote">${esc(x.source)}</span></div><div><span class="wl-status">${wlDue(x)?'待回练':date(st.due)+' 后回练'}</span><p class="wl-footnote">${wlBadge(st?.result)}</p></div></article>`;}).join('')}</div>`:`<div class="wl-empty"><h2>先留下一个想练的词。</h2><p>在今日训练中点击“留下这个词”，或从阅读中加入生词本。</p>${btn('先练三个词','wl-start',`data-bank="${wlState().bank}"`,'primary')}</div>`}<p class="wl-footnote">回练规则：首次独立答出后隔 1 天；连续独立答出后隔 3 天；借助提示、看过答案或答错的词继续待练。此规则用于本版体验，可随时主动回练。</p></section>`;}
function wlPractice(){const w=wlState(),r=w.run;if(!r)return `<section class="page compact wl-page">${wlTop('从一组词开始。','选择一个训练方向，即可开始。')}${goLink('选择词库','word-lab/banks','btn primary')}</section>`;if(r.index>=r.tasks.length)return wlSummary(r);const t=r.tasks[r.index],f=r.feedback,learning=t.mode==='recall'&&r.phase==='question',saved=w.saved.includes(t.id),progress=Math.round(r.index/r.tasks.length*100);return `<section class="page compact wl-page wl-practice">${wlTop(r.name,'同一轮内的输入与步骤自动保留。离开后可以继续。')}<div class="wl-progress-head"><span>${t.mode==='sense'?'熟词换场':t.mode==='personal'?'我的生词回练':'一句唤醒'} / ${t.mode==='sense'?'判断词义':learning?'先读一句':'试着想起'}</span><span>${r.index+1} / ${r.tasks.length}</span></div><div class="wl-progress" role="progressbar" aria-label="本轮完成进度" aria-valuenow="${r.index}" aria-valuemin="0" aria-valuemax="${r.tasks.length}"><span style="width:${progress}%"></span></div><article class="wl-task"><div class="wl-task-top"><span class="wl-eyebrow">${t.mode==='sense'?'这个词，在这里是什么意思？':learning?'先读懂这一句，再换个语境。':t.test?(t.mode==='personal'?'回到收藏时的原句，试着想起。':'把刚才学过的词，填回新句子。'):'根据词条释义，回忆这个词。'}</span>${t.id?btn(saved?'已留下':'＋ 留下这个词','wl-save',`data-id="${t.id}" aria-pressed="${saved}"`,'tiny'):''}</div>${t.mode==='sense'?`<p class="wl-sentence" lang="en">${wlEmphasise(t.sentence,t.term)}</p><form data-form="wl-answer"><fieldset class="wl-options"><legend class="sr-only">选择当前词义</legend>${t.options.map((o,i)=>`<label class="${f?(i===t.correct?'is-correct':r.choice===i?'is-wrong':''):''}"><input type="radio" name="sense" value="${i}" ${r.choice===i?'checked':''} ${f?'disabled':''}><span>${String.fromCharCode(65+i)}<b>${esc(o)}</b></span></label>`).join('')}</fieldset>${!f?'<button type="submit" class="btn primary">确认判断</button>':''}</form>`:learning?`<p class="wl-sentence" lang="en">${wlEmphasise(t.warm,t.term)}</p><p class="wl-translation">${esc(t.gloss)}</p>${btn('记住了，换句试试 '+icon('arrow'),'wl-recall','','primary')}`:`${t.test?`<p class="wl-sentence" lang="en">${esc(t.test)}</p>`:`<p class="wl-meaning-cue">${esc(t.meaning)}</p>`}<form data-form="wl-answer"><label class="wl-input-label"><span>输入目标词${t.mode==='personal'?'（按收藏词条的拼写）':''}</span><input name="word" aria-label="输入目标词" value="${esc(r.input)}" placeholder="试着独立想起…" autocomplete="off" autocapitalize="off" spellcheck="false" ${f?'readonly':''}></label>${!f?`<div class="row wrap"><button type="submit" class="btn primary">核对答案</button>${btn(r.hint===0?'给我一点提示':r.hint===1?'再提示一点':'查看答案','wl-hint','','soft')}${r.hint<2?btn('暂时想不起','wl-reveal','','soft'):''}</div>`:''}</form>${r.hint>0?`<div class="wl-hint" role="status"><b>提示 ${r.hint}</b><p>${r.hint===1?esc(t.hint):esc(t.hint)+' · 首字母 '+esc(t.answer[0])+' · '+t.answer.length+' 个字符'}</p></div>`:''}`}${f?`<div class="wl-feedback ${f.correct?'positive':'needs-work'}" role="status"><span>${f.label}</span><h3>${t.mode==='sense'?esc(t.options[t.correct]):esc(t.answer)}</h3><p>${esc(t.mode==='sense'?t.why:t.note)}</p>${t.mode==='sense'?wlSenseMap(t.id):''}${t.mode==='personal'&&t.original?`<p lang="en">${esc(t.original)}</p>`:''}${btn(r.index===r.tasks.length-1?'查看本轮结果':'下一步 '+icon('arrow'),'wl-next','','primary')}</div>`:''}<p class="wl-source">${esc(t.source)}${t.mode==='personal'?' · 按收藏词条核对，不判断其他合理表达':''}</p></article><p class="wl-footnote">辨认词义和主动回忆分别记录；看过提示或答案，不计为独立答出。</p></section>`;}
function wlEmphasise(sentence,term){const escaped=term.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');return esc(sentence).replace(new RegExp('\\b'+escaped+'\\b','gi'),m=>'<mark>'+m+'</mark>');}
function wlFinishAnswer(correct,revealed=false){const r=wlState().run,t=r.tasks[r.index];if(r.feedback)return;const result=revealed?'revealed':!correct?'wrong':r.hint?'hinted':'independent',label=t.mode==='sense'?(correct?'语境判断正确':'再看一次原句'):wlBadge(result);r.feedback={correct,label,result};r.results.push({term:t.term,mode:t.mode,result,correct,input:r.input,choice:r.choice});if(t.mode!=='sense'){wlMark(t.term,result,t.contextKey);if(result!=='independent'&&t.id&&!wlState().saved.includes(t.id))wlState().saved.push(t.id);}persist();render(true);$('#main .wl-feedback')?.scrollIntoView({block:'nearest'});}
function wlSummary(r){const items=r.results.filter(x=>x.mode!=='sense'),ind=items.filter(x=>x.result==='independent').length,assisted=items.filter(x=>['hinted','revealed'].includes(x.result)).length,sense=r.results.filter(x=>x.mode==='sense');return `<section class="page compact wl-page wl-summary">${wlTop('这一次，你想起了哪些？','记下真实的训练表现，为下一次回练留一点依据。')}<div class="wl-summary-stats"><div><strong>${ind}</strong><span>独立回忆</span></div><div><strong>${assisted}</strong><span>借助提示或答案</span></div><div><strong>${items.length-ind-assisted}</strong><span>需要再练</span></div></div>${sense.length?`<p class="wl-footnote">语境辨义：${sense.filter(x=>x.correct).length} / ${sense.length} 次正确，与主动回忆分别统计。</p>`:''}<div class="wl-result-list">${items.map(x=>`<div><strong lang="en">${esc(x.term)}</strong><span>${wlBadge(x.result)}</span>${WL_WORDS.some(d=>d.term===x.term)?btn(wlState().saved.includes(x.term)?'已留下':'留下这个词','wl-save',`data-id="${x.term}"`,'tiny'):''}</div>`).join('')}</div><div class="row wrap">${goLink('回到词语练场','word-lab','btn primary')}${goLink('查看我的生词','word-lab/mine','btn')}</div><p class="wl-footnote">本轮结果已保存。答对一次不等于长期掌握，提示记录会影响下次回练安排。</p></section>`;}
function wlRoute(parts){switch(parts[1]){case'practice':return wlPractice();case'mine':return wlMinePage();case'banks':return wlBanks();case'junior':case'gaokao':return wlHome(parts[1]);default:return wlHome();}}
document.addEventListener('input',e=>{if(e.target.closest('[data-form="wl-answer"]')&&e.target.name==='word'){wlState().run.input=e.target.value;persist();}},true);
document.addEventListener('change',e=>{if(e.target.closest('[data-form="wl-answer"]')&&e.target.name==='sense'){wlState().run.choice=Number(e.target.value);persist();}},true);
document.addEventListener('submit',e=>{if(e.target.dataset.form!=='wl-answer')return;e.preventDefault();e.stopImmediatePropagation();const r=wlState().run,t=r.tasks[r.index];if(t.mode==='sense'){if(r.choice===null)return toast('先选择一个当前语境中的意思');wlFinishAnswer(r.choice===t.correct);}else{if(!r.input.trim())return toast('先输入你的答案，也可以选择“暂时想不起”');wlFinishAnswer(wlNorm(r.input)===wlNorm(t.answer));}},true);
document.addEventListener('click',e=>{const b=e.target.closest('[data-action]'),a=b?.dataset.action;if(!a?.startsWith('wl-'))return;e.preventDefault();e.stopImmediatePropagation();const w=wlState(),r=w.run;switch(a){case'wl-bank':if(WL_BANKS[b.dataset.bank]){w.bank=b.dataset.bank;persist();if(/^word-lab\/(junior|gaokao)$/.test(route))navigate('word-lab/'+w.bank);else render(true);}break;case'wl-start':if(r&&r.index<r.tasks.length){modal('继续，还是重新开始？',`<p>还有一轮“${esc(r.name)}”未完成。开始新一轮会替换当前草稿，已保存的历史结果会保留。</p><div class="dialog-actions">${btn('继续上轮','wl-resume','','primary')}${btn('开始新一轮','wl-restart',`data-bank="${b.dataset.bank}"`)}</div>`);}else wlMakeRun(WL_BANKS[b.dataset.bank]?b.dataset.bank:'gaokao');break;case'wl-resume':$('#dialog').close();navigate('word-lab/practice');break;case'wl-restart':$('#dialog').close();wlMakeRun(WL_BANKS[b.dataset.bank]?b.dataset.bank:'gaokao');break;case'wl-mine-start':if(r&&r.index<r.tasks.length){modal('保留当前训练？',`<p>开始生词回练会替换未完成的训练草稿。</p><div class="dialog-actions">${btn('继续原来的训练','wl-resume','','primary')}${btn('开始生词回练','wl-mine-confirm',b.dataset.all?'data-all="true"':'')}</div>`);}else wlMyRun(!!b.dataset.all);break;case'wl-mine-confirm':$('#dialog').close();wlMyRun(!!b.dataset.all);break;case'wl-save':if(!w.saved.includes(b.dataset.id)&&WL_WORDS.some(x=>x.id===b.dataset.id)){w.saved.push(b.dataset.id);persist();b.textContent='已留下';b.setAttribute('aria-pressed','true');toast('已加入“我的词”，可以回练');}break;case'wl-recall':r.phase='recall';persist();render(true);$('[name="word"]')?.focus({preventScroll:true});break;case'wl-hint':if(r&&!r.feedback){r.hint=Math.min(2,r.hint+1);if(r.hint===2&&b.textContent==='查看答案')wlFinishAnswer(false,true);else{persist();render(true);$('[name="word"]')?.focus({preventScroll:true});}}break;case'wl-reveal':wlFinishAnswer(false,true);break;case'wl-next':if(!r?.feedback)return;r.index++;r.phase='question';r.input='';r.choice=null;r.hint=0;r.feedback=null;if(r.index>=r.tasks.length){const recall=r.results.filter(x=>x.mode!=='sense');w.history.unshift({id:r.id,bank:r.bank,name:r.name,at:now(),independent:recall.filter(x=>x.result==='independent').length,assisted:recall.filter(x=>['hinted','revealed'].includes(x.result)).length,results:r.results});w.history=w.history.slice(0,100);}persist();render();break;}},true);
const wlBaseExpressions=expressionsPage;expressionsPage=function(sub){const html=wlBaseExpressions(sub);if(sub)return html;return html.replace(/(<section[^>]*>)/,'$1'+`<div class="wl-expression-entry"><div><strong>词语练场</strong><p>换个语境读懂，再试着独立想起。</p></div>${goLink('开始单词训练','word-lab','btn primary tiny')}</div>`);};

function wlSenseMap(id){const d=WL_WORDS.find(x=>x.id===id);return d?`<details class="wl-sense-map"><summary>同一个词，还有这些用法</summary>${d.senses.map(s=>`<div><b>${esc(s[1][s[3]])}</b><p lang="en">${wlEmphasise(s[0],d.term)}</p></div>`).join('')}</details>`:'';}
const wlBaseRender=render;render=function(preserve=false){wlBaseRender(preserve);if(entrySession&&route.split('/')[0]==='word-lab')document.title='词语练场 | 得言 Deyan';};

const welcomeHome = document.querySelector('.hp-home')?.outerHTML || document.querySelector('#welcome-home')?.innerHTML || '';
welcomePage = function() { return welcomeHome; };
const renderPublicHome = render;
render = function(preserve = false) {
  renderPublicHome(preserve);
  if (route === 'welcome') document.dispatchEvent(new Event('deyan:home-rendered'));
};

// The document is the fullscreen target so dialogs and answer sheets stay available.
let trainingFocus = false;
let trainingNativeFullscreen = false;
let trainingFullscreenPending = false;

function isTrainingRoute() {
  const [section, part, item] = route.split('/');
  if (['exam', 'analysis', 'pg'].includes(section)) return true;
  if (section === 'workshop') return Boolean(part);
  if (section === 'vocabulary') return part === 'study';
  if (section === 'review') return part === 'session';
  if (section === 'expressions' || section === 'word-lab') return part === 'practice';
  if (section !== 'gaokao') return false;
  return ['reading', 'review', 'writing', 'continuation', 'ai'].includes(part)
    || (part === 'special' && Object.hasOwn(GXT, item));
}

function updateTrainingFullscreen() {
  document.body.classList.toggle('deyan-training-focus', trainingFocus);
  const button = $('#deyan-training-fullscreen');
  if (!button) return;
  const label = trainingFocus
    ? (trainingNativeFullscreen ? '退出全屏' : '退出专注模式')
    : '全屏训练';
  button.innerHTML = icon(trainingFocus ? 'minimize' : 'fullscreen') + '<span>' + label + '</span>';
  button.setAttribute('aria-pressed', String(trainingFocus));
  button.title = trainingFocus ? '按 Esc 退出' : '全屏训练';
}

function stopTrainingFullscreen() {
  trainingFocus = false;
  const owned = trainingNativeFullscreen;
  trainingNativeFullscreen = false;
  updateTrainingFullscreen();
  if (owned && document.fullscreenElement && document.exitFullscreen) {
    document.exitFullscreen().catch(() => {});
  }
}

const trainingBaseRender = render;
render = function(preserve = false) {
  trainingBaseRender(preserve);
  document.title = document.title.replace(/得言/g, '得言 DEYAN');
  if (!isTrainingRoute()) {
    if (trainingFocus) stopTrainingFullscreen();
    return;
  }
  $('#main').insertAdjacentHTML('afterbegin', '<div class="deyan-training-toolbar"><button type="button" class="btn tiny" id="deyan-training-fullscreen" aria-pressed="false"></button></div>');
  updateTrainingFullscreen();
};

document.addEventListener('click', async event => {
  const button = event.target.closest('#deyan-training-fullscreen');
  if (!button || trainingFullscreenPending) return;
  if (trainingFocus) {
    stopTrainingFullscreen();
    return;
  }

  trainingFullscreenPending = true;
  trainingFocus = true;
  try {
    if (!document.fullscreenElement && document.documentElement.requestFullscreen) {
      await document.documentElement.requestFullscreen();
      trainingNativeFullscreen = true;
    }
  } catch (_) {
    // Embedded previews can deny browser fullscreen. Use the same focused layout.
  } finally {
    trainingFullscreenPending = false;
    if (!isTrainingRoute() || !trainingFocus) stopTrainingFullscreen();
    else updateTrainingFullscreen();
  }
});

document.addEventListener('fullscreenchange', () => {
  if (trainingNativeFullscreen && !document.fullscreenElement) {
    trainingNativeFullscreen = false;
    trainingFocus = false;
    updateTrainingFullscreen();
  }
});

document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && trainingFocus && !document.fullscreenElement && !$('#dialog')?.open) {
    stopTrainingFullscreen();
  }
});
/* Learning navigation and sentence-level revision. */
function schoolRevision(doc) {
  return doc && (doc.exam==='junior'||doc.exam==='gaokao');
}
reviewPage = function() {
  const wrong = gkState().reading.attempts.at(-1)?.wrong?.length||0;
  return `<section class="page compact">${pageTop('错题复习','根据上一次作答，找到需要再练的内容。')}
    <div class="deyan-track-cards">
      <article class="card deyan-track-card"><h2>课程错题</h2><p>查看初中和高中已发布课程里答错的题，对照自己的选项与解析。</p><a class="btn primary tiny" href="/learn/records?review=1">查看需订正的作答</a></article>
      <article class="card deyan-track-card"><h2>高考专项</h2><p>最近一次阅读核对有 ${wrong} 道错题。</p>${goLink(wrong?'重做阅读错题':'进入阅读练习',wrong?'gaokao/review':'gaokao/reading','btn tiny')} ${goLink('专项作答记录','gaokao/special-history','btn tiny')}</article>
    </div></section>`;
};
todayPage = function() {
  ensureV3State();
  const resumes = [];
  const run = wlState().run;
  if (run && run.index < run.tasks.length) resumes.push([run.name, 'word-lab/practice']);
  if (unfinishedExpressionRun()) resumes.push(['表达回忆', 'expressions/practice']);
  const gaokao = gkState();
  for (const [kind, label] of [['writing', '高考应用文'], ['continuation', '高考读后续写']]) {
    const doc = gaokao.docs[kind];
    if (doc.draft || doc.paragraphs.some(Boolean) || doc.outline.some(Boolean)) resumes.push([label, 'gaokao/' + kind]);
  }
  for (const doc of Object.values(S.revisions).filter(schoolRevision).sort((a,b) => new Date(b.updated) - new Date(a.updated))) {
    if (doc.firstEdit || doc.second) resumes.push([examName(doc.exam) + (doc.kind === 'writing' ? ' · 写作修改' : ' · 翻译修改'), 'workshop/' + doc.id]);
  }
  const resumeLinks = items => items.map(([label,path]) =>
    goLink(esc(label) + ' ' + icon('arrow'), esc(path), 'deyan-task-link')).join('');
  const audience = window.DEYAN_BOOTSTRAP.user?.audience;
  const courseLink = audience==='teacher'?'选择课程备课':audience==='parent'?'选择课程陪练':'查看我的课程记录';
  const courseUrl = audience==='student'?'/learn/records':'/learn/courses';
  const today = learningDay(Date.now());
  const countToday = entries => entries.filter(entry=>learningDay(entry.at)===today).length;
  const wordRounds = wlState().history.filter(item=>item.bank==='mine'||Object.hasOwn(WL_BANKS,item.bank));
  const checks = [...gaokao.reading.attempts, ...Object.values(gaokao.specialties||{}).flatMap(run=>run.attempts||[])];
  const versions = [...Object.values(S.revisions).filter(schoolRevision), ...Object.values(gaokao.docs)].flatMap(doc=>doc.versions||[]);
  return `<section class="page compact"><div class="editorial-page-head"><span class="editorial-kicker">YOUR STUDY DESK</span><h1>今日学习</h1><p>从未完成的练习、到期复习或新任务开始。</p></div>
    <div class="deyan-tasks">
      <section class="card deyan-task"><span class="editorial-kicker">01</span><h2>继续上次</h2>
        ${resumes.length ? resumeLinks(resumes.slice(0,1)) : '<p>有练习草稿或未完成的复习时，会在这里显示。</p>'}
        ${resumes.length > 1 ? `<details><summary>更多进度（${resumes.length-1}）</summary>${resumeLinks(resumes.slice(1))}</details>` : ''}
      </section>
      <section class="card deyan-task"><span class="editorial-kicker">02</span><h2>复习与订正</h2>
        ${resumeLinks([['查看错题','review'],['生词回练（'+wlMine().filter(wlDue).length+' 条到期）','word-lab/mine'],['表达回忆（'+S.expressions.filter(dueExpression).length+' 条到期）','expressions']])}
      </section>
      <section class="card deyan-task"><span class="editorial-kicker">03</span><h2>开始新练习</h2>
        ${resumeLinks([['初中英语 · 按年级练习','subjects/junior'],['高中英语 · 真题与专项','subjects/gaokao'],['词汇训练','word-lab'],['写译修改工作台','workshop']])}
      </section>
    </div>
    <div class="card deyan-today-record"><a class="deyan-task-link" href="${courseUrl}">${courseLink} ${icon('arrow')}</a></div>
    <details class="card deyan-today-record"><summary>今日记录与学习数据</summary>
      <p>词汇训练 ${countToday(wordRounds)} 轮 · 高考专项核对 ${countToday(checks)} 次 · 写译保存 ${countToday(versions)} 个版本</p>
      ${btn('备份学习数据','export-all','','tiny')}
    </details>
  </section>`;
};
home = todayPage;

// Keep historic paper keys and drafts intact. New starts use a single canonical sample.
papers = function() {
  const sample = currentSamplePaper(ui.exam);
  const drafts = editorialDrafts().filter(d=>d.paper.exam===sample.exam);
  const hasDraft = drafts.some(d=>paperKey(d.paper)===paperKey(sample));
  const previous = drafts.filter(d=>paperKey(d.paper)!==paperKey(sample));
  return `<section class="page editorial-papers">
    ${pageTop(examName(ui.exam)+'练习','当前可用的内容按来源标识。',goLink('我的练习记录','history/'+ui.exam,'btn tiny'))}
    <article class="editorial-paper-row"><div class="editorial-paper-number">01</div>
      <div class="editorial-paper-main"><span class="badge">示例卷</span><h2>${paperTitle(sample)}</h2>
      <p>${isNewCet6(sample)?'原创六级材料 · 25 道听力、30 道阅读与写译':'录屏材料节选与原创补充 · 听力、阅读、写作与翻译'}</p></div>
      <div class="editorial-paper-actions">${btn(hasDraft?'继续 / 选择模式':'选择练习方式','start-exam','','primary')}${btn('查看示例解析','open-sample-analysis','','tiny')}</div>
    </article>
    ${previous.length?`<section class="bank-old-drafts"><h2>以前的未交草稿</h2>${previous.map(d=>goLink(paperTitle(d.paper)+' · '+(d.mode==='mock'?'限时模考':'自由训练'),draftPath(d),'btn tiny')).join(' ')}</section>`:''}
    <div class="row wrap">${goLink('专项练习','training/'+ui.exam,'btn')}${goLink('返回大学四六级','subjects/cet','btn')}</div>
  </section>`;
};

function deyanVocabularyTabs(active) {
  const links = [['word-lab','词语练场'],['word-lab/mine','生词回练'],['expressions','词汇与表达'],['vocabulary','管理词本']];
  return `<nav class="deyan-vocab-tabs" aria-label="词汇学习">${links.map(([path,label]) =>
    `<a href="#/${path}" ${active===path?'aria-current="page"':''}>${label}</a>`).join('')}</nav>`;
}

function deyanSentenceWorkspace() {
  const [section,id] = route.split('/');
  if (section === 'workshop' && id) {
    const doc = revisionById(id);
    if (doc) return {key:route, text:doc.tab==='first'?doc.firstEdit:doc.second, kind:doc.kind==='translation'?'translation':'writing'};
  }
  if (section === 'gaokao' && ['writing','continuation'].includes(id)) {
    const doc = gkState().docs[id];
    return {key:route,text:id==='continuation'?doc.paragraphs.join('\n'):doc.draft,kind:id};
  }
  return null;
}

const deyanRevisionChecks = {
  writing:['是否完成题目要求的交际任务？','读者能否看出写信目的或本段的主要观点？','是否可以用一个具体细节把意思说清？'],
  continuation:['这句话是否承接原文线索或上一句的动作？','它是否为本段的推进或两段衔接服务？','人物的行为、反应和说话口吻是否符合原文？'],
  translation:['原意和关键信息是否完整？','主干是否清楚，修饰关系是否准确？','可以用什么表达把句子写得更自然？']
};

function deyanSentencePanel(workspace) {
  const records = S.sentenceRewrites?.[workspace.key] || [];
  return `<section class="card deyan-sentence-panel"><h2>逐句重写</h2><p>从当前稿件选一句，写下要解决的问题，再保存前后对照。</p>
    ${btn('选一句重写','deyan-sentence-open','','primary tiny')}
    ${records.length ? `<details><summary>重写记录（${records.length}）</summary>
      ${records.map(record => `<article><p><strong>${esc(record.check)}</strong></p><p>${esc(record.feedback)}</p>
        <div class="deyan-sentence-compare"><div><b>修改前</b><p>${esc(record.before)}</p></div><div><b>修改后</b><p>${esc(record.after)}</p></div></div></article>`).join('')}
    </details>` : ''}
  </section>`;
}

function deyanOpenSentence() {
  const workspace = deyanSentenceWorkspace();
  const sentences = (workspace?.text || '').match(/[^.!?。！？\n]+(?:[.!?。！？]+|$|(?=\n))/g)?.map(s=>s.trim()).filter(Boolean) || [];
  if (!sentences.length) return toast('先在当前稿件输入一句话');
  const checks = deyanRevisionChecks[workspace.kind];
  modal('选一句重写', `<form data-form="deyan-sentence">
    <label class="form-field"><span>原句</span><select name="sentence">${sentences.map((s,i)=>`<option value="${i}">${esc(s)}</option>`).join('')}</select></label>
    <label class="form-field"><span>本轮检查重点</span><select name="check">${checks.map((s,i)=>`<option value="${i}">${esc(s)}</option>`).join('')}</select></label>
    <label class="form-field"><span>具体问题或反馈</span><textarea name="feedback" required maxlength="1000" placeholder="写出这一句需要改什么，也可粘贴老师给的反馈。"></textarea></label>
    <label class="form-field"><span>重写后的句子</span><textarea name="after" required maxlength="2500"></textarea></label>
    <div class="dialog-actions"><button type="submit" class="btn primary">保存前后对照</button></div>
  </form>`);
  const form = $('#dialog [data-form="deyan-sentence"]');
  form.addEventListener('submit', event => {
    event.preventDefault();
    event.stopPropagation();
    const values = new FormData(form);
    const before = sentences[Number(values.get('sentence'))];
    const after = String(values.get('after')).trim();
    const feedback = String(values.get('feedback')).trim();
    const check = checks[Number(values.get('check'))];
    if (!after || !feedback) return toast('请填写具体反馈和重写后的句子');
    if (before === after) return toast('请先写出有变化的句子');
    S.sentenceRewrites ||= {};
    const records = S.sentenceRewrites[workspace.key] ||= [];
    records.unshift({before,after,feedback,check,at:now()});
    persist();
    $('#dialog').close();
    render(true);
    $('#main .deyan-sentence-panel details').open = true;
    toast('已保存这次重写的前后对照');
  });
}

const deyanLearningRender = render;
render = function(preserve = false) {
  deyanLearningRender(preserve);
  const vocabPage = ['word-lab','word-lab/banks','word-lab/mine','vocabulary','expressions'].includes(route);
  if (vocabPage) {
    const active = route==='word-lab/banks'?'word-lab':route;
    const page = $('#main > section');
    const heading = page?.querySelector(':scope > :is(.section-top,.wl-heading)');
    if (heading) {
      heading.insertAdjacentHTML('afterend',deyanVocabularyTabs(active));
      const exerciseLink = page.querySelector(':scope > .wl-expression-entry');
      if (exerciseLink) heading.nextElementSibling.after(exerciseLink);
    } else {
      page?.insertAdjacentHTML('afterbegin',deyanVocabularyTabs(active));
    }
  }
  const workspace = deyanSentenceWorkspace();
  if (workspace) {
    const target = $('.workshop-main') || $('.gp-workbench .bank-answer-panel') || $('#main > section');
    target?.insertAdjacentHTML('beforeend',deyanSentencePanel(workspace));
  }
};

document.addEventListener('click', event => {
  if (!event.target.closest('[data-action="deyan-sentence-open"]')) return;
  event.preventDefault();
  event.stopImmediatePropagation();
  deyanOpenSentence();
},true);

function deyanReviewEvidence(unit) {
  const record = S.history.find(item => item.id === unit.item.recordId);
  const evidence = record?.evidence?.[unit.item.qid] || [];
  if (!evidence.length) return '';
  return `<details class="deyan-review-evidence"><summary>查看上次标注的原文依据（${evidence.length}）</summary>
    ${evidence.map(item => `<blockquote>${esc(item.quote)}</blockquote>`).join('')}
  </details>`;
}
document.addEventListener('click',async e=>{const el=e.target.closest('[data-action]');if(!el)return;const a=el.dataset.action,d=el.dataset;let changed=false;
switch(a){case'noop':return;case'close-dialog':$('#dialog').close();break;case'confirm-dialog':{const fn=ui.confirm;ui.confirm=null;$('#dialog').close();fn?.();break;}case'back':if($('#dialog').open)$('#dialog').close();else if(history.length>1)history.back();else navigate('home');break;case'about':about();break;case'profile':profile();break;case'theme':S.theme=S.theme==='dark'?'light':'dark';persist();document.body.classList.toggle('dark',S.theme==='dark');header();$('#navigation [data-action="theme"]')?.focus({preventScroll:true});break;case'fullscreen':try{if(document.fullscreenElement)await document.exitFullscreen();else await document.documentElement.requestFullscreen();}catch(err){toast('当前预览环境不支持全屏，下载后在浏览器打开可使用');}break;
case'support':modal('⚡ 给学习充个电',`<p>保持好奇，认真完成今天的一次练习。</p><p class="muted">这是本地复刻版本，没有接入原网站捐赠或支付功能。</p><div class="dialog-actions">${btn('开始学习','close-to-subjects','','primary')}</div>`);break;case'close-to-subjects':$('#dialog').close();navigate('subjects');break;
case'feature':if(d.feature==='mistakes')navigate('mistakes');else if(d.feature==='knowledge-intro')modal('知识图谱',`<p>录屏首页展示了这一功能名称，但没有展示知识图谱的内部操作。本复刻保留入口说明。</p>${goLink('探索知识沙盒','sandbox')}`);else if(d.feature==='ai-intro')modal('AI 批改',`<p>写作和翻译页面支持输入、图片草稿、提交与反馈流程。此文件采用本地规则演示反馈，未连接真实 AI 模型。</p>${btn('体验写译练习','feature-practice','','primary')}`);else if(d.feature==='dictionary-intro')modal('划词翻译',`<p>在试卷的英文原文中，用鼠标选中一个单词，可查看本地词库释义并加入个人生词本。未收录的词可手动填写释义。</p>${btn('打开示例试卷','feature-practice','','primary')}`);else if(d.feature==='ink-intro')modal('手写标注',`<p>进入试卷后，点击右下角画笔可在页面上标注，再点击画笔回到正常操作。支持撤销与保存。</p>${btn('打开示例试卷','feature-practice','','primary')}`);else modal('听力与字幕',`<p>示例听力使用内置英文音频，可播放、暂停、调速和逐句朗读。点击“显示原文”查看文字；非官方真题录音。</p>${btn('打开示例试卷','feature-practice','','primary')}`);break;
case'feature-practice':$('#dialog').close();ui.exam='cet4';navigate('papers/cet4');break;case'subject-tab':ui.tab=d.tab;render();break;case'suggest':modal('提出你的建议',`<form data-form="suggest"><label class="form-field"><span>希望增加什么内容？</span><textarea name="text" required placeholder="写下你需要的学科或功能…"></textarea></label><p class="small muted">建议保存在本地笔记，不会发送给原网站。</p><div class="dialog-actions"><button type="submit" class="btn primary">保存建议</button></div></form>`);break;
case'subject-enter':if(d.exam==='cet4'||d.exam==='cet6'){ui.special=null;navigate('papers/'+d.exam);}else if(d.exam==='training'){ui.special=null;navigate('training/cet4');}else if(d.exam==='english1'||d.exam==='english2'){navigate('training/'+d.exam);}else modal('录屏未展示的页面',`<p>录屏中可以看到此入口，但没有展示${d.exam==='tem-training'?'专四专八专题':'专四专八'}内部流程。这里保留入口，不编造原网站的题库。</p>${goLink('体验四六级专题','training/cet4')}`);break;
case'subject-history':if(['cet4','cet6'].includes(d.exam))navigate('history/'+d.exam);else modal('暂无历史记录','<p>此方向尚未创建本地练习记录。</p>');break;case'paper-filter':ui[d.prop]=Number(d.value);render(true);break;
case'start-exam':currentPaper={exam:ui.exam,year:ui.year,month:ui.month,set:ui.set};ui.special=null;ui.passage=0;ensureDraft(currentPaper);persist();navigate(`exam/${ui.exam}/${ui.year}/${ui.month}/${ui.set}`);break;
case'open-sample-analysis':
  currentPaper=currentSamplePaper(ui.exam);
  ui.passage=0;
  navigate('analysis/sample-'+paperKey(currentPaper));
  break;
case'start-special':if(ui.exam.startsWith('english'))navigate(`pg/${ui.exam}/${d.part}`);else{ui.special=d.part;ui.passage=0;currentPaper={exam:ui.exam==='cet6'?'cet6':'cet4',year:2025,month:6,set:1};ensureDraft(currentPaper);navigate(`exam/${currentPaper.exam}/2025/6/1`);}break;
case'fill-slot':ui.fillActive=Number(d.qid);$$('.fill-slot').forEach(n=>n.classList.toggle('active',n.dataset.qid===d.qid));break;
case'fill-word':{const draft=getDraft();if(!draft||route.startsWith('analysis/'))break;for(const[id,w]of Object.entries(draft.answers))if(Number(id)>=26&&Number(id)<=35&&w===d.word)delete draft.answers[id];draft.answers[ui.fillActive]=d.word;ui.fillActive=Math.min(35,ui.fillActive+1);persist();render(true);break;}
case'match-select':ui.matchActive=Number(d.qid);$$('.match-choice').forEach(n=>n.classList.toggle('active',n.dataset.qid===d.qid));break;case'match-assign':{const draft=getDraft();if(!draft)break;draft.answers[ui.matchActive]=d.letter;ui.matchActive=Math.min(ui.matchActive+1,45);persist();render(true);break;}case'match-remove':e.stopPropagation();if(getDraft())delete getDraft().answers[d.qid];persist();render(true);break;
case'passage':ui.passage=Number(d.passage);render(true);$('#careful-section')?.scrollIntoView({block:'start'});break;case'toggle-reading-translation':{const block=$('.reading-translation');block.hidden=!block.hidden;el.innerHTML=icon('translate')+(block.hidden?' 显示中文翻译':' 隐藏中文翻译');break;}case'toggle-transcript':{const block=$('#transcript-'+d.group);block.hidden=!block.hidden;el.innerHTML=icon('file')+(block.hidden?' 显示原文':' 隐藏原文');break;}case'play-audio':playAudio(Number(d.group));break;
case'audio-volume':ui.muted=!ui.muted;if(practiceAudio)practiceAudio.muted=ui.muted;$$('[data-action="audio-volume"]').forEach(b=>b.setAttribute('aria-pressed',String(ui.muted)));toast(ui.muted?'听力已静音':'听力已恢复声音');break;
case'read-sentence':playListeningLine(Number(d.idx));break;
case'input-mode':getDraft().modes[d.kind]=d.mode;persist();render(true);break;case'upload-image':{const input=$(`[data-image-input="${d.kind}"]`);if(d.camera)input.setAttribute('capture','environment');else input.removeAttribute('capture');input.click();break;}case'remove-image':delete getDraft().images[d.kind];persist();render(true);break;
case'jump-question':jumpQuestion(d.qid);break;case'jump-section':$('#'+d.section)?.scrollIntoView({behavior:'smooth',block:'start'});break;case'save-draft':if(persist())toast('草稿已保存，下次可继续作答');break;
case'submit-exam':{const draft=getDraft(),count=Object.keys(draft.answers).length;modal('提交答卷',`<p>客观题已作答 <b>${count} / 55</b>。作文 ${wordCount(draft.writing)} 词，翻译 ${wordCount(draft.translation)} 词。</p>${count<55?'<p class="muted">仍有未作答题目，提交后将按当前内容生成练习记录。</p>':''}<p class="small muted">图片可保留但尚不识别；文字主观题使用本地演示反馈。</p><div class="dialog-actions">${btn('继续作答','close-dialog','','soft')}${btn('确认提交','confirm-submit','','primary')}</div>`);break;}
case'confirm-submit':{const draft=getDraft();if(!draft)break;$('#dialog').close();if(inkPaths.length)draft.ink=inkPaths;const record=createRecord(currentPaper,draft);S.history.unshift(record);delete S.drafts[paperKey(currentPaper)];persist();ui.special=null;stopAudio();navigate('result/'+record.id);toast('答卷已提交，已生成本地练习记录');break;}
case'chart-mode':ui.chart=d.mode;render(true);break;case'delete-record':confirmBox('删除练习记录','删除后，该次成绩不会再出现在历史趋势中。',()=>{S.history=S.history.filter(h=>h.id!==d.id);persist();render(true);},'删除');break;
case'new-collection':collectionForm();break;case'collection-filter':ui.resourceFilter=d.filter;render(true);break;case'open-collection':navigate('mistakes/'+d.id);break;case'collection-menu':{e.stopPropagation();const c=S.collections.find(c=>c.id===d.id);modal('管理集合',`<p>${esc(c.name)} · ${c.items.length} 道题</p><div class="dialog-actions">${btn('重命名','rename-collection',`data-id="${c.id}"`)}${btn('删除集合','delete-collection',`data-id="${c.id}"`,'danger')}</div>`);break;}case'rename-collection':{const c=S.collections.find(c=>c.id===d.id);modal('重命名集合',`<form data-form="rename-collection"><input hidden name="id" value="${c.id}"><label class="form-field"><span>集合名称</span><input name="name" value="${esc(c.name)}" required maxlength="40"></label><button class="btn primary" type="submit">保存</button></form>`);break;}case'delete-collection':confirmBox('删除集合','集合内的收藏题目也会移除，原答卷保留。',()=>{S.collections=S.collections.filter(c=>c.id!==d.id);persist();navigate('mistakes');render();},'删除');break;
case'add-mistake':addMistake(d.qid,d.record);break;case'master-mistake':{const item=S.collections.find(c=>c.id===d.collection)?.items.find(i=>i.id===d.item);if(item)item.mastered=!item.mastered;persist();render(true);break;}case'remove-mistake':confirmBox('移除题目','仅从当前集合移除这道题，原答卷保留。',()=>{const c=S.collections.find(c=>c.id===d.collection);c.items=c.items.filter(i=>i.id!==d.item);persist();render(true);},'移除');break;case'retry-mistake':retryMistake(d.collection,d.item);break;case'small-paper':smallPaper(d.qid,d.record);break;case'note-from-question':{const r=getRecord(d.record);noteForm(r?paperTitle(r.paper)+' · '+d.qid:'');break;}
case'book-filter':ui.bookFilter=d.filter;render(true);break;case'new-book':bookForm();break;case'open-book':ui.wordSearch='';navigate('vocabulary/book/'+d.id);break;case'open-articles':navigate('vocabulary/articles');break;case'open-article':navigate('vocabulary/articles/'+d.id);break;case'book-menu':{e.stopPropagation();const b=getBook(d.id);modal('管理生词本',`<p>${esc(b.name)}</p><div class="dialog-actions">${btn('导出词汇','export-book',`data-id="${d.id}"`)}${d.id==='my'?'':btn('删除词本','delete-book',`data-id="${d.id}"`,'danger')}</div>`);break;}case'delete-book':confirmBox('删除生词本','将移除此生词本及其中保存的单词。',()=>{S.books=S.books.filter(b=>b.id!==d.id);persist();navigate('vocabulary');render();},'删除');break;
case'new-word':newWordForm(d.book||'my');break;case'word-known':S.wordStatus[d.word]={...(S.wordStatus[d.word]||{}),known:!S.wordStatus[d.word]?.known,reviewed:now()};persist();render(true);break;case'delete-word':{const b=getBook(d.book);b.words=b.words.filter(w=>w.id!==d.id);persist();render(true);break;}case'speak-word':playSpeech(d.word,.85);break;case'save-system-word':saveWord(d.word);break;case'popup-save-word':if(ui.selectedWord){saveWord(ui.selectedWord,ui.wordContext||'',ui.wordSource||'阅读收藏');$('#word-popup').hidden=true;}break;case'popup-new-word':{const word=ui.selectedWord;$('#word-popup').hidden=true;newWordForm('my',word);break;}
case'export-book':{const b=getBook(d.id);download(b.name+'.csv','\uFEFF单词,释义,例句\n'+b.words.map(w=>[w.term,w.meaning,w.example||''].map(x=>'"'+String(x).replace(/"/g,'""')+'"').join(',')).join('\n'),'text/csv;charset=utf-8');break;}
case'study-book':$('#dialog').open&&$('#dialog').close();ui.studyIndex=0;ui.studyReveal=false;ui.studyQueue=[...getBook(d.id).words].sort((a,b)=>Number(!!S.wordStatus[a.term]?.known)-Number(!!S.wordStatus[b.term]?.known));navigate('vocabulary/study/'+d.id);render();break;case'reveal-word':ui.studyReveal=true;render(true);break;case'study-next':{const w=ui.studyQueue?.[ui.studyIndex];if(!w)break;S.wordStatus[w.term]={known:d.known==='true',reviewed:now()};persist();ui.studyIndex++;ui.studyReveal=false;render(true);break;}
case'context-article':{const b=getBook(d.book);if(!b?.words.length)return toast('先添加一些单词，再使用语境巩固');const words=b.words.slice(0,5),terms=words.map(w=>w.term),sentences=words.map(w=>w.example||`I want to understand the word “${w.term}” in a useful context.`);const article={id:uid(),title:'我的语境巩固 · '+(S.articles.length+1),text:sentences.join(' '),translation:words.map(w=>w.term+'：'+w.meaning).join('；'),words:terms,at:now()};S.articles.unshift(article);persist();navigate('vocabulary/articles/'+article.id);break;}case'article-note':{const art=S.articles.find(a=>a.id===d.id);noteForm('语境短文 · '+art.title);break;}
case'new-note':noteForm();break;case'new-folder':modal('新建文件夹',`<form data-form="folder"><label class="form-field"><span>文件夹名称</span><input name="name" required maxlength="35"></label><button class="btn primary" type="submit">创建文件夹</button></form>`);break;case'note-folder':ui.folder=d.id;render(true);break;case'open-note':navigate('notes/'+d.id);break;case'note-menu':{e.stopPropagation();modal('管理笔记',`<div class="profile-links">${goLink('编辑笔记','notes/'+d.id)}${btn('导出笔记','export-note',`data-id="${d.id}"`)}${btn('删除笔记','delete-note',`data-id="${d.id}"`,'danger')}</div>`);break;}case'delete-note':confirmBox('删除笔记','这条本地笔记将被移除。',()=>{S.notes=S.notes.filter(n=>n.id!==d.id);persist();navigate('notes');render();},'删除');break;case'save-note':saveNote();toast('笔记已保存');break;case'export-note':{const n=S.notes.find(n=>n.id===d.id);download(n.title+'.md','# '+n.title+'\n\n'+(n.source?'来源：'+n.source+'\n\n':'')+n.content,'text/markdown;charset=utf-8');break;}
case'note-format':{const ta=$('#note-content');if(!ta)break;const start=ta.selectionStart,end=ta.selectionEnd,value=ta.value,mark={bold:['**','**'],italic:['*','*'],heading:['## ',''],quote:['> ','']}[d.format];ta.setRangeText(mark[0]+value.slice(start,end)+mark[1],start,end,'select');ta.focus();saveNote();break;}
case'new-message':modal('写一张便签',`<form data-form="message"><label class="form-field"><span>署名</span><input name="name" value="${esc(S.profile.name)}" required maxlength="30"></label><label class="form-field"><span>想说的话</span><textarea name="text" required maxlength="900" placeholder="留下一句鼓励，或分享一个发现…"></textarea></label><label class="form-field"><span>便签颜色</span><select name="color"><option value="#fff391">暖黄色</option><option value="#baf5c7">薄荷绿</option><option value="#e5c4fb">淡紫色</option><option value="#bfddfd">天空蓝</option><option value="#f4bada">樱花粉</option></select></label><p class="small muted">便签仅保存在本地，不会发布到原网站。</p><button class="btn primary" type="submit">贴上便签</button></form>`);break;case'like-message':S.likes[d.id]=!S.likes[d.id];persist();render(true);break;case'comment-message':{const m=allMessages().find(m=>m.id===d.id);modal('便签评论',`<p>${esc(m.text.slice(0,100))}</p>${(S.comments[d.id]||[]).map(c=>`<div class="comment"><strong>${esc(c.name)} · ${date(c.at)}</strong><div>${esc(c.text)}</div></div>`).join('')}<form data-form="comment"><input hidden name="message" value="${d.id}"><label class="form-field"><span>写下回应</span><textarea name="text" required maxlength="500"></textarea></label><button class="btn primary" type="submit">保存本地评论</button></form>`);break;}case'delete-message':confirmBox('移除便签','将移除你在本地创建的这张便签。',()=>{S.messages=S.messages.filter(m=>m.id!==d.id);persist();render(true);},'移除');break;
case'edit-profile':modal('修改昵称',`<form data-form="profile"><label class="form-field"><span>昵称</span><input name="name" required maxlength="30" value="${esc(S.profile.name)}"></label><label class="form-field"><span>头像</span><select name="emoji">${['🤠','🐱','🦊','🐼','🦉','🐧'].map(x=>`<option ${x===S.profile.emoji?'selected':''}>${x}</option>`).join('')}</select></label><button type="submit" class="btn primary">保存</button></form>`);break;case'export-all':download('得言-Learning-Backup.json',JSON.stringify({app:'得言-Replica',version:1,exported:now(),data:S},null,2));break;case'import-all':$('#backup-input').click();break;
case'reset-math':ui.a=1;ui.b=ui.mathType==='sine'?1:0;ui.c=0;render(true);break;case'pg-reference':{const text=$('#pg-answer')?.value.trim()||'';modal('参考与检查要点',d.kind==='translation'?`<p>参考：技术可以支持这一过程，但它是否有用取决于使用方式。</p><p>检查：but 的转折是否体现？how it is used 是否表达为“使用方式”？</p><p class="small muted">你的作答：${esc(text)||'尚未作答'}</p>`:d.kind==='writing'?`<p>检查是否包含：邀请目的、活动时间与安排、对对方参与的期待。</p><p>当前英文词数：${wordCount(text)}。本页面未进行 AI 批改。</p>`:`<p>依据：its usefulness depends on how it is used。作者主张工具提供恰当提示，帮助学习者继续独立思考。</p><p class="small muted">你的作答：${esc(text)||'尚未作答'}</p>`);break;}
case'toggle-ink':ui.ink=!ui.ink;inkCanvas?.classList.toggle('enabled',ui.ink);el.classList.toggle('active',ui.ink);toast(ui.ink?'标注已开启，再点画笔可恢复页面操作':'已恢复页面操作');break;case'undo-ink':inkPaths.pop();drawInk();break;case'save-ink':saveInk();break;
default:break;}
});
function saveWord(term,example='',source='') {
  const known=D.vocab.find(w=>w[0].toLowerCase()===term.toLowerCase()||w[0].toLowerCase()===term.toLowerCase().replace(/s$/,''));
  if(!known){newWordForm('my',term);return;}
  const book=getBook('my');
  const item={id:uid(),term:known[0],meaning:known[1],example:example||known[2],source:source||book.name,at:now()};
  if(book.words.some(word=>wlContextKey({...word,source:word.source||book.name})===wlContextKey(item)))return toast('这条词义与语境已收藏');
  book.words.push(item);
  persist();
  toast('已加入“我的生词本”');
}
document.addEventListener('submit',e=>{const form=e.target;if(!form.dataset.form)return;e.preventDefault();const f=Object.fromEntries(new FormData(form));switch(form.dataset.form){case'collection':{const c={id:uid(),name:f.name.trim(),description:f.description.trim(),type:f.type,items:[],updated:now()};S.collections.unshift(c);persist();$('#dialog').close();ui.resourceFilter='全部类型';navigate('mistakes');render();toast('错题集合已创建');break;}case'rename-collection':{const c=S.collections.find(c=>c.id===f.id);if(c)c.name=f.name.trim();persist();$('#dialog').close();render(true);break;}
case'mistake':{const c=S.collections.find(c=>c.id===f.collection),r=getRecord(f.recordId),qid=Number(f.qid);if(!c||!r)return;if(c.items.some(i=>i.qid===qid&&paperKey(i.paper)===r.paperKey)){toast('该题已在此集合中');$('#dialog').close();return;}c.items.push({id:uid(),qid,recordId:r.id,paper:r.paper,answer:r.answers[qid],mastered:false,at:now()});c.updated=now();persist();$('#dialog').close();toast('已加入“'+c.name+'”');break;}
case'retry':{const c=S.collections.find(c=>c.id===f.collection),item=c?.items.find(i=>i.id===f.itemId);if(!item)return;const q=qInfo(item.qid,item.paper),correct=String(f.answer).trim().toLowerCase()===String(q.answer).toLowerCase();item.lastRetest={correct,at:now()};if(correct)item.mastered=true;persist();$('#retry-feedback').innerHTML=`<div class="feedback" style="margin-top:15px;color:${correct?'#13865f':'#c43169'}">${correct?'✓ 回答正确，已标记为掌握。':'还需要再看一遍依据。正确答案：'+esc(typeof q.answer==='number'?'ABCD'[q.answer]:q.answer)}<p>${esc(q.explanation||'对照原文，确认题目信息与对应段落的关系。')}</p></div>`;const submit=$('button[type=submit]',form);submit.disabled=true;break;}
case'book':{const b={id:uid(),name:f.name.trim(),description:f.description.trim(),words:[]};S.books.push(b);persist();$('#dialog').close();navigate('vocabulary');render();toast('生词本已创建');break;}case'word':{const b=getBook(f.book);if(!b)return;const item={id:uid(),term:f.term.trim(),meaning:f.meaning.trim(),example:f.example.trim(),source:ui.wordSource||b.name,at:now()};
if(!item.term||!item.meaning)return toast('请填写单词和释义');
if(b.words.some(word=>wlContextKey({...word,source:word.source||b.name})===wlContextKey(item)))return toast('这条词义与语境已收藏');
b.words.push(item);persist();$('#dialog').close();if(route.startsWith('vocabulary/book/'))render(true);toast('单词已保存');break;}
case'folder':S.folders.push({id:uid(),name:f.name.trim()});persist();$('#dialog').close();render(true);toast('文件夹已创建');break;case'note':{const n={id:uid(),...f,title:f.title.trim(),content:'',updated:now(),created:now()};S.notes.unshift(n);persist();$('#dialog').close();navigate('notes/'+n.id);break;}case'paper':{const n={id:uid(),title:'小纸条 · '+(f.source||'我的思考'),description:f.content.slice(0,90),content:f.content,source:f.source,exam:examName(currentPaper?.exam||'cet4'),subject:'英语',type:'综合笔记',emoji:'✍️',updated:now(),created:now()};S.notes.unshift(n);persist();$('#dialog').close();toast('小纸条已保存到笔记本');break;}
case'message':S.messages.unshift({id:uid(),name:f.name.trim(),text:f.text.trim(),color:f.color,likes:0,at:now()});persist();$('#dialog').close();render();toast('便签已保存在本地');break;case'comment':(S.comments[f.message]||(S.comments[f.message]=[])).push({id:uid(),name:S.profile.name,text:f.text.trim(),at:now()});persist();$('#dialog').close();render(true);toast('回应已保存在本地');break;case'profile':S.profile={name:f.name.trim(),emoji:f.emoji};persist();$('#dialog').close();header();toast('个人资料已更新');break;case'suggest':S.notes.unshift({id:uid(),title:'功能建议',content:f.text,description:f.text.slice(0,90),emoji:'💡',type:'综合笔记',updated:now(),created:now()});persist();$('#dialog').close();toast('建议已保存到本地笔记');break;}});
document.addEventListener('input',e=>{const t=e.target;if(t.dataset.writing){const d=getDraft();if(!d)return;d[t.dataset.writing]=t.value;const count=$(`[data-count="${t.dataset.writing}"]`);if(count)count.textContent='当前字数：'+wordCount(t.value)+' words';scheduleSave();}else if(t.id==='note-content'||t.id==='note-title'){const n=S.notes.find(n=>n.id===$('#note-content')?.dataset.id);if(n){n.title=$('#note-title').value.trim()||'未命名笔记';n.content=$('#note-content').value;n.updated=now();}clearTimeout(saveTimer);saveTimer=setTimeout(()=>{persist();const status=$('#note-save-status');if(status)status.textContent='已保存';},300);const status=$('#note-save-status');if(status)status.textContent='保存中…';}else if(t.id==='word-search'){ui.wordSearch=t.value;const caret=t.selectionStart;render(true);const input=$('#word-search');input.focus();try{input.setSelectionRange(caret,caret);}catch(_){}}else if(t.dataset.math){ui[t.dataset.math]=Number(t.value);$(`[data-math-value="${t.dataset.math}"]`).textContent=t.value;$('#math-plot').innerHTML=mathPlot();}});
document.addEventListener('change',async e=>{const t=e.target;if(t.dataset.question){const d=getDraft();if(d){d.answers[t.dataset.question]=Number(t.value);scheduleSave();updateProgress();}}else if(t.dataset.imageInput){await handleImage(t.files[0],t.dataset.imageInput);}else if(t.id==='math-type'){ui.mathType=t.value;if(ui.mathType==='sine'&&ui.b===0)ui.b=1;render(true);}else if(t.id==='backup-input'){const file=t.files[0];if(!file)return;try{if(file.size>20*1024*1024)throw new Error('too large');const backup=JSON.parse(await file.text());if(backup.app!=='得言-Replica'||!backup.data||!Array.isArray(backup.data.history)||!Array.isArray(backup.data.books)||!Array.isArray(backup.data.notes)||!Array.isArray(backup.data.collections))throw new Error('invalid');confirmBox('导入学习备份','将使用备份中的本地学习数据替换当前记录。',()=>{S={...defaults(),...backup.data};persist();render();toast('备份已导入');},'导入');}catch(err){toast('无法导入：请使用本页面导出的有效 JSON 备份');}}else if(t.classList.contains('audio-speed')){if(audioState?.group===Number(t.dataset.group)&&practiceAudio)practiceAudio.playbackRate=Number(t.value)||1;}else if(t.classList.contains('audio-progress')){const group=Number(t.dataset.group),[start,end]=listeningRanges()[group],length=end-start;stopAudio();playAudio(group,Math.min(length-1,Math.floor(Number(t.value)/100*length)));}});
document.addEventListener('dragstart',e=>{if(e.target.classList.contains('word-chip'))e.dataTransfer.setData('text/plain',e.target.dataset.word);});
document.addEventListener('dragover',e=>{const target=e.target.closest('.fill-slot,.upload-area');if(target){e.preventDefault();if(target.classList.contains('upload-area'))target.classList.add('dragging');}});
document.addEventListener('dragleave',e=>e.target.closest('.upload-area')?.classList.remove('dragging'));
document.addEventListener('drop',async e=>{const slot=e.target.closest('.fill-slot'),upload=e.target.closest('.upload-area');if(slot&&route.startsWith('exam/')){e.preventDefault();const word=e.dataTransfer.getData('text/plain');if(!paperBank().wordBank.includes(word))return;const draft=getDraft();for(const[id,w]of Object.entries(draft.answers))if(Number(id)>=26&&Number(id)<=35&&w===word)delete draft.answers[id];draft.answers[slot.dataset.qid]=word;persist();render(true);}else if(upload){e.preventDefault();upload.classList.remove('dragging');await handleImage(e.dataTransfer.files[0],upload.dataset.dropKind);}});
document.addEventListener('mouseup',e=>{if(e.target.closest('button,input,textarea,select,#word-popup,#dialog'))return;const sel=window.getSelection(),text=sel?.toString().trim();if(!text||!/^[A-Za-z][A-Za-z'-]{1,35}$/.test(text))return;if(!e.target.closest('.reading-passage,.fill-passage,.match-paragraph,.transcript,.article-content,.explanation'))return;const range=sel.getRangeAt(0),rect=range.getBoundingClientRect(),word=text.toLowerCase(),found=D.vocab.find(w=>w[0].toLowerCase()===word||w[0].toLowerCase()===word.replace(/s$/,''));ui.selectedWord=text;ui.wordContext=(e.target.closest('p,.match-paragraph,.transcript-line')||e.target.closest('.reading-passage,.fill-passage,.match-paragraph,.transcript,.article-content,.explanation')).textContent.trim().slice(0,700);ui.wordSource=document.title;const popup=$('#word-popup');popup.innerHTML=`<div class="row between"><h3>${esc(text)}</h3>${btn(icon('volume'),'speak-word',`data-word="${esc(text)}"`,'tiny')}</div><p>${found?esc(found[1]):'本地词库未收录此词。你可以手动填写语境义。'}</p>${btn(found?'＋ 加入生词本':'添加释义与例句',found?'popup-save-word':'popup-new-word','','primary tiny')}`;popup.style.left=Math.max(10,Math.min(rect.left+scrollX,innerWidth-300))+'px';popup.style.top=rect.bottom+scrollY+8+'px';popup.hidden=false;});
document.addEventListener('pointerdown',e=>{if(!e.target.closest('#word-popup')&&!window.getSelection()?.toString())$('#word-popup').hidden=true;});
document.addEventListener('keydown',e=>{if(e.key==='Enter'&&e.target.matches('[role=button][data-action]')){e.preventDefault();e.target.click();}if(e.key==='Escape'){ui.ink=false;inkCanvas?.classList.remove('enabled');$('#word-popup').hidden=true;}});
document.addEventListener('click',e=>{if(e.target.closest('#dialog a[href^="#/"]'))$('#dialog').close();});
$('#dialog').addEventListener('click',e=>{if(e.target===$('#dialog')){const r=e.target.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)e.target.close();}});
window.addEventListener('hashchange', () => {
  if (route === 'welcome' && !location.hash.startsWith('#/')) return;
  stopAudio();
  if ($('#dialog').open) $('#dialog').close();
  render();
  if (location.hash===editorFocusDestination) focusStudyHeading();
  editorFocusDestination = '';
});
window.addEventListener('beforeunload',()=>{if($('#note-content'))saveNote();clearTimeout(saveTimer);persist();});
/* Independent course banks and practice follow-up. */
const PG_PARTS = [
  ['cloze','完形填空','clipboard'],['reading','阅读 A','openbook'],['readingB','阅读 B','file'],
  ['translation','英译汉','translate'],['writing','应用文','pen'],['essay','大作文','notebook']
];
const PG_CHART = [
  ['柜台借阅',52,33],['自助借阅',31,42],['网上预约',17,25]
];

function bankNext(actions) {
  if (!actions.length) return '';
  return `<section class="bank-next" aria-label="练习下一步"><h2>下一步</h2>
    <div class="bank-next-grid">${actions.map(([title,note,action])=>`<article class="bank-next-item">
      <h3>${title}</h3><p>${note}</p>${action}
    </article>`).join('')}</div>
  </section>`;
}
const hasAnswer = value => value!=null && String(value).trim()!=='';
const answeredIds = (ids,answers) => ids.filter(id=>hasAnswer(answers[id]));

function pgBankPath(exam,part) {
  return 'pg/'+exam+'/'+part+'/'+PG_BANK_ID;
}
function pgBankState(exam,part) {
  const all = S.pgBankPractice ||= {};
  return all[exam+'/'+PG_BANK_ID+'/'+part] ||= {answers:{},checked:false,draft:'',redo:null,updated:''};
}
function pgBankCatalog(exam) {
  const tasks = courseBanks().pg[exam];
  const older = Object.entries(PG_TITLES).filter(([part])=>S.pgDrafts[exam+'-'+part]?.trim());
  return `<section class="page compact">
    ${pageTop(examName(exam)+' · 专项练习','六类独立原创练习 · 作答与反馈保存在当前浏览器',
      goLink(icon('back')+' 返回分学段练习','subjects/postgrad','btn tiny'))}
    <div class="training-grid bank-pg-grid">${PG_PARTS.map(([part,label,glyph])=>{
      const task = tasks[part];
      return `<article class="card training-card">
        ${icon(glyph,'large')}<h2>${esc(label)}</h2><p><strong>${esc(task.title.split(' · ').at(-1))}</strong></p>
        <p class="muted">${task.questions?task.questions.length+' 题 · 可核对与重做':esc(task.intro)}</p>
        ${goLink('进入'+label,pgBankPath(exam,part),'btn primary tiny')}
      </article>`;
    }).join('')}</div>
    ${older.length?`<section class="bank-old-drafts"><h2>以前的草稿</h2>${older.map(([part,label])=>goLink(label+' · 旧版','pg/'+exam+'/'+part,'btn tiny')).join(' ')}</section>`:''}
  </section>`;
}
function pgTaskVisual(task) {
  if (task.visual==='table') {
    return `<table class="bank-chart"><caption>图书馆借阅方式占比（模拟数据）</caption>
      <thead><tr><th scope="col">借阅方式</th><th scope="col">2023 年</th><th scope="col">2025 年</th></tr></thead>
      <tbody>${PG_CHART.map(([label,start,end])=>`<tr><th scope="row">${label}</th><td>${start}%</td><td>${end}%</td></tr>`).join('')}</tbody>
    </table>`;
  }
  if (task.visual==='cartoon') {
    return `<figure class="bank-cartoon"><svg viewBox="0 0 540 188" role="img" aria-label="一位学生不断把文章存到稍后阅读文件夹，另一位学生写下一个问题并与同学讨论">
      <rect x="2" y="2" width="258" height="184" rx="12"/><rect x="280" y="2" width="258" height="184" rx="12"/>
      <g fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">
        <circle cx="54" cy="78" r="13"/><path d="M33 131v-14a21 21 0 0 1 42 0v14m-52 0h214M144 51h40l22 21v48h-62zM184 51v22h22m-53 14h43m-43 10h43m-43 10h30M109 68H85m16-8 8 8-8 8m13 20h18m-8-8 8 8-8 8"/>
        <circle cx="337" cy="88" r="12"/><circle cx="477" cy="88" r="12"/><path d="M316 133v-15a21 21 0 0 1 42 0v15m98 0v-15a21 21 0 0 1 42 0v15m-193 0h207m-130-4 9-23h36l7 23m-45-91h47v31h-19l-12 10V69h-16z"/>
      </g>
      <g fill="currentColor" font-size="14" text-anchor="middle"><text x="130" y="157">Read later</text><text x="410" y="157">Discuss one question</text><text x="412" y="59">?</text></g>
    </svg><figcaption>原创图示 · 从保存文章到提出问题</figcaption></figure>`;
  }
  return '';
}
function pgWorkshopPrompt(task) {
  const chart = task.visual==='table'?'\n\n'+PG_CHART.map(([label,start,end])=>label+'：2023 年 '+start+'%，2025 年 '+end+'%').join('\n'):'';
  return {title:task.title,text:task.source.join('\n\n')+chart,reference:task.reference,language:task.language};
}

function pgSource(task) {
  return `<section class="card bank-source"><h2>材料</h2>${pgTaskVisual(task)}
    ${task.source.map((p,i)=>`<div class="bank-source-paragraph" id="pg-source-${i}" tabindex="-1">
      ${task.source.length>1?`<span class="bank-locator">第 ${i+1} 段</span>`:''}<p lang="en">${esc(p)}</p>
    </div>`).join('')}
    ${task.options?`<div class="bank-option-bank"><h3>备选${task.visual?'标题':'项'}</h3>
      ${task.options.map((choice,i)=>`<p lang="en"><b>${'ABCDE'[i]}.</b> ${esc(choice)}</p>`).join('')}</div>`:''}
  </section>`;
}

function pgQuestion(task,attempt,index) {
  const item = task.questions[index], options = item.options||task.options, selected = attempt.answers[index];
  const label = index+1;
  return `<fieldset class="bank-question" id="pg-q-${index}" data-pg-question="${index}">
    <legend><span>${label}.</span> ${esc(item.stem)}</legend>
    ${task.options?`<label class="form-field"><span>选择第 ${label} 项</span><select data-pg-option="${index}">
      <option value="">请选择</option>${options.map((o,i)=>`<option value="${i}" ${String(selected)===String(i)?'selected':''}>${'ABCDE'[i]}. ${esc(o)}</option>`).join('')}
    </select></label>`:options.map((o,i)=>`<label class="gk-option">
      <input type="radio" name="pg-q-${index}" value="${i}" data-pg-option="${index}" ${String(selected)===String(i)?'checked':''}><span lang="en">${'ABCD'[i]}. ${esc(o)}</span>
    </label>`).join('')}
    ${attempt.checked?`<div class="gk-feedback bank-pg-feedback">
      <strong>${Number(selected)===item.answer?'与参考答案一致':'需要复查'} · 参考 ${'ABCDE'[item.answer]}</strong>
      <p>${esc(item.explanation)}</p>${btn('回到材料依据','pg-bank-evidence',`data-paragraph="${item.paragraph}"`,'tiny')}
    </div>`:''}
  </fieldset>`;
}

function pgBankPractice(exam,part) {
  const task = courseBanks().pg[exam]?.[part];
  if (!task) return pgBankCatalog(exam);
  const state = pgBankState(exam,part);
  const header = pageTop(examName(exam)+' · '+task.title,task.intro,goLink(icon('back')+' 返回专项练习','training/'+exam,'btn tiny'));
  if (!task.questions) {
    const checked = state.checked && state.draft.trim();
    return `<section class="page compact bank-practice">${header}
      <div class="bank-workspace">${pgSource(task)}<section class="card bank-answer-panel">
        <h2>我的作答</h2><label class="form-field"><span>${task.language==='zh'?'输入译文':'输入英文作答'}</span>
          <textarea class="writing-area" id="pg-bank-draft" lang="${task.language}" maxlength="12000" data-pg-bank-draft>${esc(state.draft)}</textarea>
        </label><p class="bank-note" id="pg-bank-status" role="status">草稿自动保存</p>
        ${btn('查看参考与自查要点','pg-bank-written','','primary')}
        ${checked?`<section class="reference bank-pg-feedback" id="pg-bank-written-feedback">
          <h3>参考表达</h3><p class="bank-pre" lang="${task.language}">${esc(task.reference)}</p>
          <h3>对照自查</h3><ul>${task.checks.map(check=>`<li>${esc(check)}</li>`).join('')}</ul>
        </section>`:''}
      </section></div>
      ${checked?`<div id="pg-bank-next">${bankNext([
        ['继续修改','原作答保留为初稿，在修改台保存二稿。',btn('打开修改工作台','v3-open-revision',`data-kind="${part==='translation'?'translation':'writing'}"`,'btn tiny primary')],
        ['继续专项练习','选择本考试的其他题型。',goLink('返回专项练习','training/'+exam,'btn tiny')]
      ])}</div>`:''}
    </section>`;
  }
  const redo = state.redo && state.inRedo;
  const attempt = redo ? state.redo : state;
  const ids = redo ? attempt.ids : task.questions.map((_,i)=>i);
  const count = answeredIds(ids,attempt.answers).length;
  const wrong = attempt.checked ? ids.filter(i=>Number(attempt.answers[i])!==task.questions[i].answer) : [];
  const next = [];
  if (wrong.length) next.push(['重做错题',`重做本轮 ${wrong.length} 题，保留首次作答。`,btn('只重做错题','pg-bank-redo','','primary tiny')]);
  if (attempt.checked) {
    const paragraph = task.questions[wrong[0]??ids[0]].paragraph;
    next.push(['回看依据','定位到本轮对应的原文段落。',btn('定位原文','pg-bank-evidence',`data-paragraph="${paragraph}"`,'tiny')]);
    next.push(['继续专项练习','从本考试选择另一题型。',goLink('返回专项练习','training/'+exam,'btn tiny')]);
  }
  return `<section class="page compact bank-practice">${header}
    <div class="bank-workspace">${pgSource(task)}<section class="card bank-answer-panel">
      <div class="row between wrap"><h2>${redo?'错题重做':'我的作答'}</h2>
        ${redo?btn('查看首次作答','pg-bank-original','','tiny'):state.redo?btn('继续错题重做','pg-bank-resume-redo','','tiny'):''}</div>
      <p class="bank-note" id="pg-bank-status" role="status">已答 ${count} / ${ids.length} · 自动保存</p>
      ${ids.map(i=>pgQuestion(task,attempt,i)).join('')}
      ${attempt.checked?`<p class="gk-feedback bank-pg-feedback" role="status">参考答案一致 ${ids.length-wrong.length} / ${ids.length} 题。</p>`:''}
      ${btn(redo?'核对重做结果':'核对本次作答','pg-bank-check','','primary')}
    </section></div><div id="pg-bank-next">${bankNext(next)}</div>
  </section>`;
}
function activePgBank() {
  const [root,exam,part,bank] = route.split('/');
  if (root!=='pg' || bank!==PG_BANK_ID) return null;
  const task = courseBanks().pg[exam]?.[part];
  return task?{task,state:pgBankState(exam,part)}:null;
}

document.addEventListener('change', event => {
  if (event.target.dataset.pgOption===undefined) return;
  const active = activePgBank();
  if (!active) return;
  const {task,state} = active;
  const attempt = state.inRedo?state.redo:state;
  const ids = state.inRedo?attempt.ids:task.questions.map((_,i)=>i);
  const index = Number(event.target.dataset.pgOption);
  attempt.answers[index] = event.target.value;
  attempt.checked = false;
  state.updated = now();
  if (!state.inRedo && state.redo) {
    state.redo = null;
    $('[data-action="pg-bank-resume-redo"]')?.remove();
  }
  $$('.bank-pg-feedback').forEach(node=>node.remove());
  $('#pg-bank-next').innerHTML = '';
  const saved = persist();
  $('#pg-bank-status').textContent = '已答 '+answeredIds(ids,attempt.answers).length+' / '+ids.length+' · '+(saved?'已保存':'保存失败');
});
document.addEventListener('input', event => {
  if (!event.target.hasAttribute('data-pg-bank-draft')) return;
  const active = activePgBank();
  if (!active) return;
  active.state.draft = event.target.value;
  active.state.checked = false;
  active.state.updated = now();
  $('#pg-bank-written-feedback')?.remove();
  $('#pg-bank-next')?.remove();
  scheduleSave();
});
document.addEventListener('click', event => {
  const control = event.target.closest('[data-action^="pg-bank-"]');
  const active = control && activePgBank();
  if (!active) return;
  event.preventDefault();
  event.stopImmediatePropagation();
  const {task,state} = active, action = control.dataset.action;
  if (action==='pg-bank-evidence') {
    const target = $('#pg-source-'+control.dataset.paragraph);
    $$('.bank-source-paragraph').forEach(el=>el.classList.toggle('bank-source-mark',el===target));
    target?.scrollIntoView({block:'nearest'});
    target?.focus({preventScroll:true});
    return;
  }
  if (action==='pg-bank-written') {
    if (!state.draft.trim()) return toast('先写下自己的作答，再查看参考');
    state.checked = true;
  } else if (action==='pg-bank-original' || action==='pg-bank-resume-redo') {
    state.inRedo = action==='pg-bank-resume-redo';
  } else {
    const attempt = state.inRedo?state.redo:state;
    const ids = state.inRedo?attempt.ids:task.questions.map((_,i)=>i);
    if (action==='pg-bank-check') {
      const missing = ids.find(id=>!hasAnswer(attempt.answers[id]));
      if (missing!==undefined) {
        $('#pg-q-'+missing)?.scrollIntoView({block:'center'});
        $('#pg-q-'+missing+' :is(input,select)')?.focus({preventScroll:true});
        return toast('请先完成当前练习的每一题');
      }
      if (task.unique && new Set(ids.map(id=>attempt.answers[id])).size!==ids.length) {
        return toast('每个选项最多使用一次，请检查重复选择');
      }
      attempt.checked = true;
    } else if (action==='pg-bank-redo') {
      const wrong = ids.filter(id=>Number(attempt.answers[id])!==task.questions[id].answer);
      if (!attempt.checked||!wrong.length) return;
      state.redo = {ids:wrong,answers:{},checked:false};
      state.inRedo = true;
    }
  }
  state.updated = now();
  persist();
  render(true);
  if (action==='pg-bank-redo') $('.bank-answer-panel')?.scrollIntoView({block:'start'});
},true);

function pgBankResumes() {
  return Object.keys(courseBanks().pg).flatMap(exam=>PG_PARTS.flatMap(([part,label])=>{
    const run = S.pgBankPractice?.[exam+'/'+PG_BANK_ID+'/'+part];
    if (!run || (!run.draft.trim() && !Object.values(run.answers).some(hasAnswer))) return [];
    return [{updated:run.updated,label:examName(exam)+' · '+label,path:pgBankPath(exam,part)}];
  })).sort((a,b)=>b.updated.localeCompare(a.updated));
}

result = function(record) {
  if (!record) return missing();
  const ids = Object.keys(record.answers).filter(id=>hasAnswer(record.answers[id]));
  const wrong = ids.filter(id=>!isCorrect(id,record.answers,record.paper));
  const evidencePath = 'analysis/'+record.id+(ids.some(id=>Number(id)>=46)?'/reading':'');
  const writeActions = ['writing','translation'].filter(kind=>record[kind]?.trim()||record.images?.[kind]).map(kind=>
    btn(kind==='writing'?'修改作文':'修改译文','v3-open-revision',`data-kind="${kind}"`,'tiny'));
  const actions = [];
  if (wrong.length) actions.push(['重做错题',`本次有 ${wrong.length} 道已答错题，可进入错题复习。`,
    btn('复习本次错题','bank-cet-redo',`data-record="${esc(record.id)}"`,'primary tiny')]);
  actions.push(['回看答卷与依据','对照答案、阅读原文和你标记的依据。',
    goLink('查看答卷解析',evidencePath,'btn tiny')]);
  if (writeActions.length) actions.push(['继续修改写译','从已提交的原作答建立修改稿。',`<div class="row wrap">${writeActions.join('')}</div>`]);
  return `<section class="page compact">
    ${pageTop('本次练习记录',paperTitle(record.paper)+' · '+recordModeLabel(record),goLink('返回试卷列表','papers/'+record.paper.exam,'btn tiny'))}
    <section class="card history-card"><h2>已答 ${ids.length} 道客观题，参考答案一致 ${ids.length-wrong.length} 道</h2>
      <p>写作 ${wordCount(record.writing)} 词 · 翻译 ${wordCount(record.translation)} 词。写译可继续修改与自查。</p>
    </section>${bankNext(actions)}
  </section>`;
};

document.addEventListener('click', event => {
  const button = event.target.closest('[data-action="bank-cet-redo"]');
  if (!button) return;
  event.preventDefault();
  event.stopImmediatePropagation();
  const record = getRecord(button.dataset.record);
  if (!record) return;
  collectRecordMistakes(record);
  const keys = reviewUnits().filter(unit=>paperKey(unit.item.paper)===record.paperKey &&
    hasAnswer(record.answers[unit.item.qid]) && !isCorrect(unit.item.qid,record.answers,record.paper)).map(unit=>unit.key);
  if (!keys.length) return toast('本次没有待重做的题');
  if (unfinishedReviewRun()) {
    navigate('review');
    return toast('本次错题已加入队列，当前复习进度已保留');
  }
  startReview(keys);
},true);

loginPage=function(){location.assign('/login');return '<p>正在打开登录页面…</p>';};
about=function(){modal('关于得言','<p>得言面向初高中学生、家长与老师，提供分年级练习、高考专项、词汇训练和写译修改。课程作答和学习笔记随账号保存。</p>');};
const schoolRender = render;
const schoolSections = new Set(['welcome','login','home','today','subjects','gaokao','workshop','word-lab','expressions','vocabulary','notes','review']);
render = function(preserve=false) {
  const destination = entrySession && window.DeyanStudy?.destination(location.hash);
  if (destination) {
    location.replace(destination);
    return;
  }
  const [section,id] = location.hash.replace(/^#\/?/,'').split('/');
  if (section==='gaokao' && (!id || id==='papers' || id==='paper' || (id==='special' && !location.hash.split('/')[3]))) {
    location.replace('/learn/banks/'+(id==='special'?'specials':'papers')+'?stage=senior');
    return;
  }
  let target;
  if (!schoolSections.has(section) || (section==='subjects' && id && !DEYAN_EXAM_TRACKS.some(([stage])=>stage===id))) target = 'subjects';
  if (section==='workshop' && id && !schoolRevision(S.revisions?.[id])) target = 'workshop';
  if (section==='review' && id) target = 'review';
  if (target) history.replaceState(null,'','#/'+target);
  schoolRender(preserve);
};
if(!location.hash.startsWith('#/'))history.replaceState(null,'','#/'+window.DEYAN_INITIAL_ROUTE);
render();
})();
