// Exercise both examples, including a late upload response after switching to personal data.
'use strict';
const assert = require('node:assert/strict');
const { join } = require('node:path');
const { readFileSync, mkdirSync, existsSync } = require('node:fs');
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const origin = 'http://127.0.0.1:' + (process.env.PORT || 8765);
const samples = join(__dirname,'..','examples');
const study = join(__dirname,'..','outputs','samples','hsrd','case.json');
const example = existsSync(study) ? JSON.parse(readFileSync(study,'utf8')) : null;

async function test(browser,width){
  const page=await browser.newPage({viewport:{width,height:940}});
  page.setDefaultTimeout(90000);
  const errors=[],requests=[];
  const inspect=p=>{
    p.on('pageerror',e=>errors.push(e.message));
    p.on('console',msg=>{if(msg.type()==='error') errors.push(msg.text());});
    p.on('request',r=>{
      const u=new URL(r.url());
      if(u.origin===origin)requests.push(u.pathname);
      else if(!['blob:','data:'].includes(u.protocol)) errors.push(r.url());
    });
  };
  const shot=async name=>{
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    if(process.env.SCREENSHOTS){
      mkdirSync(process.env.SCREENSHOTS,{recursive:true});
      await page.screenshot({path:join(process.env.SCREENSHOTS,'samples-'+width+'-'+name+'.png'),fullPage:true});
    }
  };
  inspect(page);
  await page.goto(origin);
  await page.waitForSelector('#waiting[hidden]',{state:'attached'});
  await shot('home');
  await page.click('#scan-example');
  await page.waitForSelector('#results',{state:'visible'});
  const report=await page.evaluate(()=>current.data);
  assert.equal(report.inputs.height_cm,179);
  assert.equal(report.inputs.weight_kg,112);
  assert.equal(report.inputs.front,'ppmattingv2');
  assert.equal(report.inputs.side,'ppmattingv2');
  assert(!requests.includes('/api/example-reference')&&!requests.includes('/scan'));
  assert.equal(requests.filter(s=>s==='/api/segment').length,2);
  assert(await page.locator('#comparison').isHidden());
  assert(await page.locator('#scan-tip').isVisible());
  await shot('fitted');
  if(example && report.calibration_sha256===example.model_sha256){
    for(const [key,value] of Object.entries(example.estimates.both.rgb.measurements_cm)){
      assert(Math.abs(report.measurements_cm[key]-value)<.12);
    }
  }
  await page.click('#side-box .edit');
  await page.waitForSelector('#editor[open]');
  await page.click('#compare-photo');
  assert(await page.evaluate(()=>editing.preview));
  await shot('image');
  await page.keyboard.press('Escape');
  if (process.env.RESEARCH_PAGES && existsSync(join(__dirname,'..','outputs','samples','hsrd','case.html'))) {
    const popup=page.waitForEvent('popup');
    await page.click('#scan-tip a[href="/scan"]');
    const compare=await popup;
    inspect(compare);
    await compare.waitForSelector('#layers button',{timeout:30000});
    assert.equal(await compare.locator('#layers button').count(),5);
    await compare.locator('#layers button').first().click();
    assert.equal(await compare.evaluate(()=>viewer.active),'layer0');
    await compare.close();
  } else {
    assert.equal(await page.locator('#scan-tip a[href="/scan"]').count(),0);
  }

  const file=k=>join(samples,'bodym',k+'.png');
  const upload=k=>page.setInputFiles('#'+k,file(k));
  await upload('front');
  await page.waitForSelector('#front-box.loaded');
  assert.equal(await page.inputValue('#height'),'');
  assert.equal(await page.inputValue('#weight'),'');
  assert(await page.locator('#scan-tip').isHidden());
  assert(await page.locator('#side-box .thumb').isHidden());
  assert(await page.locator('#submit').isDisabled());
  assert.equal(await page.evaluate(()=>Object.keys(photos).join(',')),'front');

  // Hold the side silhouette until after a personal file replaces the sample.
  const delayed=Promise.withResolvers(), resume=Promise.withResolvers(), done=Promise.withResolvers();
  await page.route('**/api/segment',async route=>{
    if(route.request().postDataBuffer().includes('filename="side.png"')){
      const response=await route.fetch();
      delayed.resolve();
      await resume.promise;
      await route.fulfill({response});
      done.resolve();
    } else await route.continue();
  });
  await page.click('#example');
  await delayed.promise;
  await page.waitForSelector('#front-box.loaded');
  await page.fill('#height','168.5');
  await upload('front');
  await page.waitForSelector('#front-box.loaded');
  resume.resolve();
  await done.promise;
  await page.unroute('**/api/segment');
  await page.waitForFunction(()=>!document.querySelector('.loading'));
  await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
  assert.equal(await page.inputValue('#height'),'168.5');
  assert.equal(await page.inputValue('#weight'),'');
  assert(await page.locator('#side-box .thumb').isHidden());
  assert(await page.locator('#submit').isDisabled());
  assert.equal(await page.evaluate(()=>Object.keys(photos).join(',')),'front');
  assert.equal(requests.filter(s=>s==='/api/fit').length,1);
  await upload('side');
  await page.waitForSelector('#submit:enabled');
  assert(await page.evaluate(()=>!sample && !photos.side.sampleView && !photos.front.sampleView));
  await page.click('#clear');
  assert.deepEqual(errors,[]);
  await page.close();
  console.log('Colour example, optional comparison and delayed response passed at '+width+' px');
}

(async()=>{
  if(!process.env.CHROMIUM_EXECUTABLE)throw Error('Please set CHROMIUM_EXECUTABLE.');
  const browser=await chromium.launch({
    executablePath:process.env.CHROMIUM_EXECUTABLE,
    args:process.env.WEBGL?['--enable-unsafe-swiftshader','--use-angle=swiftshader']:['--disable-webgl']
  });
  try{for(const width of process.env.WEBGL?[1366]:[320,390,1366]) await test(browser,width);}
  finally{await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
