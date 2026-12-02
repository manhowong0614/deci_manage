// Run with DEYAN_BROWSER_PAGED_FIXTURE=1 on the disposable server.
const assert = require('node:assert/strict');
const {chromium} = require('../../.tools/browser/node_modules/playwright');
const base = process.env.DEYAN_BROWSER_BASE || 'http://127.0.0.1:9010';

(async () => {
  const browser = await chromium.launch({headless:true,executablePath:process.env.BROWSER_EXECUTABLE || 'C:/Program Files/Google/Chrome/Application/chrome.exe'});
  try {
    const page = await browser.newPage({viewport:{width:1300,height:450}});
    const errors = [];
    page.on('pageerror',error => errors.push(error.message));
    assert.equal((await (await page.request.get(base+'/_test/identity')).json()).mode,'deyan-isolated-browser-test');
    await page.goto(base+'/register?section=courses/senior/specials');
    await page.locator('[name=nickname]').fill('Pagination QA');
    await page.locator('[name=identifier]').fill('paging-'+Date.now()+'@example.test');
    await page.locator('[name=password]').fill('Test-local-student-123');
    await page.locator('#main button[type=submit]').click();
    await page.waitForURL(base+'/learn/banks/specials?stage=senior');
    const overview = '/learn/banks/specials?stage=senior&sort=latest';
    await page.goto(base+overview);
    const group = page.locator('.topic-choices.segmented-control');
    const tools = page.locator('[data-catalog-tools]');
    assert.equal(await tools.isVisible(),false);
    const header = page.locator('.catalog-hero');
    assert.equal(await header.count(),0);
    assert.equal(await page.locator('.pack-topbar').getByText('高中题型专栏',{exact:true}).count(),1);
    assert.equal(await page.locator('.pack-heading').count(),0);
    const list = page.locator('[data-paged-list="bank"]');
    const cards = list.locator('.pack-card');
    const next = list.locator('[data-next-page]');
    assert.equal(await list.locator('.catalog-topic-group').filter({has:page.getByRole('link',{name:/查看全部阅读理解/})}).locator('.pack-card').count(),5);
    const reading = list.getByRole('link',{name:/查看全部阅读理解/});
    assert.equal(await reading.getAttribute('aria-label'),'查看全部阅读理解');
    assert.equal(await reading.locator('.catalog-topic-link').innerText(),'查看全部');
    assert.equal(await reading.evaluate(el=>getComputedStyle(el).borderBottomWidth),'0px');
    assert.equal(await cards.locator('.cover-topic').count(),0);
    assert.notEqual(await cards.first().locator('.pack-cover').evaluate(el=>getComputedStyle(el).backgroundImage),'none');
    const path = await reading.getAttribute('href');
    const [navigation] = await Promise.all([
      page.waitForRequest(request=>request.isNavigationRequest() && new URL(request.url()).searchParams.get('type')==='阅读'),
      reading.click(),
    ]);
    assert.equal(navigation.resourceType(),'document');
    await page.waitForURL(base+path);
    assert.equal(await header.count(),0);
    assert.equal(await page.locator('.catalog-monthly:visible').count(),0);
    assert.equal(await page.title(),'高中英语 · 阅读理解 · 得言');
    assert.equal(await tools.isVisible(),true);
    assert.equal(await group.count(),0);
    await page.getByRole('heading',{name:'阅读理解题型专栏',exact:true}).waitFor();
    const back = page.getByRole('link',{name:'返回题型总览',exact:true});
    assert.equal(await back.locator('svg').count(),1);
    assert.equal(await cards.first().locator('.pack-open').evaluate(el=>getComputedStyle(el).borderBottomWidth),'0px');
    const expectedTotal = 35; // 33 pagination fixtures and two built-in reading packs.
    assert.equal(Number(await tools.locator('.exam-count strong').innerText()),expectedTotal);
    await page.screenshot({path:'output/catalog-reference/topic-list-desktop.png'});
    await page.goBack();
    await page.waitForURL(base+overview);
    await tools.waitFor({state:'hidden'});
    await page.goForward();
    await page.waitForURL(base+path);
    await tools.waitFor();
    assert.equal(await page.getByRole('heading',{name:'阅读理解题型专栏',exact:true}).count(),1);
    assert.equal(await cards.count(),15);
    let calls = 0;
    let release;
    const gate = new Promise(resolve=>{release=resolve;});
    await page.route(url=>url.pathname==='/learn/banks/specials' && url.searchParams.get('page')==='2', async route=>{
      calls++;
      assert.equal(new URL(route.request().url()).searchParams.get('q'),null);
      assert.equal(new URL(route.request().url()).searchParams.get('sort'),'latest');
      assert.equal(new URL(route.request().url()).searchParams.get('type'),'阅读');
      if (calls===1) {
        await gate;
        await route.fulfill({status:503,body:'Temporary test failure'});
      } else await route.continue();
    });
    await next.scrollIntoViewIfNeeded();
    await list.locator('.paged-status.is-loading').waitFor();
    assert.equal(await list.locator('[data-page-items]').getAttribute('aria-busy'),'true');
    release();
    await list.getByText('加载失败，请重试。').waitFor();
    assert.equal(calls,1);
    await list.getByRole('link',{name:'重试加载'}).click();
    await page.waitForFunction(()=>document.querySelectorAll('.pack-card').length===30);
    assert.equal(await cards.count(),30);
    assert.equal(page.url(),base+path);
    await next.scrollIntoViewIfNeeded();
    await list.getByText('已显示全部',{exact:true}).waitFor();
    assert.equal(await cards.count(),expectedTotal);
    assert.equal(new Set(await cards.evaluateAll(nodes=>nodes.map(el=>el.dataset.pageKey))).size,expectedTotal);
    assert.equal(await next.count(),0);
    await cards.filter({hasText:'Pagination fixture'}).last().locator('a').click();
    await page.waitForURL(/\/learn\/banks\/items\/\d+/);
    assert.equal(new URL(page.url()).searchParams.get('origin'),path);
    const related = page.locator('#related');
    assert.equal(await related.locator('[data-next-page]').count(),0);
    assert.equal(await related.locator('.related-card').count(),10);
    assert.equal((await related.locator('.related-grid').evaluate(el=>getComputedStyle(el).gridTemplateColumns)).split(' ').length,4);
    await page.goBack();
    await page.waitForURL(base+path);
    await cards.last().waitFor();
    assert.equal(await cards.count(),expectedTotal);
    await page.setViewportSize({width:390,height:780});
    await page.goto(base+path);
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));

    // Without scripting, the same controls still serve conventional distinct pages.
    const fallback = await browser.newContext({javaScriptEnabled:false,storageState:await page.context().storageState()});
    const legacy = await fallback.newPage();
    await legacy.goto(base+overview);
    assert.equal(await legacy.locator('[data-catalog-tools]').isVisible(),false);
    await legacy.getByRole('link',{name:/查看全部阅读理解/}).click();
    assert.equal(legacy.url(),base+path);
    assert.equal(await legacy.locator('[data-catalog-tools]').isVisible(),true);
    await legacy.locator('[data-next-page]').click();
    assert.equal(new URL(legacy.url()).searchParams.get('page'),'2');
    assert.equal(await legacy.locator('.pack-card').count(),15);
    assert.equal(await legacy.getByRole('link',{name:'上一页'}).count(),1);

    const staff = await browser.newPage({viewport:{width:1200,height:690}});
    await staff.goto(base+'/admin/login');
    await staff.locator('[name=email]').fill('ops@browser.test');
    await staff.locator('[name=password]').fill('isolated-browser-test');
    await staff.getByRole('button',{name:'登录管理后台'}).click();
    await staff.waitForURL(base+'/admin/');
    await staff.goto(base+'/admin/banks?stage=senior&section=specials&q=Pagination');
    const table = staff.locator('[data-paged-list=admin-bank]');
    assert.equal(await table.locator('tbody tr').count(),15);
    await table.locator('[data-next-page]').scrollIntoViewIfNeeded();
    await staff.waitForFunction(()=>document.querySelectorAll('[data-paged-list=admin-bank] tbody tr').length>=30);
    assert.equal(new URL(staff.url()).searchParams.get('page'),null);
    assert.deepEqual(errors,[]);
    console.log('Passed: segmented controls, real filtered catalog, loading, retry, dedup, restored scroll list, related courses, admin table, mobile, and non-script fallback.');
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
