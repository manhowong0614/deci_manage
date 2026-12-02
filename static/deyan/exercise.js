(() => {
  const form = document.querySelector('[data-exercise]');
  if (!form) return;
  const timed = form.hasAttribute('data-timed-exam');
  const sectionSheet = form.hasAttribute('data-paper-answer-sheet');
  const questions = Array.from(form.querySelectorAll('[data-question]'));
  if (!questions.length) return;
  const jump = form.querySelector('[data-jump]');
  const previous = form.querySelector('[data-prev]');
  const next = form.querySelector('[data-next]');
  const finish = form.querySelector('[data-finish]');
  const count = form.querySelector('[data-count]');
  const progress = form.querySelector('progress');
  const share = form.querySelector('[data-last]');
  const material = document.querySelector('.exercise-material');
  const materialGroups = Array.from(material?.querySelectorAll('[data-exam-group]') || []);
  const materialBlanks = Array.from(material?.querySelectorAll('[data-exam-blank]') || []);
  const optionBanks = Array.from(form.querySelectorAll('[data-option-bank]'));
  const passagePicker = material?.querySelector('[data-passage-picker]');
  const passageButtons = Array.from(passagePicker?.querySelectorAll('[data-passage-start]') || []);
  const listeningPlayers = material?.querySelector('[data-listening-players]');
  const listeningButtons = Array.from(listeningPlayers?.querySelectorAll('[data-listening-jump]') || []);
  const tracks = Array.from(listeningPlayers?.querySelectorAll('[data-listening-player]') || []);
  const fullTrack = listeningPlayers?.querySelector('[data-full-audio]');
  const answerQuestions = form.querySelector('[data-answer-questions]');
  const answerSide = form.closest('.answer-side');
  const numGrid = document.querySelector('[data-exam-number-grid]');
  const sectionJumps = document.querySelector('[data-exam-section-jumps]');
  const en = document.documentElement.lang === 'en';
  const wide = matchMedia('(min-width: 1160px)');
  const canPair = () => form.hasAttribute('data-exam-desk') && wide.matches;
  const restored = document.querySelector('[data-draft-restored]');
  if (restored) setTimeout(() => { restored.hidden = true; },4200);
  if (material && matchMedia('(max-width: 780px)').matches) material.open = false;
  document.querySelector('[data-open-material]')?.addEventListener('click', event => {
    material.open = true;
    const activeBlank = material.querySelector('.exam-blank.is-current');
    if (activeBlank) {
      event.preventDefault();
      activeBlank.scrollIntoView({block:'center'});
    }
  });

  function value(question) {
    if (question.querySelector('[data-continuation]')) return JSON.stringify(followUps(question).map(input=>input.value.trim()));
    const input = question.querySelector('textarea, input:not([type=radio]), input:checked');
    return input ? input.value.trim() : '';
  }
  function validLetter(input,answer) {
    return !input.dataset.letters || (answer.length === 1 && input.dataset.letters.includes(answer.toUpperCase()));
  }
  const followUps = question => Array.from(question.querySelectorAll('[data-continuation] textarea'));
  function finished(question,answer=value(question)) {
    const parts = followUps(question);
    if (parts.length) return parts.every(input=>input.value.trim());
    return !!answer && validLetter(question.querySelector('input,textarea'),answer);
  }
  const initial = questions.map(value);
  const firstEmpty = questions.findIndex(q=>!finished(q));
  let index = firstEmpty === -1 ? questions.length - 1 : firstEmpty;
  const target = /^#question-(\d+)$/.exec(location.hash);
  if (target && Number(target[1]) >= 1 && Number(target[1]) <= questions.length) index = Number(target[1]) - 1;
  let dirty = false;
  const numberAt = i => Number(questions[i].dataset.number || i + 1);
  const printedAt = i => questions[i].dataset.displayNumber || String(numberAt(i));
  const groupsByQuestion = questions.map((_,i) => materialGroups.find(group =>
    numberAt(i) >= Number(group.dataset.first) && numberAt(i) <= Number(group.dataset.last)));
  const groupAt = i => groupsByQuestion[i];
  const printedCounts = new Map();
  questions.forEach((_,i) => printedCounts.set(printedAt(i),(printedCounts.get(printedAt(i)) || 0)+1));
  const labelAt = i => questions[i].dataset.answerLabel || (en ? 'Question ' + printedAt(i) : '第 ' + printedAt(i) + ' 题');
  const categoryAt = i => groupAt(i)?.dataset.groupCategory || questions[i].dataset.sheetCategory ||
    numGrid?.dataset.otherLabel || '';
  const modeAt = i => questions[i].dataset.inlineAnswer;
  const wordBatch = () => wide.matches ? 10 : 2;
  const ranges = new Map();
  for (let i = 0; i < questions.length;) {
    const group = groupAt(i);
    let end = i;
    while (end + 1 < questions.length && groupAt(end + 1) === group) end++;
    if (timed || ((group || !materialGroups.length) && end - i < 4)) {
      for (let start = i; start <= end; start += 4) {
        const last = Math.min(start + 3, end);
        for (let n = start; n <= last; n++) ranges.set(n, [start, last]);
      }
    }
    i = end + 1;
  }
  if (questions.length <= 4) {
    for (let i = 0; i < questions.length; i++) ranges.set(i, [0, questions.length - 1]);
  }
  function startAt(i) {
    if (ranges.has(i)) return ranges.get(i)[0];
    const mode = modeAt(i);
    const group = mode && groupAt(i);
    if (!group) return i;
    const from = questions.findIndex((_,n) => numberAt(n) === Number(group.dataset.first));
    if (from < 0) return i;
    return mode === 'letter' ? from : i - ((i - from) % wordBatch());
  }
  function endAt(i) {
    if (ranges.has(i)) return ranges.get(i)[1];
    const mode = modeAt(i);
    if (mode) {
      const start = startAt(i);
      const step = mode === 'letter' ? questions.length : wordBatch();
      const group = groupAt(i);
      let end = start;
      while (end + 1 < start + step && end + 1 < questions.length && groupAt(end + 1) === group && modeAt(end + 1) === mode) end++;
      return end;
    }
    const nextIndex = i + 1;
    if (!canPair() || nextIndex >= questions.length || groupAt(i) !== groupAt(nextIndex) ||
        questions[i].dataset.kind === 'written' || questions[nextIndex].dataset.kind === 'written') return i;
    return nextIndex;
  }
  const sections = [];
  const numberButtons = [];
  function chooseQuestion(i) {
    if (!wide.matches && numGrid) numGrid.closest('details').open = false;
    show(i,true,true);
  }
  for (const [i] of questions.entries()) {
    if (!numGrid) {
      jump.add(new Option(labelAt(i), i));
      continue;
    }
    const title = categoryAt(i);
    let section = sections.at(-1);
    if (section?.title !== title) {
      const options = document.createElement('optgroup');
      options.label = title;
      jump.append(options);
      const region = document.createElement('section');
      const heading = document.createElement('h3');
      heading.textContent = title;
      const grid = document.createElement('div');
      grid.className = 'exam-number-grid';
      region.append(heading,grid);
      numGrid.append(region);
      section = {title,options,grid,start:i};
      sections.push(section);
    }
    section.options.append(new Option(labelAt(i), i));
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = sectionSheet ? labelAt(i) : (questions[i].dataset.answerLabel || printedAt(i));
    button.addEventListener('click',() => chooseQuestion(i));
    section.grid.append(button);
    numberButtons.push(button);
  }
  if (sectionJumps && sections.length>1) {
    sectionJumps.hidden = false;
    for (const section of sections) {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = section.title;
      button.addEventListener('click',()=>chooseQuestion(section.start));
      sectionJumps.append(button);
      section.button = button;
    }
  }
  if (numGrid && !wide.matches) numGrid.closest('details').open = false;

  function updateProgress() {
    const values = questions.map(value);
    const done = values.map((v,i) => finished(questions[i],v));
    const answered = done.filter(Boolean).length;
    form.dataset.answered = String(answered);
    const caption = '已答 ' + answered + ' / ' + questions.length + (sectionSheet ? ' 部分' : ' 题');
    if (count.textContent !== caption) count.textContent = caption;
    progress.value = answered;
    dirty = values.some((v, i) => v !== initial[i]);
    for (const [i, option] of Array.from(jump.options).entries()) {
      const label = labelAt(i) + (en ? (done[i] ? ' · Answered' : ' · Unanswered') : (done[i] ? ' · 已答' : ' · 未答'));
      if (option.text !== label) option.text = label;
      if (numberButtons[i]) {
        numberButtons[i].dataset.answered = String(done[i]);
        const prefix = printedCounts.get(printedAt(i))>1 && !questions[i].dataset.answerLabel ?
          (groupAt(i)?.dataset.groupTitle || categoryAt(i)) : '';
        numberButtons[i].setAttribute('aria-label',prefix ? prefix + ' · ' + label : label);
      }
    }
  }

  function show(i, focus = true, scrollAnswer = false) {
    index = i;
    const start = startAt(i);
    const end = endAt(i);
    questions.forEach((q, n) => { q.hidden = n < start || n > end; });
    const grouped = start !== end;
    answerQuestions.dataset.grouped = String(grouped);
    answerQuestions.dataset.mode = modeAt(i) || '';
    const number = numberAt(i);
    let changedMaterial = false;
    for (const group of materialGroups) {
      const shown = number >= Number(group.dataset.first) && number <= Number(group.dataset.last);
      if (group.hidden === shown) changedMaterial = true;
      group.hidden = !shown;
    }
    const activeGroup = groupAt(i);
    updateListening(activeGroup);
    for (const bank of optionBanks) bank.hidden = bank.dataset.optionBank !== activeGroup?.dataset.first;
    for (const button of passageButtons) {
      button.setAttribute('aria-pressed',String(button.dataset.passageStart === activeGroup?.dataset.first));
    }
    const activeBlank = materialBlanks.find(blank => Number(blank.dataset.examBlank) === number);
    for (const blank of materialBlanks) {
      const n = Number(blank.dataset.examBlank);
      blank.classList.toggle('is-current', n >= numberAt(start) && n <= numberAt(end));
    }
    if (changedMaterial) material.querySelector('.material-body').scrollTop = 0;
    jump.value = String(i);
    for (const [n,button] of numberButtons.entries()) {
      if (n===i) button.setAttribute('aria-current','step');
      else button.removeAttribute('aria-current');
    }
    for (const [n,section] of sections.entries()) {
      section.button?.setAttribute('aria-pressed',String(i>=section.start && i<(sections[n+1]?.start ?? questions.length)));
    }
    announceQuestion(number);
    previous.hidden = start === 0;
    const step = neighbor => {
      if (sectionSheet) return '部分';
      if (activeGroup && ranges.has(i) && neighbor >= 0 && neighbor < questions.length && groupAt(neighbor) !== activeGroup) {
        return passageButtons.length ? '篇' : '部分';
      }
      return grouped || canPair() || modeAt(i) ? '组' : '题';
    };
    const stepEn = step => ({'篇':'passage','部分':'section','组':'set','题':'question'})[step];
    previous.textContent = en ? 'Previous ' + stepEn(step(start - 1)) : '上一' + step(start - 1);
    next.textContent = en ? 'Next ' + stepEn(step(end + 1)) : '下一' + step(end + 1);
    const last = end === questions.length - 1;
    next.hidden = last;
    finish.hidden = !timed && !last;
    if (share) share.hidden = !last;
    if (focus) {
      if (scrollAnswer && !wide.matches) {
        questions[i].querySelector('.exam-inline-input,legend').focus({preventScroll:true});
        form.scrollIntoView({block:'start'});
      } else if (modeAt(i)) questions[i].querySelector('.exam-inline-input').focus();
      else if (materialGroups.length && wide.matches && material.open) {
        questions[i].querySelector('legend').focus({preventScroll:true});
        if (activeBlank) activeBlank.scrollIntoView({block:'nearest'});
        else if (changedMaterial) material.scrollIntoView({block:'start'});
      } else questions[i].querySelector('legend').focus();
    }
  }

  function updateListening(group) {
    if (!listeningPlayers) return;
    const section = group?.dataset.listeningSection;
    listeningPlayers.hidden = !section;
    let usesFull = false;
    for (const panel of tracks) {
      const active = panel.dataset.listeningPlayer === section;
      panel.hidden = !active;
      if (active) usesFull = panel.hasAttribute('data-use-full-audio');
      else panel.querySelector('audio')?.pause();
    }
    if (fullTrack) {
      fullTrack.hidden = !usesFull;
      if (!usesFull) fullTrack.querySelector('audio')?.pause();
    }
    for (const button of listeningButtons) button.setAttribute('aria-pressed',String(button.dataset.listeningJump===section));
  }

  function announceQuestion(number) {
    if (form.dataset.currentQuestion===String(number)) return;
    form.dataset.currentQuestion = String(number);
    form.dispatchEvent(new CustomEvent('deyan-question-changed',{detail:number}));
  }

  function requireAnswer(i) {
    const question = questions[i];
    const input = followUps(question).find(item=>!item.value.trim()) || question.querySelector('input, textarea');
    const letters = input.dataset.letters;
    if (finished(question)) return true;
    if (i < startAt(index) || i > endAt(index)) show(i);
    input.setCustomValidity(letters ? '请填写 A–' + letters.at(-1) + ' 中的一个字母。' :
      input.type === 'radio' ? '请选择一个答案。' : '请先填写答案。');
    input.reportValidity();
    input.setCustomValidity('');
    return false;
  }

  function moveNext() {
    const end = endAt(index);
    if (!timed) for (let n = startAt(index); n <= end; n++) if (!requireAnswer(n)) return;
    if (end + 1 < questions.length) show(end + 1);
  }
  previous.addEventListener('click', () => {
    const prior = startAt(index) - 1;
    if (prior < 0) return;
    show(ranges.has(prior) ? ranges.get(prior)[0] : prior > 0 && endAt(prior - 1) === prior ? prior - 1 : startAt(prior));
  });
  next.addEventListener('click',moveNext);
  jump.addEventListener('change', () => show(Number(jump.value)));
  for (const button of passageButtons) {
    button.addEventListener('click', () => {
      const first = questions.findIndex((_,n) => numberAt(n) === Number(button.dataset.passageStart));
      if (first < 0) return;
      show(first,false);
      if (wide.matches && passagePicker.getBoundingClientRect().top < 60) passagePicker.scrollIntoView({block:'start'});
    });
  }
  for (const button of listeningButtons) {
    button.addEventListener('click',() => {
      const group = materialGroups.find(item => item.dataset.listeningSection===button.dataset.listeningJump);
      if (!group) return;
      const first = questions.findIndex((_,n) => numberAt(n)===Number(group.dataset.first));
      if (first >= 0) show(first,false);
    });
  }
  form.addEventListener('input', event => {
    if (event.target.dataset.letters && !event.isComposing) event.target.value = event.target.value.toUpperCase();
    updateProgress();
  });
  form.addEventListener('focusin',event => {
    const fieldset = event.target.closest('[data-question]');
    if (!fieldset) return;
    const targetIndex = questions.indexOf(fieldset);
    if (questions.length <= 4 && groupAt(index) !== groupAt(targetIndex)) show(targetIndex,false);
    else announceQuestion(numberAt(targetIndex));
  });
  form.addEventListener('submit', event => {
    if (timed) return;
    if (event.submitter?.name !== 'save') {
      if (endAt(index) < questions.length - 1) {
        event.preventDefault();
        moveNext();
        return;
      }
      for (let i = 0; i < questions.length; i++) {
        if (!requireAnswer(i)) { event.preventDefault(); return; }
      }
    }
    dirty = false;
  });
  window.addEventListener('beforeunload', event => {
    if (!timed && dirty) { event.preventDefault(); event.returnValue = ''; }
  });
  window.addEventListener('pageshow', () => { updateProgress(); });
  const layout = () => {
    answerSide?.toggleAttribute('data-fits',answerSide.offsetHeight + 92 <= window.innerHeight);
  };
  if (answerSide && window.ResizeObserver) new ResizeObserver(layout).observe(answerSide);
  window.addEventListener('resize',layout);
  wide.addEventListener('change',() => show(index,false));
  form.noValidate = true;
  form.querySelector('[data-step-tools]').hidden = false;
  if (passagePicker) passagePicker.hidden = false;
  if (listeningPlayers) listeningPlayers.querySelector('[data-listening-picker]').hidden = false;
  updateProgress();
  show(index, false);
  layout();
})();
