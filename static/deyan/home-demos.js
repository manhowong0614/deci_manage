(() => {
  const t = (zh, en) => document.documentElement.lang === 'en' ? en : zh;
  const vocabulary = [
    {label:t("单词","Word"), cue:t("信心","Being sure of yourself"), answer:'confidence', tip:t("confidence · n. 信心","confidence · noun · belief in your own ability"), accept:['confidence']},
    {label:t("搭配","Phrase"), cue:t("建立信心","Become more sure of yourself"), answer:'build confidence', tip:t("build confidence：建立信心","build confidence: become more confident"),
      accept:['build confidence', 'develop confidence']},
    {label:t("整句","Sentence"), cue:t("经常练习有助于建立信心。","Practicing regularly can make you more confident."), answer:'Regular practice helps build confidence.',
      tip:t("Regular practice 作主语，谓语用 helps。其他合理答案可自行对照。","Regular practice is singular, so it takes helps. Other phrasings may also work."),
      accept:['regular practice helps build confidence', 'regular practice helps develop confidence',
        'regular practice helps to build confidence', 'regular practice helps to develop confidence']},
  ];
  const entries = vocabulary.map(() => ({input:'', matched:null}));
  let level = 0, revision = 'agreement', showRevision = true;
  const escape = value => value.replace(/[&<>"']/g, char => ({
    '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;',
  })[char]);
  const brand = document.querySelector('.club-sample-section .hp-window-brand .deyan-symbol')?.outerHTML || '';
  const windowMarkup = (title, content) => `<div class="hp-window">
    <div class="hp-window-bar"><span class="hp-window-brand">${brand}</span><strong>${title}</strong><span>${t("体验示例","Demo")}</span></div>
    ${content}</div>`;

  function wordDemo() {
    const word = vocabulary[level], {input, matched} = entries[level];
    return windowMarkup(t("词语练场","Vocabulary"), `<div class="hp-word-demo">
      <div class="hp-levels" role="group" aria-label="${t("切换单词训练层级","Choose a vocabulary level")}">
        ${vocabulary.map(({label}, i) => `<button type="button" data-demo-level="${i}" aria-pressed="${level === i}">${label}</button>`).join('')}
      </div>
      <p class="hp-word-context">${t("同一个意思，试着一步步表达。","Express the same idea one step at a time.")}</p><h3>${word.cue}</h3>
      <form data-word-example>
        <label><span class="sr-only">${t("输入英文表达","Type your answer in English")}</span><input aria-label="${t("输入英文表达","Type your answer in English")}" name="answer" value="${escape(input)}" placeholder="${t("试着输入英文…","Type in English…")}" autocomplete="off" spellcheck="false" autocapitalize="off" required></label>
        <button class="btn primary" type="submit">${t("核对","Check")}</button>
      </form>
      <div class="hp-word-feedback" role="status">${matched === null ? t("输入后按 Enter 核对，也可以直接查看参考。","Press Enter to check, or view the suggested answer.") : `
        <strong>${matched ? t("与本例收录的表达一致。","This matches a suggested answer.") : t("先对照参考，看看哪里可以调整。","Compare your answer with the example.")}</strong>
        <p lang="en">${word.answer}</p><span>${word.tip}</span>`}</div>
      <button type="button" class="hp-text-button" data-demo-answer>${t("查看参考表达","View suggested answer")}</button>
    </div>`);
  }

  function writingDemo() {
    const agreement = revision === 'agreement';
    const mark = (phrase, active) => `<mark class="${active ? 'active' : ''}">${phrase}</mark>`;
    return windowMarkup(t("写译修改","Writing revision"), `<div class="hp-writing-demo">
      <div class="hp-writing-intro"><span>${t("翻译示例","Meaning to convey")}</span><p>${t("坚持练习有助于学生建立信心，并将所学知识用于实际生活。","Practicing regularly builds confidence and helps students use what they learn in real life.")}</p></div>
      <div class="hp-version-grid">
        <div><span>${t("原稿","Draft")}</span><p lang="en">Regular practice ${mark('help', agreement)} students build confidence and ${mark('use knowledge in real life', !agreement)}.</p></div>
        <div><span>${t("修改后","Revision")}</span>${showRevision ? `<p lang="en">Regular practice ${mark('helps', agreement)} students build confidence and ${mark('apply what they have learned to real life', !agreement)}.</p>` : `<p class="hp-hidden-version">${t("对照原稿，先想想哪些地方可以调整。","Read the draft and decide what you would change.")}</p>`}</div>
      </div>
      <div class="hp-writing-controls">
        <div class="hp-feedback-tabs" role="group" aria-label="${t("切换修改说明","Choose a revision note")}">
          <button type="button" data-demo-revision="agreement" aria-pressed="${agreement}">${t("主谓一致","Subject–verb agreement")}</button>
          <button type="button" data-demo-revision="expression" aria-pressed="${!agreement}">${t("表达更准确","More precise wording")}</button>
        </div>
        <button type="button" class="hp-text-button" data-demo-toggle>${showRevision ? t("隐藏修改稿","Hide revision") : t("显示修改稿","Show revision")}</button>
      </div>
      <div class="hp-writing-reason" role="status">
        <strong>${agreement ? t("practice 作主语，谓语用 helps。","Use helps with the singular subject practice.") : t("将“所学知识”表达得更具体。","Make “what they have learned” more specific.")}</strong>
        <p>${agreement ? t("这里的 practice 表示练习这一行为，按单数处理。","Practice is an activity here and is treated as singular.") : t("apply what they have learned 对应“运用已经学到的内容”，与中文意思衔接更准确。","Apply what they have learned is a more precise way to express using newly acquired knowledge.")}</p>
      </div>
      <p class="hp-demo-note">${t("固定反馈示例 · 未连接在线 AI 批改","Prepared feedback · no live AI grading")}</p>
    </div>`);
  }

  function refresh(id, markup, focusSelector) {
    const container = document.getElementById(id);
    if (!container) return;
    container.innerHTML = markup();
    if (focusSelector) container.querySelector(focusSelector)?.focus({preventScroll:true});
  }
  const refreshWords = selector => refresh('hp-word-demo', wordDemo, selector);
  const refreshWriting = selector => refresh('hp-writing-demo', writingDemo, selector);
  function initialize() {
    refreshWords();
    refreshWriting();
  }
  initialize();
  document.addEventListener('deyan:home-rendered', initialize);
  document.addEventListener('click', event => {
    const button = event.target.closest('.club-sample-section button');
    if (!button) return;
    const {homeDemo, demoLevel, demoRevision} = button.dataset;
    if (homeDemo) {
      const demo = button.closest('.club-sample-section');
      for (const tab of demo.querySelectorAll('[data-home-demo]')) tab.setAttribute('aria-pressed', String(tab === button));
      for (const panel of demo.querySelectorAll('[data-home-panel]')) panel.hidden = panel.dataset.homePanel !== homeDemo;
    } else if (demoLevel !== undefined) {
      level = Number(demoLevel);
      refreshWords(`[data-demo-level="${level}"]`);
    } else if (button.hasAttribute('data-demo-answer')) {
      entries[level].matched = false;
      refreshWords('[data-demo-answer]');
    } else if (demoRevision) {
      revision = demoRevision;
      refreshWriting(`[data-demo-revision="${revision}"]`);
    } else if (button.hasAttribute('data-demo-toggle')) {
      showRevision = !showRevision;
      refreshWriting('[data-demo-toggle]');
    }
  });
  document.addEventListener('input', event => {
    if (!event.target.matches('[data-word-example] [name=answer]')) return;
    entries[level].input = event.target.value;
    entries[level].matched = null;
    event.target.setCustomValidity('');
    document.querySelector('#hp-word-demo .hp-word-feedback').textContent = t("输入后按 Enter 核对，也可以直接查看参考。","Press Enter to check, or view the suggested answer.");
  });
  document.addEventListener('submit', event => {
    if (!event.target.matches('[data-word-example]')) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    const field = event.target.elements.answer;
    const guess = field.value.trim().toLowerCase().replace(/[.!?。！？]+$/, '').replace(/\s+/g, ' ');
    if (!guess) {
      field.setCustomValidity(t('请先输入英文表达。','Enter an English answer first.'));
      field.reportValidity();
      return;
    }
    entries[level].matched = vocabulary[level].accept.includes(guess);
    refreshWords('[name=answer]');
  }, true);
})();
