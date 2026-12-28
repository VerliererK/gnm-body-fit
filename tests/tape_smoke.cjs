// The tape record is an optional, local comparison after the complete fit.
'use strict';
const {join}=require('node:path');
const {readFileSync,mkdirSync}=require('node:fs');
const {pathToFileURL}=require('node:url');
const assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_CORE||'playwright-core');
const root=join(__dirname,'..','outputs');
const record=readFileSync(join(__dirname,'..','examples','bodym','reference.csv'),'utf8').split('\n')[1].split(',');
const sites=['chest','waist','hip'];
const heights=['125.3','105.1','90.0'];
const references=record.slice(5,8);
async function run(browser,width){
  const page=await browser.newPage({viewport:{width,height:width<680?768:950}});
  page.setDefaultTimeout(30000);
  const events=[];
  page.on('pageerror',e=>events.push(e.message));
  page.on('request',r=>{if(!r.isNavigationRequest() || !r.url().startsWith('file:'))events.push(r.url());});
  const val=id=>page.locator(id);
  const text=id=>val(id).textContent();
  const click=id=>val(id).click();
  const visible=id=>val(id).isVisible();
  for(const [name,mae] of [['bodym_demo','2.20'],['bodym_height','5.47']]){
    const directory=join(root,'fit',name);
    const url=pathToFileURL(join(directory,'viewer.html')).href;
    const data=JSON.parse(readFileSync(join(directory,'measurements.json')));
    await page.goto(url);
    await page.waitForFunction(()=>!!viewer?.positions);
    assert.equal(await visible('#tape-check'),true);
    assert.equal(await visible('#tape-fields'),false);
    assert.equal(await visible('#tape-result'),false);
    await click('#tape-check summary');
    await click('#tape-run');
    assert.match(await text('#tape-error'),/至少/);
    await val('#level-hip').fill('91.0');
    await click('#tape-run');
    assert.equal(await page.evaluate(()=>document.activeElement.id),'tape-hip');
    await click('#tape-reset');
    for(const wrong of ['0','-2','1e2','NaN','8a','20.1.1']){
      await val('#tape-waist').fill(wrong);
      await click('#tape-run');
      assert.equal(await val('#tape-waist').getAttribute('aria-invalid'),'true');
    }
    await val('#tape-waist').fill('７３，５');
    await val('#tape-waist').press('Enter');
    assert.equal(await val('.tape-site').count(),1);
    assert.match(await text('.tape-site h3'),/最細腰圍.*73\.50/);
    if(name==='bodym_demo')assert.match(await text('.tape-site button strong'),/−2\.55/);
    await val('#tape-waist-kind').selectOption('waist');
    assert(!(await visible('#tape-result')));
    for(let i=0;i<3;i++)await val('#tape-'+sites[i]).fill(references[i]);
    await click('#tape-run');
    assert.equal(await text('#tape-mean'),'自動選位 · 3 處平均絕對差 '+mae+' cm');
    assert.equal(await val('#tape-rows button').count(),3);
    if(process.env.SCREENSHOTS && name==='bodym_demo'){
      mkdirSync(process.env.SCREENSHOTS,{recursive:true});
      await val('#tape-check').screenshot({path:join(process.env.SCREENSHOTS,'tape-reference-'+width+'.png')});
    }
    for(let i=0;i<3;i++){
      const exact=data.measurements_cm[sites[i]];
      assert.equal(await val('.tape-site b').nth(i).textContent(),exact.toFixed(2)+' cm');
    }
    await val('#level-waist').fill('105.11');
    await click('#tape-run');
    assert.equal(await val('#level-waist').getAttribute('aria-invalid'),'true');
    await val('#level-waist').fill('155.6');
    await click('#tape-run');
    assert(!(await visible('#tape-result')));
    await val('#level-waist').fill('');
    await val('#level-chest').fill(String(data.ruler_range_cm[1]));
    await click('#tape-run');
    assert(await visible('#tape-result'));
    await val('#tape-rows button').nth(1).click();
    assert.equal(await page.evaluate(()=>viewer.slice.height_cm),data.ruler_range_cm[1]);
    await click('#tape-back');
    await val('#level-chest').fill('');
    await val('#level-waist').fill(heights[1]);
    await click('#tape-run');
    assert.match(await text('#tape-mean'),/有記錄高度的 1 處/);
    await val('#level-hip').fill('106.5');
    await click('#tape-run');
    assert.match(await text('#tape-error'),/檢查高度/);
    for(let i=0;i<3;i++)await val('#level-'+sites[i]).fill(heights[i]);
    await click('#tape-run');
    assert.equal(await val('#tape-rows button').count(),6);
    const at=await page.evaluate(h=>h.map(v=>viewer.sectionAt(+v).girth_cm),heights);
    const exactMean=at.reduce((sum,x,i)=>sum+Math.abs(x-Number(references[i]))/3,0);
    assert((await text('#tape-mean')).endsWith(exactMean.toFixed(2)+' cm'));
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width);
    const clipped=await page.evaluate(()=>[...document.querySelectorAll('#tape-check, #tape-check .tape-site, #tape-check button, #tape-check input')].filter(el=>el.scrollWidth>el.clientWidth+1).map(e=>[e.id,e.scrollWidth,e.clientWidth]));
    assert.deepEqual(clipped,[]);
    if(process.env.SCREENSHOTS && name==='bodym_demo'){
      mkdirSync(process.env.SCREENSHOTS,{recursive:true});
      await val('#tape-check').screenshot({path:join(process.env.SCREENSHOTS,'tape-'+width+'.png')});
    }
    await val('#tape-rows button').nth(3).click();
    await page.waitForFunction(()=>viewer.active==='slice' && viewer.slice.height_cm===105.1);
    assert.equal(await val('#ruler-target').inputValue(),'105.1');
    await click('#tape-back');
    await val('#tape-rows button').nth(2).click();
    assert.equal(await page.evaluate(()=>viewer.active),'waist');
    await click('#tape-back');
    assert.deepEqual(await page.evaluate(()=>payload.data),data);
    assert.equal(await page.evaluate(()=>localStorage.length+sessionStorage.length),0);
    if(name==='bodym_demo')await click('#tape-reset');
    else await page.evaluate(()=>window.dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true})));
    assert(await page.evaluate(()=>[...document.querySelectorAll('#tape-fields input')].every(el=>el.value==='')));
    assert(!(await visible('#tape-result')));
    assert.equal(await text('#tape-rows'),'');
    assert.equal(await text('#tape-mean'),'');
    assert(await page.evaluate(()=>viewer.slice?.height_cm!==105.1 && viewer.target.value!=='105.1' &&
      !viewer.slider.getAttribute('aria-valuetext')?.includes('105.1')));
  }
  await page.goto(pathToFileURL(join(root,'samples','bodym','comparison.html')).href);
  assert.equal(await val('#tape-check').count(),0);
  assert.deepEqual(events,[]);
  await page.close();
  console.log(width,'Offline verification, both models, matching levels, clear and privacy passed');
}
(async()=>{
  if(!process.env.CHROMIUM_EXECUTABLE)throw Error('Please set CHROMIUM_EXECUTABLE.');
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE,
    args:process.env.WEBGL?['--enable-unsafe-swiftshader','--use-angle=swiftshader']:['--disable-webgl']});
  try{for(const width of (process.env.WEBGL?[1366]:[390,320,1366]))await run(browser,width);}
  finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
