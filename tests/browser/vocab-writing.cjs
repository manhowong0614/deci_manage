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
    await page.addInitScript(() => {
      window.played = [];
      window.speechSynthesis.speak = audio => window.played.push(audio.text);
      window.speechSynthesis.cancel = () => {};
    });
    assert.equal((await (await page.request.get(base+'/_test/identity')).json()).mode,'deyan-isolated-browser-test');
    await page.goto(base+'/register?section=courses/senior/specials');
    await page.locator('[name=nickname]').fill('Writing QA');
    await page.locator('[name=identifier]').fill('writing-qa-'+Date.now()+'@example.test');
    await page.locator('[name=password]').fill('Local-student-testing-123');
    await page.locator('#main button[type=submit]').click();
    await page.waitForURL('**/learn/banks/specials?stage=senior');

    await page.goto(base+lesson+'?mode=training');
    await page.locator('summary').getByText('更多玩法').click();
    await page.getByRole('link',{name:'中译英'}).click();
    let pane = page.locator('[data-vocab-writing]');
    await pane.getByRole('heading',{name:'选择一种颜色。'}).waitFor();
    let cells = pane.locator('[data-writing=parts] input');
    assert.equal(await cells.count(),3);
    assert.equal(await cells.first().evaluate(el=>getComputedStyle(el).borderTopWidth),'0px');
    assert.equal(await cells.first().evaluate(el=>getComputedStyle(el).borderBottomWidth),'1px');
    await cells.nth(0).fill('Choose');
    await cells.nth(0).press('Space');
    assert.ok(await cells.nth(1).evaluate(el=>el===document.activeElement));
    await cells.nth(1).fill('a');
    await cells.nth(1).press('Space');
    assert.ok(await cells.nth(2).evaluate(el=>el===document.activeElement));
    await cells.nth(2).fill('colour');
    await cells.nth(2).press('Enter');
    await pane.getByRole('heading',{name:'本轮完成'}).waitFor();
    await page.reload();
    await pane.getByRole('heading',{name:'本轮完成'}).waitFor();

    await pane.getByRole('link',{name:'英译中'}).click();
    await pane.getByRole('link',{name:'整句',exact:true}).click();
    await pane.getByRole('heading',{name:'Choose a colour.'}).waitFor();
    const input = pane.getByRole('textbox',{name:'输入答案'});
    await input.fill('挑选一个颜色。');
    await input.dispatchEvent('compositionstart');
    await input.press('Enter');
    assert.equal(await pane.locator('[data-writing=compare]').isVisible(),false);
    await input.dispatchEvent('compositionend');
    await input.press('Enter');
    await pane.getByText('我的作答',{exact:true}).waitFor();
    assert.equal(await pane.locator('[data-writing=reference]').innerText(),'选择一种颜色。');
    await pane.getByRole('button',{name:'我的译法也对'}).click();
    await pane.getByRole('heading',{name:'本轮完成'}).waitFor();

    await pane.getByRole('link',{name:'听写'}).click();
    await pane.getByRole('link',{name:'分格填句'}).click();
    assert.ok(!(await pane.innerText()).includes('Choose a colour.'));
    await pane.getByRole('button',{name:'播放听写'}).click();
    await page.keyboard.press('Alt+ArrowDown');
    assert.deepEqual(await page.evaluate(()=>window.played),['Choose a colour.','Choose a colour.']);
    cells = pane.locator('[data-writing=parts] input');
    await cells.first().evaluate(el => {
      const clipboardData = new DataTransfer();
      clipboardData.setData('text/plain','Choose a colour.');
      el.dispatchEvent(new ClipboardEvent('paste',{clipboardData,bubbles:true,cancelable:true}));
    });
    assert.deepEqual(await cells.evaluateAll(els=>els.map(el=>el.value)),['Choose','a','colour.']);
    await cells.last().press('Enter');
    await pane.getByRole('heading',{name:'本轮完成'}).waitFor();

    await page.setViewportSize({width:390,height:844});
    await pane.getByRole('link',{name:'单词',exact:true}).click();
    await pane.getByRole('textbox',{name:'输入答案'}).waitFor();
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    await pane.getByRole('textbox',{name:'输入答案'}).fill('color');
    await pane.getByRole('button',{name:'提交'}).click();
    await pane.getByRole('heading',{name:'本轮完成'}).waitFor();
    assert.deepEqual(errors,[]);
    console.log('Vocabulary writing modes passed');
  } finally {
    await browser.close();
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
