// Public COMFI sample, separate references, privacy and re-fitting in both modes.
'use strict';
const assert=require('node:assert/strict');
const {join}=require('node:path');
const {readFileSync,mkdirSync}=require('node:fs');
const {chromium}=require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const origin='http://127.0.0.1:'+(process.env.PORT || 8765);
const samples=join(__dirname,'..','examples');
const {reference_cm:ref}=JSON.parse(readFileSync(join(samples,'comfi','reference.json')));
const views=['front','side'];

async function run(browser,width){
  const page=await browser.newPage({viewport:{width,height:940}});
  page.setDefaultTimeout(90000);
  const errors=[],events=[];
  page.on('pageerror',e=>errors.push(e.message));
  page.on('console',m=>{if(m.type()==='error')errors.push(m.text());});
  page.on('request',r=>{
    const u=new URL(r.url());
    if(u.origin===origin)events.push(u.pathname);
    else if(!['blob:','data:'].includes(u.protocol))errors.push(u.href);
  });
  await page.addInitScript(()=>{
    const fetch=window.fetch;window.fitFields=[];
    window.fetch=function(url,options){
      if(url==='/api/fit')window.fitFields.push([...options.body.keys()].sort());
      return fetch.call(window,url,options);
    };
  });
  page.on('response',r=>{
    if(r.url()===origin+'/api/fit' && r.ok())events.push('completed');
  });
  const count=s=>events.filter(v=>s===v).length;
  const shot=async name=>{
    await page.waitForFunction(()=>[...document.images].every(i=>i.complete));
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    if(process.env.SCREENSHOTS){
      mkdirSync(process.env.SCREENSHOTS,{recursive:true});
      await page.screenshot({path:join(process.env.SCREENSHOTS,'real-'+width+'-'+name+'.png'),fullPage:true});
    }
  };
  const reference='/api/real-reference';
  const check=async weight=>{
    await page.waitForFunction(w=>current?.data.inputs.weight_kg===w && !$('comparison').hidden && !busy,weight);
    assert.equal(count(reference),weight?1:2);
    assert.ok(events.lastIndexOf(reference)>events.lastIndexOf('completed'));
    assert.equal(count('/api/example-reference'),0);
    assert.deepEqual(await page.evaluate(()=>fitFields.at(-1)),['front','front_multiple','front_source','height','side','side_multiple','side_source','weight']);
    const report=await page.evaluate(()=>current.data);
    assert.deepEqual(report.inputs,{height_cm:177,weight_kg:weight,front:'ppmattingv2',side:'ppmattingv2'});
    assert(await page.locator('#motion-reference').isVisible());
    assert(await page.locator('#bodym-reference').isHidden());
    assert(await page.locator('#bodym-link').isHidden());
    assert(await page.locator('#keep-result').isHidden());
    assert.match(await page.innerText('#motion-note'),/沒有胸、腰、臀圍標註/);
    const rows=page.locator('tr[data-motion]');
    assert.equal(await rows.count(),4);
    let total=0;
    for(const [key,value] of Object.entries(ref)){
      const m=report.measurements_cm[key],delta=m-value;
      total+=Math.abs(delta);
      const cells=await page.locator('[data-motion="'+key+'"] td').allTextContents();
      assert.deepEqual(cells,[m.toFixed(2),value.toFixed(2),(delta>0?'+':'')+delta.toFixed(2)]);
    }
    assert((await page.innerText('#comparison-summary')).includes((total/4).toFixed(2)+' cm'));
    const flags=report.diagnostics.warnings;
    for(const text of flags)assert((await page.innerText('#status')).includes(text));
    assert.equal(await page.evaluate(()=>photos.side.mask.width===1280 && photos.front.mask.height===720),true);
    console.log('COMFI',width,weight || 'height only',report.diagnostics.flags,'cm',Object.keys(ref).map(k=>report.measurements_cm[k]));
  };
  await page.goto(origin);
  await page.waitForSelector('#waiting[hidden]',{state:'attached'});
  assert.equal(count(reference),0);
  await page.click('#real-example');
  await check(62);
  assert.equal(count('/api/segment'),2);
  assert.equal(await page.locator('.thumb.real').count(),2);
  assert(await page.locator('#real-tip').isVisible());
  assert(await page.locator('#scan-tip').isHidden());
  await shot('fitted');
  await page.click('#real-toggle');
  assert.equal(await page.locator('.thumb.real').count(),0);
  assert.equal(await page.locator('.thumb:visible').count(),2);
  await shot('mask');
  await page.click('#real-toggle');
  assert.equal(await page.locator('.thumb.real').count(),2);
  await page.click('[data-tab=overlay]');
  await page.click('#photo-layer');
  await page.waitForSelector('#project-view:visible');
  await shot('projection');
  await page.click('#compare-weight');
  await check(null);
  assert.equal(count('/api/segment'),2);
  await page.fill('#height','180');
  await page.click('#submit');
  await page.waitForFunction(()=>current?.data.inputs.height_cm===180 && !busy);
  assert.equal(count(reference),2);
  assert(await page.locator('#comparison').isHidden());
  await page.fill('#height','177');
  if(width===1366){
    await page.click('#side-box .edit');
    await page.waitForSelector('#editor[open]');
    await page.click('#apply');
    await page.waitForFunction(()=>photos.side.source==='ppmattingv2' && !editing);
    assert.equal(count('/api/segment'),2);
    assert.equal(await page.locator('.thumb.real').count(),2);
    await page.click('#side-box .edit');await page.click('#boundary');
    await page.click('#erase');
    const patch=await page.locator('#boundary-box').boundingBox();
    await page.mouse.click(patch.x+patch.width/2,patch.y+patch.height/2);
    await page.click('#apply');
    await page.waitForFunction(()=>photos.side.source==='edited' && !$('editor').open);
    assert.equal(await page.locator('.thumb.real').count(),0);
    await page.click('#submit');
    await page.waitForFunction(()=>current?.data.inputs.side==='edited' && !busy);
    assert.equal(count(reference),2);
    assert(await page.locator('#comparison').isHidden());
  }
  // One upload must release both example frames. Keep only deliberately typed fields.
  await page.setInputFiles('#front',join(samples,'bodym','front.png'));
  await page.waitForFunction(()=>!sample && photos.front?.source==='mask');
  assert.equal(await page.inputValue('#height'),'177');
  assert.equal(await page.inputValue('#weight'),'');
  assert.equal(await page.locator('.thumb.real').count(),0);
  assert(await page.locator('#real-tip').isHidden());
  assert(await page.locator('#side-box .thumb').isHidden());
  assert(await page.locator('#submit').isDisabled());
  assert(await page.evaluate(()=>!photos.front.portrait && !photos.side && !current));
  await page.click('#example');
  await page.waitForSelector('#bodym-reference:visible');
  assert(await page.locator('#motion-reference').isHidden());
  assert.equal(await page.locator('#bodym-link').isVisible(),await page.locator('a[href="/guide#weight"]').isVisible());
  assert.equal(count('/api/example-reference'),1);
  if(width===1366){
    const sent=Promise.withResolvers(), allow=Promise.withResolvers(), done=Promise.withResolvers();
    await page.route('**/api/real-reference',async route=>{
      const response=await route.fetch();
      sent.resolve();await allow.promise;
      await route.fulfill({response});done.resolve();
    });
    await page.click('#real-example');
    await sent.promise;
    await page.click('#clear');
    allow.resolve();await done.promise;
    await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    assert(await page.locator('#comparison').isHidden());
    assert(await page.evaluate(()=>!sample && !current && !Object.keys(photos).length));
    for(const v of views)assert.equal(await page.getAttribute('#'+v+'-box .thumb','src'),null);
  }
  await page.click('#clear');
  assert.deepEqual(errors,[]);
  await page.close();
}
(async()=>{
  if(!process.env.CHROMIUM_EXECUTABLE)throw Error('Please set CHROMIUM_EXECUTABLE.');
  const browser=await chromium.launch({
    executablePath:process.env.CHROMIUM_EXECUTABLE,
    args:process.env.WEBGL?['--enable-unsafe-swiftshader','--use-angle=swiftshader']:['--disable-webgl']
  });
  try{for(const width of process.env.WEBGL?[1366]:[1366,320,390])await run(browser,width);}
  finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
