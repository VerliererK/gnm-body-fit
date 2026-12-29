// Open the public dual-fit example directly from disk, with no network access.
'use strict';
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const assert = require('node:assert/strict');
const { join } = require('node:path');
const { pathToFileURL } = require('node:url');
const { mkdirSync } = require('node:fs');
const demo = join(__dirname,'..','outputs','samples','bodym','comparison.html');

async function inspect(browser, width) {
  const page=await browser.newPage({ viewport:{width,height:920} });
  const errors=[];
  page.setDefaultTimeout(90000);
  page.on('pageerror',e=>errors.push(e.message));
  page.on('request',r=>{ if(!['file:','data:'].includes(new URL(r.url()).protocol)) errors.push(r.url()); });
  await page.goto(pathToFileURL(demo).href);
  const element=s=>page.locator(s).first();
  const click=s=>element(s).click();
  const status=async value=>assert((await element('#delta').innerText()).includes(value));
  const shot=async name=>{
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    if(process.env.SCREENSHOTS){
      mkdirSync(process.env.SCREENSHOTS,{recursive:true});
      await page.screenshot({path:join(process.env.SCREENSHOTS,'demo-'+width+'-'+name+'.png'),fullPage:true});
    }
  };
  await element('#references button').waitFor();
  await status('2.20');
  await shot('both');
  assert.deepEqual(await page.locator('#references tr:nth-child(2) td').allTextContents(),
    ['78.05','73.15','+4.89']);
  await click('#references tr:nth-child(2) button');
  await click('[data-view=side]');
  await click('#in');
  const state=()=>page.evaluate(()=>[viewer.yaw,viewer.zoom,viewer.active]);
  const saved=await state();
  assert.equal(saved[2],'waist');
  const overlay=()=>element('#input-pair img').getAttribute('src');
  const before=await overlay();
  await click('[data-input=height]');
  await status('5.47');
  assert.notEqual(await overlay(),before);
  assert.deepEqual(await state(),saved);
  assert((await element('#section-info').innerText()).includes('81.5 cm'));
  assert(!(await element('#scale').innerText()).includes('體重'));
  await click('#ruler summary');
  const slider=element('#ruler-height');
  await slider.press('ArrowRight');
  const height=await slider.inputValue(),girth=await element('#ruler-girth').innerText();
  await click('[data-input=both]');
  await status('2.20');
  assert.equal(await slider.inputValue(),height);
  assert.notEqual(await element('#ruler-girth').innerText(),girth);
  assert((await state())[2]==='slice');
  assert.equal(await overlay(),before);
  await click('#input-pair summary');
  await element('#input-pair img').evaluate(img=>img.decode());
  await shot('overlay');
  await click('[data-section=arm_length]');
  await click('[data-view=front]');
  await click('#in');
  const armState=await state();
  const arm=element('svg[data-dimension=arm_length]');
  await arm.waitFor();
  const anchors=()=>page.evaluate(()=>viewer.lengths.arm_length.points);
  const original=await anchors();
  for(const variant of ['height','both']){
    await click('[data-input='+variant+']');
    await arm.waitFor();
    assert.deepEqual(await state(),armState);
    assert.equal(await arm.locator('[data-anchor]').count(),3);
    const reading=await page.evaluate(()=>metrics.arm_length.toFixed(1)+' cm');
    assert.equal(await arm.locator('text').textContent(),reading);
    if(variant==='both')assert.deepEqual(await anchors(),original);
    else assert.notDeepEqual(await anchors(),original);
  }
  assert.deepEqual(errors,[]);
  console.log('Public comparison passed at '+width+' px');
  await page.close();
}

(async()=>{
  if(!process.env.CHROMIUM_EXECUTABLE)throw Error('Please set CHROMIUM_EXECUTABLE.');
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE,
    args:process.env.WEBGL ? ['--enable-unsafe-swiftshader','--use-angle=swiftshader'] : ['--disable-webgl']});
  try{
    for(const width of process.env.WEBGL?[1366]:[1366,390,320])await inspect(browser,width);
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
