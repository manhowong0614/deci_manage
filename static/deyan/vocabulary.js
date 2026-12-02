(() => {
  const root = document.querySelector('[data-vocab-training]');
  if (!root) return;
  const get = key => root.querySelector(`[data-vocab-${key}]`);
  if (!get('data')) return;
  const {cards,day,locale,mode,task,initialPhase,states:initial} = JSON.parse(get('data').textContent);
  const sentence = mode==='sentence';
  const listening = task==='listen', independent = listening || task==='recall';
  const trackTyping = task==='copy' || listening;
  const tr = (zh,en) => locale==='en' ? en : zh;
  const form = get('form'), input = get('answer'), status = get('status');
  const phaseOf = card => states[card.id]?.phase || initialPhase;
  let states = initial, current, busy = false, composing = false, revealed = false;
  let inputStarted = null, inputTime = 0, correctCharacters = 0;
  const checked = new Set(), correctFirst = new Set();
  const due = card => !sentence && !independent && phaseOf(card)==='done' && states[card.id].due<=day;
  const supportsVoice = 'speechSynthesis' in window && 'SpeechSynthesisUtterance' in window;
  get('speak').hidden = !supportsVoice;
  if (get('audio-key')) get('audio-key').hidden = !supportsVoice;
  const normalize = value => (sentence && !independent ? value : value.toLowerCase()).normalize('NFKC')
    .replace(/[‘’]/g,"'").replace(/[“”]/g,'"').replace(/[‐‑–—]/g,'-').trimStart().replace(/\s+/g,' ');

  function letters() {
    const entered = Array.from(normalize(input.value));
    const preview = Array.from(current.word, (letter,i) => {
      const span = document.createElement('span');
      span.textContent = letter;
      if (i<entered.length) span.dataset.key = entered[i]=== (letter===' ' ? ' ' : normalize(letter)) ? 'correct' : 'wrong';
      else if (i===entered.length) span.dataset.key = 'next';
      return span;
    });
    const extra = entered.slice(preview.length);
    for (const letter of extra) {
      const span = document.createElement('span');
      span.textContent = letter;
      span.dataset.key = 'wrong';
      preview.push(span);
    }
    get('guide').replaceChildren(...preview);
  }

  function render(focus=false, stay=null) {
    revealed = false;
    current = stay || cards.find(c => phaseOf(c)==='copy') || cards.find(c => phaseOf(c)==='card') ||
      cards.find(c => phaseOf(c)==='recall');
    const total = cards.length, completed = cards.filter(c=>phaseOf(c)==='done').length;
    get('meter').value = completed;
    get('tally').textContent = `${completed} / ${total}`;
    get('body').hidden = !current;
    get('finish').hidden = !!current;
    const phase = current ? phaseOf(current) : '';
    root.querySelectorAll('[data-phase]').forEach(node => {
      if (node.dataset.phase===phase) node.setAttribute('aria-current','step');
      else node.removeAttribute('aria-current');
    });
    status.textContent = '';
    status.removeAttribute('data-error');
    input.removeAttribute('aria-invalid');
    if (!current) {
      get('finish-count').textContent = sentence ? tr(`已练习 ${total} 个句子`, `${total} sentences practised`) :
        tr(`已练习 ${total} 个词条`, `${total} entries practised`);
      const stats = get('stats');
      if (trackTyping && checked.size) {
        const accuracy = Math.round(100 * correctFirst.size / checked.size);
        const rate = Math.round((correctCharacters/5)/(inputTime/60000));
        stats.textContent = tr(`本次一次拼对率 ${accuracy}%`, `First-try accuracy ${accuracy}%`) + (inputTime>=5000 ?
          tr(` · 打字速度 ${rate} WPM`,` · Typing speed ${rate} WPM`) : '');
        stats.hidden = false;
      }
      get('review').hidden = !cards.some(due);
      if (focus) get('finish').querySelector('a').focus({preventScroll:true});
      return;
    }
    const study = phase==='card', copy = phase==='copy', memory = phase==='recall';
    get('prompt').textContent = listening ? (supportsVoice ?
      tr('播放发音，输入听到的内容','Play the audio and type what you hear') :
      tr('当前浏览器不支持朗读，请切换练习方式','Speech playback is unavailable. Try another mode.')) :
      task==='recall' ? tr('根据中文提示输入英文整句','Type the sentence from its Chinese meaning') :
      sentence ? tr('照着例句打字，保留大小写和标点','Type the example, including capitals and punctuation') :
      study ? (current.typing ? tr('记住拼写和释义','Study the spelling and meaning') : tr('词卡复习','Flashcard review')) :
      copy ? tr('照着单词打字','Type the word as shown') : tr('根据释义写出英文','Type the English word from its meaning');
    get('wordline').hidden = memory && !listening;
    get('word').textContent = memory ? '' : current.word;
    get('ipa').textContent = memory ? '' : current.ipa;
    get('ipa').hidden = memory || !current.ipa;
    get('pos').textContent = current.pos;
    get('gloss').textContent = current.gloss;
    get('context').hidden = listening || !current.gloss;
    const example = get('example');
    example.hidden = !study || !current.example;
    example.children[0].textContent = example.hidden ? '' : current.example;
    example.children[1].textContent = example.hidden ? '' : current.example_zh;
    form.hidden = study;
    get('study').hidden = !study;
    get('next').textContent = current.typing ? tr('开始跟打','Start typing') : tr('已学习，继续','Studied, continue');
    get('guide').hidden = !copy;
    get('reveal').hidden = !memory;
    if (independent) get('reveal').textContent = tr('查看拼写提示','Show spelling hint');
    input.value = '';
    if (copy) letters();
    if (focus) (study ? get('next') : input).focus({preventScroll:true});
  }

  async function send(action,card,answer) {
    if (busy || !card) return;
    busy = true;
    root.setAttribute('aria-busy','true');
    status.textContent = '';
    status.removeAttribute('data-error');
    const submittedAt = performance.now();
    try {
      const res = await fetch(location.pathname+location.search,{
        method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':root.dataset.csrf},
        body:JSON.stringify({action,id:card.id,answer})
      });
      const result = await res.json();
      if (res.status===409 && result.cards) {
        states = result.cards;
        render(true);
        status.textContent = tr('已同步这节小课的最新进度','Latest lesson progress synced');
        return;
      }
      if (!res.ok) throw new Error();
      states = result.cards;
      if (trackTyping && (action==='copy' || action==='recall')) {
        if (result.ok && !checked.has(card.id)) correctFirst.add(card.id);
        checked.add(card.id);
        if (result.ok) {
          if (inputStarted!==null) {
            inputTime += submittedAt-inputStarted;
            correctCharacters += Array.from(answer.trim()).length;
          }
          inputStarted = null;
        }
      }
      if (!result.ok) {
        status.dataset.error = '';
        status.textContent = sentence ? tr('还有字符未对上，再试一次','Some characters do not match. Try again.') :
          tr('拼写还不对，再试一次','Not quite. Try the spelling again.');
        input.setAttribute('aria-invalid','true');
        input.focus();
        return;
      }
      render(true, action==='study' && card.typing || action==='reveal' || action==='review' ? card : null);
      if (action==='recall' || sentence) status.textContent = tr('输入正确，已保存','Correct. Progress saved.');
    } catch {
      status.dataset.error = '';
      status.textContent = tr('进度暂未保存，请重试','Progress was not saved. Try again.');
    } finally {
      busy = false;
      root.removeAttribute('aria-busy');
    }
  }
  form.addEventListener('submit',event=>{
    event.preventDefault();
    if (!composing && current && input.value.trim()) send(phaseOf(current),current,input.value);
  });
  const update = () => {
    if (trackTyping && inputStarted===null && input.value) inputStarted=performance.now();
    input.removeAttribute('aria-invalid');
    if (status.hasAttribute('data-error')) status.textContent = '';
    if (current && (phaseOf(current)==='copy' || revealed)) letters();
  };
  input.addEventListener('compositionstart',()=>{composing=true;});
  input.addEventListener('compositionend',()=>{composing=false;update();});
  if (sentence) input.addEventListener('keydown',event=>{
    if (event.key==='Enter' && !event.isComposing && !composing) {
      event.preventDefault();
      form.requestSubmit();
    }
  });
  input.addEventListener('input',()=>{if (!composing) update();});
  get('next').addEventListener('click',()=>send('study',current));
  get('reveal').addEventListener('click',()=>{
    if (!independent) return send('reveal',current);
    revealed = !revealed;
    get('guide').hidden = !revealed;
    get('reveal').textContent = revealed ? tr('隐藏提示','Hide hint') : tr('查看拼写提示','Show spelling hint');
    if (revealed) letters();
    input.focus();
  });
  get('review').addEventListener('click',()=>send('review',cards.find(due)));
  function speak() {
    if (!current || !supportsVoice || (phaseOf(current)==='recall' && !listening)) return;
    const say = new SpeechSynthesisUtterance(current.word);
    say.lang = 'en-US';
    say.rate = .9;
    speechSynthesis.cancel();
    speechSynthesis.speak(say);
  }
  get('speak').addEventListener('click',speak);
  if (listening && supportsVoice) root.addEventListener('keydown',event=>{
    if (event.altKey && event.key==='ArrowDown') {
      event.preventDefault();
      speak();
    }
  });
  render();
})();
