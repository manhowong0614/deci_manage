(() => {
  const root = document.querySelector('[data-guided-vocab]');
  if (!root) return;
  const get = key => root.querySelector(`[data-guide="${key}"]`);
  const {view: initial, locale} = JSON.parse(get('data').textContent);
  const tr = (zh,en) => locale==='en' ? en : zh;
  const form = get('form'), input = get('answer'), feedback = get('feedback');
  const voice = 'speechSynthesis' in window && 'SpeechSynthesisUtterance' in window;
  const phases = {
    learn:tr('认识新词','Study the word'), copy:tr('看词跟打','Copy the word'),
    recall:tr('看释义默写','Recall the spelling'), context:tr('在句中填词','Complete the sentence'),
  };
  const clean = value => value.normalize('NFKC').toLowerCase().replace(/[’‘]/g,"'").replace(/[‐‑–—]/g,'-').trimStart().replace(/\s+/g,' ');
  let view = initial, busy = false, composing = false;

  function letters() {
    if (view.phase !== 'copy') return;
    const typed = Array.from(clean(input.value)), expected = Array.from(clean(view.word));
    get('letters').replaceChildren(...Array.from(view.word+(typed.slice(expected.length).join('')), (ch,i) => {
      const span = document.createElement('span');
      span.textContent = ch;
      if (i < typed.length) span.dataset.key = typed[i]===expected[i] ? 'correct' : 'wrong';
      else if (i===typed.length) span.dataset.key = 'next';
      return span;
    }));
  }

  function render({focus = false, preserveInput = false} = {}) {
    const done = view.phase==='done', learning = view.phase==='learn', copy = view.phase==='copy';
    const context = view.phase==='context';
    const meter = get('meter');
    meter.max = view.total || 1;
    meter.value = view.complete;
    get('count').textContent = `${view.complete} / ${view.total}`;
    get('stage').hidden = done;
    get('finish').hidden = !done;
    if (done) {
      get('end-title').textContent = view.total ? tr('本轮完成','Round complete') : tr('今天练完了','All caught up');
      const results = [tr(`独立答对 ${view.independent} 个`,`${view.independent} answered unaided`),
                       tr(`需再练 ${view.practise} 个`,`${view.practise} to practise again`)];
      if (view.reviewed) results.push(tr(`已看词卡 ${view.reviewed} 个`,`${view.reviewed} flashcards reviewed`));
      get('results').textContent = view.total ? results.join(' · ') : '';
      get('due').textContent = view.nextDue ? tr(`下次复习 ${view.nextDue}`,`Next review ${view.nextDue}`) : '';
      get('next-round').hidden = !view.ready;
      if (focus) get('end-title').focus({preventScroll:true});
      return;
    }
    get('phase').textContent = phases[view.phase];
    get('wordline').hidden = !learning;
    get('word').textContent = learning ? view.word : '';
    get('speak').hidden = !voice;
    get('ipa').textContent = learning ? view.ipa : '';
    get('ipa').hidden = !learning || !view.ipa;
    get('gloss').textContent = [view.pos,view.gloss].filter(Boolean).join('  ');
    get('gloss').hidden = context;
    get('context').hidden = !context;
    get('before').textContent = view.before || '';
    get('after').textContent = view.after || '';
    get('example').hidden = !learning || !view.example;
    get('example').children[0].textContent = learning ? view.example : '';
    get('example').children[1].textContent = learning ? view.translation : '';
    get('learn').hidden = !learning;
    get('study').textContent = view.typing ? tr('跟打一次','Type it once') : tr('已认识，继续','Continue');
    get('quick').hidden = !view.typing;
    form.hidden = learning;
    get('letters').hidden = !copy;
    get('hint').hidden = copy;
    get('later').hidden = copy;
    get('hint-text').hidden = !view.hint;
    get('hint-text').textContent = view.hint || '';
    if (!preserveInput) input.value = '';
    input.removeAttribute('aria-invalid');
    letters();
    if (focus) (learning ? get('study') : input).focus({preventScroll:true});
  }

  async function send(action,answer) {
    if (busy) return;
    busy = true;
    root.setAttribute('aria-busy','true');
    feedback.textContent = '';
    feedback.removeAttribute('data-error');
    try {
      const response = await fetch(location.pathname + location.search,{
        method:'POST', headers:{'Content-Type':'application/json','X-CSRF-Token':root.dataset.csrf},
        body:JSON.stringify({action,answer,id:view.id,revision:view.revision}),
      });
      const result = await response.json();
      if ((!response.ok && response.status!==409) || !result.view) throw new Error();
      view = result.view;
      render({focus:true,preserveInput:response.ok && (action==='hint' || !!result.wrongAt)});
      if (response.status===409) feedback.textContent = tr('已同步最新进度','Latest progress synced');
      else if (result.wrongAt) {
        feedback.dataset.error = '';
        input.setAttribute('aria-invalid','true');
        const pos = result.wrongAt;
        feedback.textContent = pos > Array.from(clean(input.value)).length ? tr('还有字符没写完', 'The spelling is incomplete') :
          tr(`从第 ${pos} 个字符开始不匹配`, `Check from character ${pos}`);
      } else if (result.correct && view.phase!=='done') feedback.textContent = tr('正确','Correct');
    } catch {
      feedback.dataset.error = '';
      feedback.textContent = tr('未保存，请再试一次','Not saved. Please try again.');
    } finally {
      busy = false;
      root.removeAttribute('aria-busy');
    }
  }

  input.addEventListener('compositionstart', () => { composing = true; });
  input.addEventListener('compositionend', () => { composing = false; letters(); });
  input.addEventListener('input', () => {
    input.removeAttribute('aria-invalid');
    if (feedback.hasAttribute('data-error')) feedback.textContent = '';
    if (!composing) letters();
  });
  form.addEventListener('submit', event => {
    event.preventDefault();
    if (!composing && input.value.trim()) send('answer',input.value);
  });
  for (const name of ['study','quick','hint','later','next-round']) get(name).addEventListener('click',() => send(name));
  get('speak').addEventListener('click',()=>{
    if (!voice || view.phase!=='learn') return;
    const utterance = new SpeechSynthesisUtterance(view.word);
    utterance.lang = 'en-US';
    utterance.rate = .9;
    speechSynthesis.cancel();
    speechSynthesis.speak(utterance);
  });
  render({focus:initial.phase!=='learn' && initial.phase!=='done' && matchMedia('(pointer:fine)').matches});
})();
