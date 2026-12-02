// Check the visual shell on the isolated server, never against real accounts.
const assert = require('node:assert/strict');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || '../../.tools/browser/node_modules/playwright');
const fs = require('node:fs');
const base = process.env.DEYAN_BROWSER_BASE || 'http://127.0.0.1:9010';
const audit = process.argv.includes('--audit');
const capture = process.argv.includes('--capture');
const modules = {
  public: [['home','/'],['course-space','/courses'],['public-overview','/courses/senior'],['experience','/practice'],
    ['help','/help'],['sign-in','/login'],['register','/register'],['operator-sign-in','/admin/login'],['operator-activate','/admin/activate']],
  learner: [['today','/learn/'],['exam-overview','/learn/banks/specials?stage=senior'],['paper-overview','/learn/banks/papers?stage=junior'],['catalog','/learn/banks/specials?stage=senior&type=阅读'],['papers','/learn/banks/papers?stage=junior&type=mock'],
    ['mine','/learn/mine'],['my-bank','/learn/banks/papers?scope=mine'],['history','/learn/records'],
    ['mistakes','/learn/records?review=1'],['upload','/learn/banks/upload?section=papers&scope=mine'],
    ['profile','/learn/profile/personal'],['account','/learn/profile'],['library','/learn/courses'],['words','/study#/word-lab'],
    ['vocabulary','/study#/vocabulary'],['expressions','/study#/expressions'],['notes','/study#/notes'],
    ['workshop','/study#/workshop'],['special-history','/study#/gaokao/special-history']],
  staff: [['studio','/admin/'],['new-course','/admin/courses/new?stage=senior'],
    ['bank-admin','/admin/banks?stage=senior&section=specials'],['bank-junior','/admin/banks?stage=junior&section=papers'],
    ['bank-papers','/admin/banks?stage=senior&section=papers'],['editorial','/admin/courses?stage=senior'],
    ['bank-upload','/admin/banks/upload?stage=senior&section=papers']]
};

