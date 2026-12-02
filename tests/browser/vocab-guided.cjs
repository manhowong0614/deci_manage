const assert = require('node:assert/strict');
const {chromium} = require('../../.tools/browser/node_modules/playwright');
const base = process.env.DEYAN_BROWSER_BASE || 'http://127.0.0.1:9010';
const lesson = '/learn/vocabulary/books/fixture-2026-hs-1/units/u1/lessons/l1';

(async () => {
  const browser = await chromium.launch({headless:true,executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe'});
  try {
    const page = await browser.newPage({viewport:{width:1366,height:820}});
    const errors = [];
    page.on('pageerror',error=>errors.push(error.message));
    assert.equal((await (await page.request.get(base+'/_test/identity')).json()).mode,'deyan-isolated-browser-test');
    await page.goto(base+'/register?section=courses/senior/specials');
    await page.locator('[name=nickname]').fill('Guided QA');
    await page.locator('[name=identifier]').fill('guided-qa-'+Date.now()+'@example.test');
    await page.locator('[name=password]').fill('Local-student-testing-123');
    await page.locator('#main button[type=submit]').click();
    await page.waitForURL('**/learn/banks/specials?stage=senior');

    await page.goto(base+lesson+'?mode=training');
    const pane = page.locator('[data-guided-vocab]');
    const answer = page.getByRole('textbox',{name:'输入单词'});
    const phase = pane.locator('[data-guide=phase]');
    await phase.filter({hasText:'认识新词'}).waitFor();
    assert.equal(await page.evaluate(()=>getComputedStyle(document.body).backgroundColor),'rgb(255, 255, 255)');
    assert.ok(await pane.evaluate(el=>el.getBoundingClientRect().width<=761));
    await page.getByRole('button',{name:'跟打一次'}).click();
    await phase.filter({hasText:'看词跟打'}).waitFor();
    assert.equal(await answer.evaluate(el=>el===document.activeElement),true);
    assert.equal(await answer.evaluate(el=>getComputedStyle(el).borderWidth),'0px');
    await answer.fill('colq');
    assert.equal(await pane.locator('[data-key=correct]').count(),3);
    assert.equal(await pane.locator('[data-key=wrong]').count(),1);
    await answer.fill('colour');
    await answer.press('Enter');
    await page.getByRole('heading',{name:'a few',exact:true}).waitFor();
    await page.getByRole('button',{name:'已认识，继续'}).click();
    await phase.filter({hasText:'看释义默写'}).waitFor();
    assert.ok(!(await pane.innerText()).includes('colour'));
    await answer.fill('colq');
    await answer.press('Enter');
    await pane.getByRole('status').filter({hasText:'第 4 个字符'}).waitFor();
    assert.equal(await answer.inputValue(),'colq');
    await page.reload();
    await phase.filter({hasText:'看释义默写'}).waitFor();
    await page.getByRole('button',{name:'给个提示'}).click();
    await pane.locator('[data-guide=hint-text]:visible').waitFor();
    await answer.fill('color');
    await answer.press('Enter');
    await phase.filter({hasText:'在句中填词'}).waitFor();
    await page.setViewportSize({width:390,height:844});
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    assert.equal(await pane.locator('[data-guide=context]:visible').innerText(),'Choose a .');
    await answer.fill('colour');
    await answer.press('Enter');
    await page.getByRole('heading',{name:'本轮完成'}).waitFor();
    await pane.getByText(/需再练 1 个/).waitFor();
    await pane.getByText(/下次复习/).waitFor();
    await pane.getByText('更多玩法',{exact:true}).click();
    await page.getByRole('link',{name:'错词挑战',exact:true}).click();
    const game = page.locator('[data-vocab-game]');
    await game.getByRole('heading',{name:'颜色',exact:true}).waitFor();
    const retry = game.getByRole('textbox');
    await retry.fill('color');
    await retry.press('Enter');
    await game.getByRole('button',{name:'继续',exact:true}).click();
    await game.getByText(/答对 1 \/ 1/).waitFor();

    await page.goto(base+lesson+'?mode=game&game=match');
    const match = game.locator('[data-game=match]');
    await match.getByRole('button',{name:'colour'}).click();
    await match.getByRole('button',{name:'一些'}).click();
    await game.getByRole('status').filter({hasText:'不匹配'}).waitFor();
    await match.getByRole('button',{name:'颜色'}).click();
    await match.getByRole('button',{name:'a few'}).click();
    await match.getByRole('button',{name:'一些'}).click();
    await game.getByRole('button',{name:'继续',exact:true}).click();
    await game.getByText(/配对成功 2 组 · 一次配对正确 1 组/).waitFor();

    await page.setViewportSize({width:1366,height:820});
    await page.goto(base+lesson+'?mode=game&game=meaning');
    const prompt = game.locator('[data-game=prompt]');
    await prompt.waitFor();
    const meanings = {'colour':'颜色','a few':'一些'};
    for (const turn of [1,2]) {
      const choice = game.locator('[data-game=options]').getByRole('button',{name:meanings[await prompt.innerText()],exact:true});
      const shortcut = await choice.locator('span').innerText();
      await page.keyboard.press(shortcut);
      await game.getByRole('status').filter({hasText:'正确'}).waitFor();
      await page.keyboard.press('Enter');
    }
    await game.getByText(/答对 2 \/ 2 · 最长连对 2/).waitFor();

    await page.addInitScript(()=>{
      Object.defineProperty(window,'speechSynthesis',{value:{cancel(){},speak(utterance){ window.__heard = utterance.text; }}});
    });
    await page.goto(base+lesson+'?mode=game&game=listen');
    assert.equal(await game.locator('[data-game=prompt]').isVisible(),false);
    await game.getByRole('button',{name:'播放发音'}).click();
    const heard = await page.evaluate(()=>window.__heard);
    assert.ok(heard in meanings);
    await game.locator('[data-game=options]').getByRole('button',{name:meanings[heard],exact:true}).click();
    await game.getByRole('status').filter({hasText:'正确'}).waitFor();

    await page.goto(base+lesson+'?mode=training');
    await pane.getByText(/需再练 1 个/).waitFor();
    await pane.getByText('更多玩法',{exact:true}).click();
    await page.getByRole('link',{name:'单词打字',exact:true}).click();
    await page.getByRole('link',{name:'跟打',exact:true}).waitFor();
    assert.equal(await page.locator('[data-phase]').count(),0);
    await page.getByRole('textbox',{name:'输入拼写'}).fill('colour');
    assert.equal(await page.getByRole('textbox',{name:'输入拼写'}).evaluate(el=>getComputedStyle(el).borderWidth),'0px');
    await page.getByRole('textbox',{name:'输入拼写'}).press('Enter');
    await page.getByText(/一次拼对率 100%/).waitFor();
    assert.deepEqual(errors,[]);
    console.log('Guided vocabulary passes keyboard, reload, hint, context, mobile and separate typing checks.');
  } finally {
    await browser.close();
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
