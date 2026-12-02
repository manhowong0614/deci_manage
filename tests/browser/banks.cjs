const assert = require('node:assert/strict');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || '../../.tools/browser/node_modules/playwright');

const base = process.env.DEYAN_BROWSER_BASE || 'http://127.0.0.1:9010';
const stamp = Date.now();

async function register(page, name) {
  await page.goto(base + '/register');
  await page.locator('[name=nickname]').fill(name);
  await page.locator('[name=identifier]').fill(name + stamp + '@bank.test');
  await page.locator('[name=password]').fill('isolated-bank-learner');
  await page.getByRole('button', {name:'注册并开始学习'}).click();
  await page.waitForURL('**/learn/');
}

async function main() {
  const browser = await chromium.launch({headless:true,
    executablePath:process.env.BROWSER_EXECUTABLE || 'C:/Program Files/Google/Chrome/Application/chrome.exe'});
  try {
    const owner = await browser.newPage({viewport:{width:1440, height:920}});
    const student = await browser.newPage({viewport:{width:390, height:844}});
    const errors = [];
    for (const page of [owner, student]) page.on('pageerror', error => errors.push(error.message));
    assert.equal((await (await owner.request.get(base + '/_test/identity')).json()).mode, 'deyan-isolated-browser-test');
    await register(owner, 'uploader');
    await register(student, 'reader');
    await owner.goto(base + '/learn/#/subjects/gaokao');
    await owner.getByRole('heading',{name:'高中题型专栏',exact:true}).waitFor();
    await owner.locator('[data-study-nav-group=practice]').getByRole('link',{name:'高中英语',exact:true}).click();
    await owner.getByRole('dialog',{name:'高中英语',exact:true}).getByRole('link',{name:'真题模拟',exact:true}).click();
    await owner.getByRole('heading', {name:'高中英语真题库 ',exact:true}).waitFor();
    await owner.getByRole('link', {name:'得 · 成长',exact:true}).click();
    await owner.getByRole('link', {name:'我的题库',exact:true}).click();
    await owner.getByRole('link', {name:'上传试卷'}).click();
    const title = '校园阅读节练习卷 ' + stamp;
    await owner.getByLabel('题目名称').fill(title);
    await owner.getByLabel('试卷类别').selectOption('exam');
    await owner.locator('[name=paper]').setInputFiles({name:'阅读节.txt', mimeType:'text/plain',
      buffer:Buffer.from('When will the reading club open? A. Friday B. Saturday')});
    await owner.locator('[name=choice_key]').fill('B');
    await owner.getByRole('button', {name:'添加自定义题'}).click();
    await owner.getByLabel('作答方式').selectOption('blank');
    await owner.getByLabel('题干', {exact:true}).fill('Past tense of open?');
    await owner.getByLabel('可接受答案', {exact:false}).fill('opened');
    await owner.getByRole('button', {name:'保存到题库'}).click();
    await owner.getByRole('heading', {name:title}).waitFor();
    const item = owner.url();
    assert.equal((await student.request.get(item)).status(), 404);
    await owner.getByText('管理可见范围', {exact:true}).click();
    await owner.getByLabel('使用权限').selectOption('licensed');
    await owner.getByLabel('来源与许可说明').fill('已取得命题人许可，在得言分享本次练习。');
    await owner.locator('[name=confirm]').check();
    await owner.getByRole('button', {name:'公开到题库'}).click();
    await owner.locator('#reviews').waitFor();
    await student.goto(base + '/learn/#/gaokao/papers');
    await student.getByRole('link',{name:'查看全部历年真题',exact:true}).click();
    await student.getByText('更多筛选',{exact:true}).click();
    await student.getByLabel('来源',{exact:true}).selectOption('members');
    await student.waitForURL(url=>url.searchParams.get('scope')==='members');
    await student.getByRole('link',{name:title,exact:true}).click();
    await student.getByRole('heading', {name:title}).waitFor();
    assert.ok(await student.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
    await student.getByRole('link', {name:'开始作答'}).click();
    await student.getByLabel('B', {exact:true}).check();
    await student.getByRole('button', {name:'下一题'}).click();
    await student.getByLabel('第 2 题填空').fill('OPENED');
    await student.getByRole('button', {name:'交卷看结果'}).click();
    assert.match(await student.locator('.score').innerText(), /2 \/ 2/);
    const record = student.url();
    await student.getByRole('button', {name:'分享我的昵称和完整答卷'}).click();
    await student.getByRole('link', {name:'题库详情与评论'}).click();
    await student.getByText('写评论',{exact:true}).click();
    await student.locator('.review-star-picker label').nth(4).click();
    await student.locator('.review-choice-tags').getByText('时间分配',{exact:true}).click();
    await student.getByLabel('评论内容').fill('先读题干，再找表示时间的词。');
    await student.getByRole('button', {name:'发表评论'}).click();
    await student.locator('.review-entry').waitFor();
    await student.getByRole('navigation',{name:'评论分类'}).getByRole('link',{name:'时间分配 1',exact:true}).waitFor();
    await owner.reload();
    const entry = owner.locator('.review-entry').filter({hasText:'先读题干，再找表示时间的词。'});
    const like = entry.locator('[data-review-like] button');
    await like.click();
    await owner.locator('[data-review-like] button[aria-pressed=true]').waitFor();
    await owner.reload();
    assert.equal(await like.getAttribute('aria-pressed'),'true');
    assert.equal(await like.locator('[data-like-count]').innerText(),'1');
    await entry.getByRole('link',{name:'回复',exact:true}).click();
    await owner.getByLabel('回复 reader',{exact:true}).fill('这个方法也适合先定位原文。');
    await owner.getByRole('button',{name:'发送回复'}).click();
    await owner.getByText('这个方法也适合先定位原文。').waitFor();
    await student.reload();
    await student.locator('.review-entry').getByRole('link',{name:'回复 1'}).click();
    await student.getByText('这个方法也适合先定位原文。').waitFor();
    assert.equal(await entry.getByRole('button',{name:'删除评论'}).count(),0);
    student.once('dialog', dialog => dialog.accept());
    await student.getByRole('button',{name:'删除评论'}).click();
    await student.getByText('还没有评论',{exact:true}).waitFor();
    assert.equal(await student.getByText('这个方法也适合先定位原文。').count(),0);
    await owner.getByRole('link', {name:'reader的答卷'}).click();
    await owner.getByText('OPENED', {exact:true}).waitFor();
    assert.equal(await owner.locator('.pack-topbar').innerText(),'已分享答卷');
    await owner.getByRole('heading',{name:'完整答卷与解析'}).waitFor();
    const sheet = owner.url();
    await owner.getByRole('link', {name:'返回题目与评论'}).click();
    await owner.getByText('管理可见范围', {exact:true}).click();
    await owner.getByRole('button', {name:'改为仅自己可见'}).click();
    await owner.getByRole('heading', {name:title}).waitFor();
    for (const url of [item, sheet, item + '/files/paper']) assert.equal((await student.request.get(url)).status(),404);
    await student.goto(record);
    await student.getByRole('heading', {name:'我的作答'}).waitFor();
    assert.equal(await student.locator('.pack-topbar').innerText(),'答卷详情');
    assert.equal(await student.locator('.result-sheet li').count(),2);
    assert.ok(!(await student.locator('main').innerText()).includes(title));
    await student.goto(base + '/learn/#/gaokao/special');
    await student.getByRole('heading', {name:'高中题型专栏',exact:true}).waitFor();
    assert.equal(await student.getByRole('link', {name:'上传专项'}).count(),0);
    assert.ok(await student.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
    assert.deepEqual(errors, []);
    console.log('Passed: school entries, private upload, public sharing, mobile marking, public discussion, revoked access and retained personal answers.');
  } finally {
    await browser.close();
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