async function main() {
  const browser = await chromium.launch({headless:true,
    executablePath:process.env.BROWSER_EXECUTABLE || 'C:/Program Files/Google/Chrome/Application/chrome.exe'});
  try {
    const groups = {};
    const errors = [];
    for (const group of Object.keys(modules)) {
      const page = groups[group] = await browser.newPage();
      page.on('pageerror', error => errors.push(error.message));
      const identity = await page.request.get(base+'/_test/identity');
      assert.equal((await identity.json()).mode,'deyan-isolated-browser-test');
    }
    const learner = groups.learner;
    await learner.goto(base+'/register');
    await learner.locator('[name=nickname]').fill('版式检查');
    await learner.locator('[name=identifier]').fill('shell-'+Date.now()+'@example.test');
    await learner.locator('[name=password]').fill('Learning-is-fun-123');
    await learner.locator('#main button[type=submit]').click();
    await learner.waitForURL(base+'/learn/');
    await learner.getByRole('button',{name:/高中英语/}).click();
    await learner.getByRole('heading',{name:'交换书架'}).waitFor();
    await learner.getByRole('link',{name:'开始作答',exact:true}).click();
    const lesson = new URL(learner.url());
    const id = lesson.pathname.split('/').at(-1);
    modules.learner.push(['detail','/learn/banks/items/'+id],['lesson',lesson.pathname]);
    for (const [i,answer] of ['set','bringed','useful'].entries()) {
      await learner.locator(`[name=answer_${i}]`).fill(answer);
      await learner.getByRole('button',{name:i===2?'交卷看结果':'下一题',exact:true}).click();
    }
    await learner.waitForURL('**/learn/records/**');
    modules.learner.push(['result',new URL(learner.url()).pathname]);
    const staff = groups.staff;
    await staff.goto(base+'/admin/login');
    await staff.locator('[name=email]').fill('ops@browser.test');
    await staff.locator('[name=password]').fill('isolated-browser-test');
    await staff.getByRole('button',{name:'登录管理后台',exact:true}).click();
    await staff.waitForURL(base+'/admin/');
    await staff.goto(base+'/admin/courses?stage=senior');
    const preview = await staff.locator('main .item-title').first().getAttribute('href');
    await staff.goto(base+'/admin/banks');
    const bankPreview = await staff.getByRole('link',{name:'预览',exact:true}).first().getAttribute('href');
    modules.staff.push(['course-preview',preview],['bank-preview',bankPreview]);
    if (capture) fs.mkdirSync('instance/consistency',{recursive:true});
    for (const [width,height] of [[1440,940],[900,844],[768,844],[390,844],[360,800]]) {
      let learningLayout;
      for (const [group, pages] of Object.entries(modules)) {
        const data = {};
        const page = groups[group];
        await page.setViewportSize({width,height});
        for (const [name,path] of pages) {
          const response = await page.goto(base+path.replace('#',`?layout=${name}#`));
          assert.equal(response.status(),200,name);
          const title = page.locator('main h1').first();
          await title.waitFor();
          const info = await title.evaluate(h => {
            const main = h.closest('main');
            const rect = h.getBoundingClientRect();
            // The catalogue heading is inset inside its banner card. Compare the outer alignment.
            const left = h.closest('.pack-catalog')?.getBoundingClientRect().left ?? rect.left;
            const overviewBar = h.closest('.pack-topbar');
            const rail = document.querySelector('.study-rail');
            return {title:h.innerText.trim().replace(/\s+/g,' '),body:getComputedStyle(document.body).backgroundColor,
              rail:rail && getComputedStyle(rail).backgroundColor,
              heading:getComputedStyle(h).fontSize,main:Math.round(main.getBoundingClientRect().width),
              x:Math.round(left),y:Math.round(rect.top),overviewBar:overviewBar?.offsetHeight || 0,overflow:document.documentElement.scrollWidth-innerWidth};
          });
          data[name] = info;
          if (audit) console.log(JSON.stringify({width,name,...info}));
          else assert.ok(info.overflow<=1,`${name} at ${width}px overflows by ${info.overflow}px`);
          if (width <= 640 && ['editorial','bank-admin'].includes(name)) {
            assert.equal(await page.locator('.studio-responsive-table tbody tr').first().evaluate(row=>getComputedStyle(row).display),'grid');
          }
          if (group==='staff') {
            const active = {'studio':'工作台','bank-junior':'初中课程包'};
            const current = page.getByRole('navigation',{name:'运营导航'}).locator('[aria-current=page]');
            assert.equal(await current.getAttribute('aria-label'),active[name] || '高中课程包');
          }
          if (capture && [1440,390].includes(width) && ['today','studio','history','mine','upload','words','workshop','bank-admin','bank-papers','new-course','course-preview','operator-sign-in','course-space','help'].includes(name)) {
            await page.screenshot({path:`instance/consistency/${name}-${width}.png`});
          }
        }
        if (!audit && group==='learner') {
          learningLayout = data.catalog;
          for (const name of ['catalog','papers','my-bank','history','mistakes','library','words','vocabulary','expressions','notes','workshop','special-history']) {
            assert.equal(data[name].heading,learningLayout.heading,name+' heading size');
            assert.ok(Math.abs(data[name].x-learningLayout.x)<=1,name+' left margin');
          }
          assert.deepEqual({...data.mine,y:0},{...data.today,y:0},'learning home and its old bookmark use the same layout');
          assert.equal(data['exam-overview'].overviewBar,50,'exam overview uses the course detail top bar');
          assert.equal(data['paper-overview'].overviewBar,data['exam-overview'].overviewBar,'both overviews share the same top bar');
          if (width>=768) assert.ok(parseFloat(data.today.heading)>parseFloat(learningLayout.heading),'learning home has a larger hero title');
        }
        if (!audit && group==='staff') {
          for (const key of ['body','rail','heading','main','x']) {
            assert.equal(data.studio[key],learningLayout[key],`shared workspace ${key} at ${width}px`);
          }
        }
      }
    }
    for (const [role, name] of [['teacher','teaching'],['parent','family']]) {
      await learner.goto(base+'/learn/profile');
      await learner.locator(`input[name=audience][value=${role}]`).check();
      await learner.getByRole('button',{name:'保存学习身份'}).click();
      for (const width of [1440,390]) {
        await learner.setViewportSize({width,height:844});
        assert.equal((await learner.goto(base+lesson.pathname+'/'+name)).status(),200);
        const title = learner.locator('main h1').first();
        await title.waitFor();
        assert.equal(await learner.locator('.pack-topbar').count(),1);
        const overflow = await learner.evaluate(()=>document.documentElement.scrollWidth - innerWidth);
        if (audit) console.log(JSON.stringify({width,name,title:await title.innerText(),overflow}));
        else assert.ok(overflow<=1,`${name} at ${width}px overflows by ${overflow}px`);
      }
    }
    await learner.setViewportSize({width:390,height:844});
    await learner.goto(base+'/learn/mine');
    await learner.locator('.account-menu summary').click();
    await learner.getByRole('button',{name:'深色模式'}).click();
    const background = await learner.evaluate(()=>getComputedStyle(document.body).backgroundColor);
    assert.equal(await learner.locator('html').getAttribute('data-study-appearance'),'dark');
    await learner.goto(base+'/study#/notes');
    await learner.locator('main h1').first().waitFor();
    assert.equal(await learner.evaluate(()=>getComputedStyle(document.body).backgroundColor),background);
    await staff.goto(base+'/admin/');
    const operatorNav = staff.getByRole('navigation',{name:'运营导航'});
    await staff.getByRole('button',{name:'收起菜单'}).click();
    assert.equal(await operatorNav.isVisible(),false);
    await staff.reload();
    assert.equal(await operatorNav.isVisible(),false);
    await staff.getByRole('button',{name:'展开菜单'}).click();
    await operatorNav.getByRole('link',{name:'高中课程包'}).click();
    const moduleNav = staff.getByRole('navigation',{name:'课程包栏目'});
    await moduleNav.getByRole('link',{name:'真题模拟'}).click();
    assert.equal(await staff.getByRole('link',{name:'查看学习端此栏目'}).getAttribute('href'),'/learn/banks/papers?stage=senior');
    await operatorNav.getByRole('link',{name:'初中课程包'}).click();
    assert.equal(await moduleNav.locator('[aria-current=page]').innerText(),'真题模拟');
    await staff.locator('.account-menu summary').click();
    await staff.getByRole('button',{name:'深色模式'}).click();
    await staff.reload();
    assert.equal(await staff.locator('html').getAttribute('data-study-appearance'),'dark');
    assert.equal(await staff.evaluate(()=>getComputedStyle(document.body).backgroundColor),background);
    assert.deepEqual(errors,[]);
    console.log('Checked public, learner and studio layouts across five viewport widths and verified the study tools share the dark theme.');
  } finally {await browser.close();}
}

main().catch(error=>{console.error(error);process.exitCode=1;});
