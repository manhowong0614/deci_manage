// Run against tests/browser/deyan_server.py. Set DEYAN_SAMPLE_PATH to also check a standard 2025 DOCX.
const assert = require('node:assert/strict');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || '../../.tools/browser/node_modules/playwright');
const base = process.env.DEYAN_BROWSER_BASE || 'http://127.0.0.1:9010';

function silentMp3(name,frames) {
  const frame = Buffer.alloc(417);
  Buffer.from([0xff,0xfb,0x90,0x64]).copy(frame);
  return {name,mimeType:'audio/mpeg',buffer:Buffer.concat(Array(frames).fill(frame))};
}

async function publishForm(page, right, label) {
  await page.locator('[name=rights]').selectOption(right);
  await page.locator('[name=source]').fill('隔离浏览器测试');
  await page.locator('[name=rights_evidence]').fill('隔离测试授权凭证 LOCAL-123');
  await page.locator('[name=rights_reviewed]').check();
  await page.getByRole('button',{name:label}).click();
}

async function main() {
  const browser = await chromium.launch({headless:true,executablePath:process.env.BROWSER_EXECUTABLE || 'C:/Program Files/Google/Chrome/Application/chrome.exe'});
  try {
    const context = await browser.newContext({viewport:{width:1800,height:1000}});
    assert.equal((await (await context.request.get(base+'/_test/identity')).json()).mode,'deyan-isolated-browser-test');
    const admin = await context.newPage();
    const student = await context.newPage();
    const errors = [];
    for (const page of [admin,student]) page.on('pageerror',error=>errors.push(error.message));
    await admin.goto(base+'/admin/');
    await admin.locator('[name=email]').fill('ops@browser.test');
    await admin.locator('[name=password]').fill('isolated-browser-test');
    await admin.getByRole('button',{name:'登录管理后台'}).click();
    await admin.getByRole('heading',{name:'运营工作台'}).waitFor();

    await admin.goto(base+'/admin/banks?stage=junior&section=specials');
    await admin.getByRole('link',{name:'导入词汇'}).click();
    await admin.locator('[name=paper]').setInputFiles({name:'测试词汇.txt',mimeType:'text/plain',buffer:Buffer.from('abandon — 放弃\nadapt — 适应')});
    await admin.getByRole('button',{name:'识别并预览'}).click();
    await admin.getByText(/识别成功.*2 个词条/).waitFor();
    await publishForm(admin,'original','发布词汇');
    await admin.waitForURL(/type=/);
    await admin.getByText('测试词汇',{exact:true}).waitFor();

    await student.goto(base+'/register');
    await student.getByRole('textbox',{name:'学习昵称'}).fill('词汇测试学生');
    await student.locator('input[name=audience][value=student]').check();
    await student.locator('[name=identifier]').fill('docs'+Date.now()+'@browser.test');
    await student.locator('[name=password]').fill('isolated-learner-test');
    await student.locator('#main button[type=submit]').click();
    await student.waitForURL(/\/learn/);
    await student.goto(base+'/learn/banks/specials?stage=junior&type='+encodeURIComponent('词汇'));
    const vocab = await student.locator('.pack-open').filter({hasText:'测试词汇'}).getAttribute('href');
    await student.goto(base+vocab);
    await student.getByText('放弃',{exact:true}).waitFor();
    await student.getByRole('link',{name:'开始自测'}).click();
    await student.getByText('1. 写出 abandon 的释义。',{exact:true}).waitFor();
    assert.equal(await student.getByText('放弃',{exact:true}).count(),0);

    if (process.env.DEYAN_SAMPLE_PDF_PATH) {
      await admin.goto(base+'/admin/banks/import-exam');
      await admin.locator('[name=paper]').setInputFiles(process.env.DEYAN_SAMPLE_PDF_PATH);
      await admin.locator('[name=title]').fill('PDF 模拟训练测试');
      await admin.getByRole('button',{name:'识别并预览'}).click();
      await admin.getByRole('heading',{name:'PDF 模拟训练测试'}).waitFor();
      await publishForm(admin,'open','发布整卷到真题模拟库');
      await admin.waitForURL(/\/admin\/banks\/\d+$/);
      await student.goto(base+'/learn/banks/papers?stage=senior');
      assert.equal(await student.getByRole('link',{name:'真题原卷',exact:true}).count(),0);
      await student.getByRole('link',{name:'PDF 模拟训练测试'}).click();
      await student.getByRole('link',{name:'开始作答'}).click();
      await student.locator('.training-paper-frame').waitFor();
      assert.equal(await student.locator('[data-answer-label="阅读理解"]').count(),1);
      await student.locator('[data-paper-answer-sheet] textarea:visible').fill('1. A\n2. B');
      student.once('dialog', dialog=>dialog.accept());
      await student.getByRole('button',{name:'交卷',exact:true}).first().click();
      await student.getByRole('heading',{name:'限时答卷已提交'}).waitFor();
      await student.getByText('1. A 2. B',{exact:true}).waitFor();
    }

    if (process.env.DEYAN_SAMPLE_PATH) {
      await admin.goto(base+'/admin/banks/import-exam');
      await admin.locator('[name=paper]').setInputFiles(process.env.DEYAN_SAMPLE_PATH);
      await admin.getByRole('button',{name:'识别并预览'}).click();
      await admin.getByText(/共 67 题，已拆出 7 个专项/).waitFor();
      const wholeId = admin.url().split('/').at(-1);
      await publishForm(admin,'open','发布到题型专项库');
      await admin.getByText('题型专项 · 已发布',{exact:true}).waitFor();
      await admin.getByRole('button',{name:'发布整卷到真题模拟库'}).click();
      await admin.waitForURL(/section=papers/);
      const catalog = base+'/learn/banks/specials?stage=senior&q=2025&type=';
      await admin.goto(base+'/admin/banks?stage=senior&section=specials');
      assert.equal(await admin.getByRole('button',{name:'筛选',exact:true}).count(),0);
      await admin.locator('select[name=type]').selectOption('听力');
      await admin.waitForURL(url=>url.searchParams.get('type')==='听力');
      await admin.getByRole('searchbox',{name:'资料名称'}).fill('2025');
      await admin.waitForURL(url=>url.searchParams.get('q')==='2025');
      await admin.getByText('共 1 项',{exact:true}).waitFor();
      await student.goto(catalog+encodeURIComponent('听力'));
      await student.locator('.pack-open').filter({hasText:'2025'}).first().click();
      await student.getByRole('link',{name:'开始作答'}).click();
      const listeningUrl = student.url();
      await student.locator('[data-listening-player="1"]').getByText('本节暂无录音。',{exact:true}).waitFor();
      await admin.goto(base+'/admin/banks/'+wholeId+'?audio=1#listening-audio');
      await admin.locator('input[name=audio1]').setInputFiles(silentMp3('part1.mp3',90));
      await admin.locator('input[name=audio2]').setInputFiles(silentMp3('part2.mp3',170));
      await admin.locator('[name=audio_evidence]').fill('隔离测试授权凭证 LISTEN-123');
      await admin.locator('[name=rights_reviewed]').check();
      await admin.getByRole('button',{name:'保存分节音频'}).click();
      await admin.getByText(/分节听力音频已更新/).waitFor();
      await admin.getByRole('link',{name:'维护标准答案'}).click();
      await admin.getByText('客观题已录 0 / 65 道',{exact:false}).waitFor();
      await admin.locator('[name=key_1]').selectOption('A');
      await admin.getByRole('button',{name:'保存并同步答案'}).click();
      await admin.getByText('客观题已录 1 / 65 道',{exact:false}).waitFor();
      await student.goto(listeningUrl);
      const firstPlayer = student.locator('[data-listening-player="1"] audio');
      const secondPlayer = student.locator('[data-listening-player="2"] audio');
      const duration = audio=>audio.evaluate(el=>new Promise((resolve,reject)=>{
        if (el.readyState>=1) { resolve(el.duration); return; }
        el.addEventListener('loadedmetadata',()=>resolve(el.duration),{once:true});
        el.addEventListener('error',()=>reject(new Error(el.error?.message)),{once:true});
        el.load();
      }));
      await firstPlayer.waitFor();
      const original = student.locator('[data-exam-group]:not([hidden]) .exam-word-paragraph').first();
      const listeningLineHeight = await original.evaluate(e=>parseFloat(getComputedStyle(e).lineHeight));
      const firstLength = await duration(firstPlayer);
      assert.ok(firstLength>2 && firstLength<3,firstLength);
      await student.getByRole('button',{name:'第二节',exact:true}).click();
      assert.equal(await firstPlayer.isVisible(),false);
      await secondPlayer.waitFor();
      const secondLength = await duration(secondPlayer);
      assert.ok(secondLength>4 && secondLength<5,secondLength);
      assert.equal(await student.locator('[data-question]:not([hidden])').first().getAttribute('data-number'),'6');

      await student.goto(catalog+encodeURIComponent('阅读'));
      await student.locator('.pack-open').filter({hasText:'2025'}).first().click();
      await student.getByRole('link',{name:'开始作答'}).click();
      const active = student.locator('[data-question]:not([hidden])');
      await active.nth(1).waitFor();
      assert.ok((await active.nth(1).boundingBox()).y > (await active.first().boundingBox()).y);
      await active.first().locator('input').first().check();
      const passages = student.locator('[data-passage-start]');
      await passages.nth(1).click();
      assert.equal(await active.first().getAttribute('data-number'),'24');
      await passages.first().click();
      assert.equal(await active.first().getAttribute('data-number'),'21');
      assert.equal(await active.first().locator('input').first().isChecked(),true);
      await student.locator('#exercise-notes summary').getByText('私人笔记').waitFor();
      await student.locator('#exercise-notes summary').click();
      await student.getByRole('button',{name:'记当前题'}).click();
      await student.locator('[data-note-sharing]').waitFor();
      assert.equal(await student.locator('[data-note-scope]').inputValue(),'21');
      assert.ok(await student.getByRole('button',{name:'正在记这题'}).isDisabled());
      await student.locator('[data-note-editor]').fill('先定位本题的数字与交通类型。');
      await student.getByRole('checkbox',{name:'向同题学习者公开笔记'}).check();
      await student.getByText('已公开至本题',{exact:true}).waitFor();
      const peer = await browser.newPage({viewport:{width:1440,height:900}});
      await peer.goto(base+'/register');
      await peer.getByRole('textbox',{name:'学习昵称'}).fill('同题笔记读者');
      await peer.locator('input[name=audience][value=student]').check();
      await peer.locator('[name=identifier]').fill('peer'+Date.now()+'@browser.test');
      await peer.locator('[name=password]').fill('isolated-learner-test');
      await peer.locator('#main button[type=submit]').click();
      await peer.waitForURL(/\/learn/);
      const sameQuestion = await peer.request.get(base+'/learn/courses/'+wholeId+'/notes/21');
      assert.equal((await sameQuestion.json()).peers[0].name,'词汇测试学生');
      await peer.goto(student.url());
      await peer.locator('#exercise-notes summary').click();
      await peer.locator('[data-note-scope]').selectOption('21');
      await peer.getByText('先定位本题的数字与交通类型。',{exact:true}).waitFor();
      await peer.locator('[data-note-scope]').selectOption('22');
      await peer.getByText('这道题还没有公开笔记。',{exact:true}).waitFor();
      await peer.close();
      const textStyle = await student.locator('[data-exam-group]:not([hidden]) .exam-word-paragraph').evaluateAll(elements=>
        elements.filter(e=>e.innerText.length>90).map(e=>[getComputedStyle(e).fontSize,getComputedStyle(e).lineHeight])
      );
      assert.ok(textStyle.length>0);
      assert.ok(textStyle.every(([font,line])=>parseFloat(font)>=18 && parseFloat(line)>=32),JSON.stringify(textStyle));
      assert.ok(listeningLineHeight<parseFloat(textStyle[0][1]));
      const separator = await student.locator('#exam-material summary').evaluate(e=>getComputedStyle(e).borderBottomWidth);
      assert.equal(separator,'0px');
      const arrow = await student.locator('[data-jump]').evaluate(e=>{
        const css=getComputedStyle(e);
        return [css.appearance,css.backgroundPosition,css.paddingRight];
      });
      assert.deepEqual(arrow,['none','calc(100% - 11px) 50%','32px']);
      await student.goto(catalog+encodeURIComponent('语法'));
      assert.equal(await student.locator('.library-main').evaluate(e=>getComputedStyle(e).backgroundColor),'rgb(255, 255, 255)');
      assert.equal(await student.locator('.pack-open').first().evaluate(e=>getComputedStyle(e).borderTopWidth),'0px');
      await student.locator('.pack-open').filter({hasText:'2025'}).first().click();
      await student.getByRole('link',{name:'开始作答'}).click();
      const grammar = student.locator('[data-inline-answer="word"]:not([hidden])');
      await grammar.nth(9).waitFor();
      assert.equal(await grammar.count(),10);
      assert.equal(await grammar.locator('.exam-inline-context input').count(),10);
      assert.equal(await grammar.first().locator('.exam-inline-context').innerText(),'');
      const numberRect = await grammar.first().locator('.exam-inline-number').boundingBox();
      const lineRect = await grammar.first().locator('.exam-inline-context').boundingBox();
      assert.ok(Math.abs(numberRect.y - lineRect.y)<12);
      const activeBlank = student.locator('.exam-blank.is-current').first();
      assert.equal(await activeBlank.innerText(),'56');
      assert.deepEqual(await activeBlank.evaluate(e=>[getComputedStyle(e).textAlign,getComputedStyle(e).textIndent]),['center','0px']);
      assert.deepEqual(await activeBlank.evaluate(e=>[getComputedStyle(e).boxShadow,getComputedStyle(e).borderBottomWidth]),['none','1px']);
      const grammarUrl = student.url();
      assert.deepEqual(await grammar.locator('input').first().evaluate(e=>{
        const css=getComputedStyle(e);
        return [css.backgroundColor,css.borderTopWidth,css.borderBottomWidth,css.borderRadius];
      }),['rgba(0, 0, 0, 0)','0px','1px','0px']);
      await grammar.locator('input').first().fill('which');
      await student.locator('#exercise-notes summary').click();
      const editor = student.locator('[data-note-editor]');
      assert.equal(await editor.locator('..').locator('[data-note-tools]').count(),1);
      await editor.fill('圈出从句的定位依据');
      await editor.press('Control+a');
      await student.getByRole('button',{name:'加粗',exact:true}).click();
      await editor.locator('b,strong').getByText('圈出从句的定位依据',{exact:true}).waitFor();
      await editor.press('Control+a');
      await student.getByRole('combobox',{name:'字体',exact:true}).selectOption('Arial');
      await editor.press('Control+a');
      await student.getByRole('combobox',{name:'字色',exact:true}).selectOption('#155ab6');
      await editor.press('Control+a');
      await student.getByRole('combobox',{name:'字号',exact:true}).selectOption('4');
      await student.getByRole('button',{name:'保存笔记'}).click();
      await student.locator('[data-note-status]').getByText('已保存',{exact:true}).waitFor();
      await student.getByRole('button',{name:'保存草稿，稍后继续'}).click();
      await student.waitForURL(/\/learn\/mine/);
      await student.goto(grammarUrl);
      await student.locator('[data-draft-restored]').waitFor();
      assert.equal(await grammar.locator('input').first().inputValue(),'which');
      await student.locator('#exercise-notes summary').click();
      await editor.locator('b,strong').getByText('圈出从句的定位依据',{exact:true}).waitFor();
      const noteStyles = await editor.getByText('圈出从句的定位依据',{exact:true}).evaluate(el=>{
        const s=getComputedStyle(el);
        return [s.fontFamily,s.color,s.fontSize];
      });
      assert.deepEqual(noteStyles,['Arial','rgb(21, 90, 182)','18px']);
      await student.locator('[data-draft-restored]').waitFor({state:'hidden'});

      await student.goto(catalog+encodeURIComponent('段落匹配'));
      await student.locator('.pack-open').filter({hasText:'2025'}).first().click();
      await student.getByRole('link',{name:'开始作答'}).click();
      const gaps = student.locator('[data-inline-answer="letter"]:not([hidden])');
      await gaps.nth(4).waitFor();
      assert.equal(await gaps.count(),5);
      assert.equal(await student.locator('.exam-reference-shared li').count(),7);
      assert.equal(await student.getByText('备选句',{exact:true}).count(),0);
      assert.equal(await gaps.locator('input[type="radio"]').count(),0);
      assert.equal(await student.locator('[data-next]').isVisible(),false);
      await gaps.locator('input').first().fill('a');
      assert.equal(await gaps.locator('input').first().inputValue(),'A');
      await student.setViewportSize({width:390,height:850});
      assert.equal(await gaps.count(),5);
      assert.equal(await student.evaluate(()=>document.documentElement.scrollWidth),390);
      await student.getByRole('button',{name:'保存草稿，稍后继续'}).click();
      await student.waitForURL(/\/learn\/mine/);
      await student.setViewportSize({width:1800,height:1000});

      await student.goto(catalog+encodeURIComponent('完形填空'));
      await student.locator('.pack-open').filter({hasText:'2025'}).first().click();
      await student.getByRole('link',{name:'开始作答'}).click();
      await student.locator('.exercise-material [data-exam-blank="41"]').waitFor();
      assert.equal(await student.locator('.exercise-material .exam-reference-questions').count(),0);
      await student.locator('[data-question]:not([hidden]) input[type="radio"]').first().waitFor();

      await student.goto(catalog+encodeURIComponent('写作'));
      await student.locator('.pack-open').filter({hasText:'2025'})
        .filter({has:student.locator('.study-sr',{hasText:'应用文'})}).first().click();
      const prompt = await student.locator('.writing-outline .exam-passage').innerText();
      assert.match(prompt,/你的选择/);
      assert.match(prompt,/说明理由/);
      assert.doesNotMatch(prompt,/第四部分|第一节|注意\s*[:：]|Dear Jenny|Yours,/);
      await student.getByRole('link',{name:'开始作答',exact:true}).waitFor();
      assert.equal(await student.getByRole('link',{name:'开始应用文作答'}).count(),0);
      assert.ok((await student.locator('.writing-outline').boundingBox()).width>1050);

      await student.goto(catalog+encodeURIComponent('写作'));
      await student.locator('.pack-open').filter({hasText:'2025'})
        .filter({has:student.locator('.study-sr',{hasText:'读后续写'})}).first().click();
      const excerpt = await student.locator('.continuation-outline p').innerText();
      assert.ok(excerpt.length>300);
      await student.getByRole('link',{name:'开始作答',exact:true}).click();
      await student.locator('.continuation-part strong').first().getByText('I realized it was me who was at fault.',{exact:true}).waitFor();
      await student.locator('.continuation-part strong').last().getByText(/I arrived at my brother/).waitFor();
      await student.getByRole('textbox',{name:'第 1 段续写'}).fill('I took a deep breath and called him.');
      await student.getByRole('textbox',{name:'第 2 段续写'}).fill('He smiled and invited me in.');
      await student.getByRole('button',{name:'交卷看结果'}).click();
      await student.getByRole('heading',{name:'AI 写作评阅'}).waitFor();
      await student.getByText(/AI 写作评阅尚未启用/).waitFor();

      if (process.env.DEYAN_CHECK_TIMED_EXAM) {
        await admin.goto(base+'/admin/banks/'+wholeId+'/answer-key');
        await admin.locator('select[name^="key_"]').evaluateAll(list=>list.forEach(select=>{select.value='A';}));
        await admin.locator('input[name^="key_"]').evaluateAll(list=>list.forEach(input=>{input.value='test';}));
        await admin.getByRole('button',{name:'保存并同步答案'}).click();
        await admin.getByText('客观题已录 65 / 65 道',{exact:false}).waitFor();
        await student.goto(base+'/learn/banks/items/'+wholeId);
        await student.getByRole('link',{name:'本卷排行榜',exact:true}).waitFor();
        await student.getByRole('link',{name:'本卷排行榜',exact:true}).click();
        const dialog = student.getByRole('dialog',{name:/2025年高考英语试卷/});
        await dialog.getByText('暂无排名',{exact:true}).waitFor();
        assert.equal(await dialog.locator('.exam-board-panel').innerText(),'暂无排名');
        const close = dialog.getByRole('button',{name:'关闭排行榜'});
        assert.equal(await close.locator('svg').count(),1);
        await close.click();
        await dialog.waitFor({state:'hidden'});
        await student.getByRole('link',{name:'开始作答'}).click();
        await student.locator('[data-exam-clock]').waitFor();
        const examUrl = student.url();
        assert.match(examUrl,/\/exam\//);
        assert.equal(await student.locator('.study-rail').isVisible(),false);
        if (await student.evaluate(()=>document.fullscreenEnabled)) {
          await student.waitForFunction(()=>document.fullscreenElement===document.documentElement);
        }
        await student.getByRole('button',{name:'第 67 题 · 未答',exact:true}).click();
        await student.getByRole('textbox',{name:'第 2 段续写'}).fill('He welcomed me in.');
        await student.getByRole('button',{name:'退出全屏'}).click();
        await student.locator('.study-rail').waitFor();
        assert.equal(student.url(),examUrl);
        assert.equal(await student.getByRole('textbox',{name:'第 2 段续写'}).inputValue(),'He welcomed me in.');
        await student.getByRole('button',{name:'进入全屏'}).click();
        assert.equal(await student.locator('.study-rail').isVisible(),false);
        await student.getByRole('button',{name:'第 1 题 · 未答',exact:true}).click();
        await student.locator('[data-question][data-number="1"] input').first().check();
        await student.getByText('答案已保存 · 可任选题号',{exact:true}).waitFor();
        await student.getByRole('button',{name:'下一组',exact:true}).click();
        assert.equal(await student.locator('[data-question]:not([hidden])').first().getAttribute('data-number'),'5');
        await student.goto(examUrl);
        await student.getByRole('button',{name:'第 1 题 · 已答',exact:true}).waitFor();
        await student.getByRole('heading',{name:'时间到，已自动交卷'}).waitFor({timeout:20000});
        await student.getByText('客观题得分 1.5 / 110 分',{exact:true}).waitFor();
        const resultUrl = student.url();
        await student.getByRole('link',{name:'查看我的排名'}).click();
        await dialog.getByText('暂无排名',{exact:true}).waitFor();
        assert.equal(student.url(),resultUrl);
        await student.keyboard.press('Escape');
        await dialog.waitFor({state:'hidden'});
        await student.getByRole('link',{name:'重练整份'}).click();
        await student.getByRole('checkbox',{name:/在本卷排行榜显示/}).check();
        await student.getByRole('button',{name:'开始计时'}).click();
        await student.locator('[data-question][data-number="1"] input').first().check();
        student.once('dialog',confirmation=>confirmation.accept());
        await student.getByRole('button',{name:'交卷',exact:true}).click();
        await student.getByText('最终得分 1.5 / 150 分',{exact:true}).waitFor();
        await student.getByRole('link',{name:'查看我的排名'}).click();
        await dialog.getByText('第 1 名',{exact:true}).waitFor();
        await dialog.getByRole('img',{name:'第 1 名皇冠'}).waitFor();
        await dialog.getByRole('columnheader',{name:'最终分'}).waitFor();
      }
    }
    assert.deepEqual(errors,[]);
    console.log('Document upload and learner exercise checks passed.');
  } finally { await browser.close(); }
}
main().catch(error=>{ console.error(error);process.exitCode=1; });
