(() => {
  const root = document.querySelector('[data-vocab-game]');
  if (!root) return;
  const get = key => root.querySelector(`[data-game="${key}"]`);
  const {game,items,locale} = JSON.parse(get('data').textContent);
  const tr = (zh,en) => locale==='en' ? en : zh;
  const speaking = 'speechSynthesis' in window && 'SpeechSynthesisUtterance' in window;
  const unavailable = game==='listen' && !speaking;
  const minimum = game==='retry' ? 1 : 2;
  const play = get('stage'), finish = get('finish'), options = get('options'), next = get('next');
  const input = get('input'), feedback = get('feedback');
  const instructions = {
    match:tr('先选单词，再选对应词义','Select a word, then its meaning'),
    meaning:tr('选出对应的词义','Choose the meaning'),
    listen:tr('听发音，选出词义','Listen and choose the meaning'),
    retry:tr('根据词义重新拼写','Recall the spelling'),
  };
  const normalize = value => value.normalize('NFKC').toLowerCase().replace(/[’‘]/g,"'").replace(/[‐‑–—]/g,'-').trim().replace(/\s+/g,' ');
  let round, answered, correct, streak, best, current, locked, missed, selected, batch, pairs, hadMiss;
  let composing = false;
  const shuffle = values => {
    const list = values.slice();
    for (let i=list.length-1;i>0;i--) {
      const j=Math.floor(Math.random()*(i+1));
      [list[i],list[j]]=[list[j],list[i]];
    }
    return list;
  };
  const say = word => {
    if (!speaking) return;
    const utterance = new SpeechSynthesisUtterance(word);
    utterance.lang = 'en-US';
    utterance.rate = .9;
    utterance.onerror = event => {
      if (!['canceled','interrupted'].includes(event.error) && !locked && current.word===word) {
        announce(tr('未能播放，请重试或切换到词义快选','Could not play audio. Try again or switch to the meaning quiz.'),true);
      }
    };
    speechSynthesis.cancel();
    speechSynthesis.speak(utterance);
  };
  const announce = (message,wrong=false) => {
    feedback.textContent = message;
    feedback.toggleAttribute('data-error',wrong);
  };
  function progress() {
    get('meter').max = round.length || 1;
    get('meter').value = answered;
    get('count').textContent = `${answered} / ${round.length}`;
  }
  function button(text, handler, key) {
    const node = document.createElement('button');
    node.type='button';
    node.className = 'vocab-game-option';
    if (key) {
      const badge = document.createElement('span');
      badge.textContent = key;
      badge.setAttribute('aria-hidden','true');
      node.append(badge);
    }
    node.append(document.createTextNode(text));
    node.addEventListener('click',handler);
    return node;
  }
  function done(focus = true) {
    play.hidden = true;
    finish.hidden = false;
    const heading = get('end-title'), canPlay = round.length>=minimum && !unavailable;
    heading.textContent = canPlay ? tr('本轮完成','Round complete') : unavailable ? tr('当前浏览器无法朗读','Speech playback is unavailable') :
      game==='retry' ? tr('暂时没有错词','No missed words yet') : tr('本课词条不足','Not enough entries');
    get('score').textContent = canPlay ? (game==='match' ? tr(`配对成功 ${answered} 组 · 一次配对正确 ${correct} 组`,`${answered} pairs matched · ${correct} on the first try`) :
      tr(`答对 ${correct} / ${answered} · 最长连对 ${best}`,`${correct} / ${answered} correct · Best streak ${best}`)) :
      game==='retry' ? tr('背词时拼错、用过提示或跳过的词，会在这里出现。','Words you miss, use a hint for, or skip in guided training will appear here.') : '';
    get('missed').hidden = !missed.size;
    get('missed').textContent = missed.size ? tr('还可再练 '+[...missed].join('、'),'Keep practising '+[...missed].join(', ')) : '';
    get('restart').hidden = !canPlay;
    if (focus) heading.focus({preventScroll:true});
  }
  function choose(chosen,buttons) {
    if (locked) return;
    locked = true;
    const correctChoice = chosen===current.id;
    tally(correctChoice);
    if (!correctChoice) missed.add(current.word);
    for (const node of buttons) {
      if (node.dataset.id===current.id) node.dataset.result='correct';
      else if (node.dataset.id===chosen) node.dataset.result='wrong';
      node.disabled=true;
    }
    announce(correctChoice ? tr('正确','Correct') : game==='listen' ? `${current.word} · ${current.gloss}` : tr('正确词义 '+current.gloss,'Meaning: '+current.gloss),!correctChoice);
    next.hidden = false;
    next.focus({preventScroll:true});
  }
  function tally(ok) {
    answered++;
    if (ok) {
      correct++;
      best=Math.max(best,++streak);
    } else streak=0;
    progress();
  }
  function present(focus = true) {
    if (answered===round.length) return done(focus);
    current = round[answered];
    locked = false;
    hadMiss = false;
    next.hidden = true;
    announce('');
    const prompt = get('prompt'), audio = get('audio');
    prompt.hidden = game==='listen';
    prompt.textContent = game==='listen' ? '' : game==='retry' ? current.gloss : current.word;
    prompt.lang = game==='meaning' ? 'en' : 'zh-CN';
    audio.hidden = game!=='listen';
    if (game==='retry') {
      input.value = '';
      input.disabled = false;
      get('reveal').disabled = false;
      input.removeAttribute('aria-invalid');
    } else {
      const choices = shuffle([current,...shuffle(items.filter(item=>item.id!==current.id)).slice(0,3)]);
      const nodes = choices.map((item,i)=>{
        const node = button(item.gloss,()=>choose(item.id,nodes),String(i+1));
        node.dataset.id=item.id;
        return node;
      });
      options.replaceChildren(...nodes);
    }
    if (focus) (game==='listen' ? audio : game==='retry' ? input : prompt).focus({preventScroll:true});
  }
  function pair(word,meaning,node) {
    if (locked) return;
    const open = batch.find(item=>item.id===word);
    const wordButton = [...get('words').children].find(el=>el.dataset.id===word);
    if (word!==meaning) {
      pairs.wrong.add(word);
      missed.add(open.word);
      node.dataset.result='wrong';
      announce(tr('这组不匹配，再选一次','Not a match. Try again.'),true);
      return;
    }
    for (const item of [node,wordButton]) {
      item.dataset.result='correct';
      item.disabled=true;
      item.removeAttribute('aria-pressed');
    }
    pairs.matched++;
    selected=null;
    tally(!pairs.wrong.has(word));
    announce(tr('配对成功','Matched'));
    if (pairs.matched===batch.length) {
      next.hidden=false;
      next.focus({preventScroll:true});
      locked=true;
    } else get('words').querySelector('button:not(:disabled)')?.focus({preventScroll:true});
  }
  function presentMatch(focus = true) {
    if (answered===round.length) return done(focus);
    const remaining = round.length-answered;
    batch = round.slice(answered,answered+(remaining===5 ? 3 : 4));
    pairs = {matched:0, wrong:new Set()};
    next.hidden=true;
    locked=false;
    selected=null;
    announce('');
    get('words').replaceChildren(...batch.map(item=>{
      const node = button(item.word,()=>{
        if (locked) return;
        selected=item.id;
        for (const el of get('words').querySelectorAll('button:not(:disabled)')) el.setAttribute('aria-pressed',String(el===node));
        for (const el of get('glosses').querySelectorAll('[data-result=wrong]')) delete el.dataset.result;
        announce('');
      });
      node.dataset.id=item.id;
      node.lang='en';
      node.setAttribute('aria-pressed','false');
      return node;
    }));
    get('glosses').replaceChildren(...shuffle(batch).map(item=>{
      const node=button(item.gloss,()=>{
        if (!selected) return announce(tr('先选一个单词','Select a word first'),true);
        for (const el of get('glosses').querySelectorAll('[data-result=wrong]')) delete el.dataset.result;
        pair(selected,item.id,node);
      });
      node.dataset.id=item.id;
      return node;
    }));
    if (focus) get('words').firstElementChild?.focus({preventScroll:true});
  }
  function spell(reveal = false) {
    if (locked || (!reveal && !input.value.trim())) return;
    if (!reveal && !current.spellings.some(spelling=>normalize(spelling)===normalize(input.value))) {
      input.setAttribute('aria-invalid','true');
      hadMiss=true;
      announce(tr('拼写不匹配，再试一次','Check the spelling and try again'),true);
      return;
    }
    locked = true;
    if (reveal || hadMiss) missed.add(current.word);
    tally(!reveal && !hadMiss);
    announce(reveal ? current.word : tr('正确','Correct'));
    input.disabled=true;
    get('reveal').disabled=true;
    next.hidden=false;
    next.focus({preventScroll:true});
  }
  function restart(focus = true) {
    round = shuffle(items).slice(0,8);
    answered=correct=streak=best=0;
    missed=new Set();
    progress();
    if (unavailable || round.length<minimum) return done(focus);
    finish.hidden=true;
    play.hidden=false;
    get('instruction').textContent=instructions[game];
    get('match').hidden=game!=='match';
    get('spelling').hidden=game!=='retry';
    options.hidden=game!=='meaning' && game!=='listen';
    (game==='match' ? presentMatch : present)(focus);
  }
  next.addEventListener('click',()=> (game==='match' ? presentMatch : present)());
  get('restart').addEventListener('click',()=> restart());
  get('audio').addEventListener('click',()=> current && say(current.word));
  get('spelling').addEventListener('submit',event=>{event.preventDefault();if (!composing) spell();});
  input.addEventListener('compositionstart',()=>{composing=true;});
  input.addEventListener('compositionend',()=>{composing=false;});
  get('reveal').addEventListener('click',()=>spell(true));
  input.addEventListener('input',()=>input.removeAttribute('aria-invalid'));
  root.addEventListener('keydown',event=>{
    if (play.hidden || locked || event.target.closest('details') || event.altKey || event.ctrlKey || event.metaKey) return;
    if ((game==='meaning' || game==='listen') && /^[1-4]$/.test(event.key)) {
      event.preventDefault();
      options.children[Number(event.key)-1]?.click();
    }
  });
  restart(matchMedia('(pointer:fine)').matches);
})();
