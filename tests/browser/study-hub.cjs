// Run only against the disposable server in deyan_server.py.
const assert = require('node:assert/strict');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || '../../.tools/browser/node_modules/playwright');
const base = process.env.DEYAN_BROWSER_BASE || 'http://127.0.0.1:9010';

async function main() {
  const browser = await chromium.launch({headless:true, executablePath:process.env.BROWSER_EXECUTABLE || 'C:/Program Files/Google/Chrome/Application/chrome.exe'});
  try {
    const page = await browser.newPage({viewport:{width:1440,height:900}});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.addInitScript(()=>{
      window.observedStudyAnimations = [];
      document.addEventListener('animationstart',event=>window.observedStudyAnimations.push(event.animationName));
    });
    assert.equal((await (await page.request.get(base+'/_test/identity')).json()).mode,'deyan-isolated-browser-test');
    await page.goto(base+'/register');
    await page.locator('[name=nickname]').fill('学习动态测试');
    await page.locator('[name=identifier]').fill('hub-'+Date.now()+'@browser.test');
    await page.locator('[name=password]').fill('Local-learning-test-123');
    await page.locator('#main button[type=submit]').click();
    const nav = page.getByRole('navigation',{name:'学习导航'});
    const courses = nav.getByText('得 · 应试',{exact:true});
    const review = nav.getByText('得 · 复盘',{exact:true});
    const reviewGroup = nav.locator('[data-study-nav-group=review]');
    const senior = nav.locator('[data-study-nav-group=practice]').getByRole('link',{name:'高中英语',exact:true});
    await page.getByRole('heading',{name:'得 · 成长',exact:true}).waitFor();
    await page.getByText('英语训练空间',{exact:true}).waitFor();
    assert.equal(await page.getByText('浏览资源中心',{exact:true}).count(),0);
    assert.equal(await page.getByText('怎么学习',{exact:true}).count(),0);
    const account = page.locator('.study-account');
    await account.getByLabel(/^我的账号/).click();
    assert.equal(await account.getByRole('link',{name:'个人学习主页',exact:true}).count(),0);
    await account.getByRole('link',{name:'个人资料',exact:true}).waitFor();
    await account.getByRole('link',{name:'账号设置',exact:true}).waitFor();
    await page.keyboard.press('Escape');
    assert.deepEqual((await page.locator('#study-links > .study-nav-split > a, #study-links > details > summary').allTextContents()).map(t=>t.trim()),['得 · 成长','得 · 词汇','得 · 应试','得 · 复盘']);
    const cards = page.locator('.study-home-card');
    const boxes = await cards.evaluateAll(items=>items.map(el=>[el.getAttribute('href'),Math.round(el.getBoundingClientRect().y)]));
    assert.deepEqual(boxes.map(([href])=>href),['/learn/banks/specials?stage=junior','/learn/banks/papers?stage=junior','/learn/banks/specials?stage=senior','/learn/banks/papers?stage=senior']);
    assert.equal(new Set(boxes.map(([,y])=>y)).size,1);
    await cards.nth(1).click();
    await page.waitForURL('**/learn/banks/papers?stage=junior');
    await page.getByRole('heading',{name:'初中真题模拟',exact:true}).waitFor();
    await page.waitForFunction(()=>window.observedStudyAnimations.includes('study-content-in'));
    await page.goBack();
    await page.getByRole('heading',{name:'得 · 成长',exact:true}).waitFor();
    await page.getByRole('button',{name:/高中英语/}).click();
    const resume = page.locator('.study-home-hero .study-home-resume');
    await resume.getByRole('heading',{name:'交换书架'}).waitFor();
    await resume.getByRole('link',{name:'开始作答',exact:true}).click();
    const lesson = new URL(page.url()).pathname;
    await page.locator('[name=answer_0]').first().fill('set');
    await page.getByRole('button',{name:'保存草稿，稍后继续'}).click();
    await page.getByRole('heading',{name:'得 · 成长',exact:true}).waitFor();
    const feed = page.locator('.learning-activity');
    await feed.getByRole('link',{name:/交换书架/}).waitFor();
    await page.waitForFunction(()=>[...document.querySelectorAll('[data-radar-count]')].every(el=>el.textContent===el.dataset.radarCount));
    assert.equal(await page.locator('.radar-calendar .radar-cell.draft').count(),1);
    assert.equal(await page.locator('.radar-calendar .radar-cell:not(.outside)').count(),365);
    assert.ok(await page.locator('.radar-calendar .radar-cell.quiet').evaluateAll(cells=>cells.every(cell=>{
      const rect = cell.getBoundingClientRect();
      return rect.width>0 && Math.abs(rect.width-rect.height)<1;
    })));
    assert.ok(await page.locator('.radar-portrait').evaluate(img=>img.complete && img.naturalWidth>0));
    await page.evaluate(()=>{ window.radarProbe = document.querySelector('.study-home-hero'); });
    await feed.getByRole('link',{name:'未完成',exact:true}).click();
    await page.waitForURL('**/?activity=draft#learning-activity');
    assert.equal(await feed.getByRole('link',{name:'未完成',exact:true}).getAttribute('aria-current'),'true');
    await feed.getByRole('link',{name:'已交卷',exact:true}).click();
    await feed.getByText('还没有交卷记录').waitFor();
    assert.ok(await page.evaluate(()=>window.radarProbe===document.querySelector('.study-home-hero')));
    await page.goBack();
    await feed.getByRole('link',{name:/交换书架/}).waitFor();
    assert.equal(await feed.getByRole('link',{name:'未完成',exact:true}).getAttribute('aria-current'),'true');

    function input(html, name) { return html.match(new RegExp(`name="${name}" value="([^"]*)"`))[1]; }
    for (let index=0; index<8; index++) {
      const lessonPage = await page.request.get(base+lesson);
      const html = await lessonPage.text();
      const reply = await page.request.post(base+lesson+'/submit',{maxRedirects:0, form:{
        csrf_token:input(html,'csrf_token'),ticket:input(html,'ticket'),draft_revision:input(html,'draft_revision'),
        answer_0:'set',answer_1:'bringing',answer_2:'useful',
      }});
      assert.equal(reply.status(),302);
    }
    await page.emulateMedia({reducedMotion:'reduce'});
    await page.goto(base+'/learn/');
    assert.equal(await page.locator('.radar-wait,.radar-in').count(),0);
    assert.equal(await feed.locator('[data-event-key]').count(),6);
    await feed.getByRole('link',{name:/再看 10 条/}).scrollIntoViewIfNeeded();
    await feed.getByText('已显示全部',{exact:true}).waitFor();
    assert.equal(await feed.locator('[data-event-key]').count(),8);
    assert.equal(new URL(page.url()).search,'');

    await page.setViewportSize({width:390,height:844});
    await page.emulateMedia({reducedMotion:'no-preference'});
    await page.reload();
    await nav.getByLabel('得 · 成长子菜单').click();
    await nav.getByRole('link',{name:'我的题库',exact:true}).click();
    await page.getByRole('heading',{name:'我的题库',exact:true}).waitFor();
    assert.equal(await nav.locator('[data-study-nav="my-bank"]').getAttribute('aria-current'),'page');
    await nav.getByRole('link',{name:'得 · 成长',exact:true}).click();
    await page.getByRole('heading',{name:'得 · 成长',exact:true}).waitFor();
    await page.setViewportSize({width:1440,height:900});
    await courses.click();
    await senior.click();
    if (!new URL(page.url()).pathname.endsWith('/papers')) {
      await page.getByRole('navigation',{name:'练习方式'}).getByRole('link',{name:'真题模拟',exact:true}).click();
    }
    await page.waitForURL('**/learn/banks/papers?stage=senior');
    await page.getByRole('navigation',{name:'练习方式'}).getByRole('link',{name:'题型专项',exact:true}).click();
    await page.waitForURL('**/learn/banks/specials?stage=senior');
    await page.getByRole('heading',{name:'高中题型专栏',exact:true}).waitFor();
    assert.equal(await senior.getAttribute('aria-current'),'page');
    await review.click();
    assert.equal(await nav.locator('[data-study-nav-group=practice]').evaluate(el=>el.open),false);
    await reviewGroup.getByRole('link',{name:'错题本',exact:true}).waitFor();
    await review.click();
    await reviewGroup.getByRole('link',{name:'错题本',exact:true}).waitFor({state:'hidden'});
    await page.setViewportSize({width:1024,height:450});
    await page.getByRole('button',{name:'收起菜单',exact:true}).click();
    await reviewGroup.locator('summary').click();
    const submenu = await reviewGroup.locator('.study-nav-submenu').boundingBox();
    assert.ok(submenu.y>=0 && submenu.y+submenu.height<=450);
    await page.keyboard.press('Escape');
    assert.equal(await reviewGroup.evaluate(el=>el.open),false);
    await page.getByRole('button',{name:'展开菜单',exact:true}).click();
    await page.setViewportSize({width:390,height:844});
    await review.click();
    for (const name of ['错题本','生词本','笔记本']) await nav.getByRole('link',{name,exact:true}).waitFor();
    await nav.getByRole('link',{name:'错题本',exact:true}).click();
    await page.getByRole('heading',{name:'错题本',exact:true}).waitFor();
    await review.click();
    await nav.getByRole('link',{name:'笔记本',exact:true}).click();
    await page.getByRole('heading',{name:'笔记本',exact:true}).waitFor();
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
    await review.click();
    await nav.getByRole('link',{name:'生词本',exact:true}).click();
    await page.waitForURL('**/study#/vocabulary');
    await nav.locator('[aria-current="page"][data-study-nav="vocabulary"]').waitFor({state:'attached'});
    await page.goto(base+'/study#/gaokao/review');
    await nav.locator('[aria-current="page"][data-study-nav="mistakes"]').waitFor({state:'attached'});
    await courses.click();
    await senior.click();
    await page.getByRole('navigation',{name:'练习方式'}).getByRole('link',{name:'真题模拟',exact:true}).click();
    await page.waitForURL('**/learn/banks/papers?stage=senior');
    await page.waitForFunction(()=>document.documentElement.scrollWidth<=innerWidth+1);
    assert.deepEqual(errors,[]);
    console.log('Passed: radar data and artwork, reduced motion, in-place filters and history, appended activity, desktop course navigation, and mobile review destinations.');
  } finally {await browser.close();}
}

main().catch(error=>{console.error(error);process.exitCode=1;});
