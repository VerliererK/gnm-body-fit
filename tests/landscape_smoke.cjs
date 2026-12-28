// Public COMFI input. Reframe only in the editor and leave the selected model immutable until Apply.
'use strict';
const {chromium}=require(process.env.PLAYWRIGHT_CORE||'playwright-core');
const {join}=require('node:path');
const {mkdirSync}=require('node:fs');
const assert=require('node:assert/strict');
const host='http://127.0.0.1:'+(process.env.PORT||8765);
const samples=join(__dirname,'..','examples');

async function inspect(browser,width){
  const page=await browser.newPage({viewport:{width,height:width<360?670:900}});
  page.setDefaultTimeout(120000);
  const errors=[],events=[];
  page.on('pageerror',e=>errors.push(e.message));
  page.on('request',r=>{
    const url=new URL(r.url());
    if(url.origin===host)events.push(url.pathname);
    else if(!['blob:','data:'].includes(url.protocol))errors.push(url.origin);
  });
  const count=path=>events.filter(s=>s===path).length;
  const click=q=>page.locator(q).first().click();
  const open=async v=>{await click('#'+v+'-box .edit');await page.waitForSelector('#editor[open]');};
  const close=async()=>{await click('#editor [data-close]');await page.waitForFunction(()=>!editing);};
  const draft=()=>page.evaluate(()=>editing.mask.toDataURL());
  const apply=async()=>{await click('#apply');await page.waitForFunction(()=>!editing);};
  const preview=async()=>{
    await click('#reframe');
    await page.waitForFunction(()=>!editing?.working && ($('reframe').getAttribute('aria-pressed')==='true' ||
                                      $('edit-error').textContent));
    assert.equal(await page.textContent('#edit-error'),'');
    assert.equal(await page.getAttribute('#original','aria-pressed'),'false');
  };
  const fits=async()=>{
    const state=await page.evaluate(()=>{
      const dialog=$('editor'),footer=document.querySelector('.edit-footer');
      const choices=$('matte-choices').getBoundingClientRect(),button=$('apply').getBoundingClientRect();
      return [dialog.scrollWidth-dialog.clientWidth,dialog.scrollHeight-dialog.clientHeight,
              choices.right<=button.left+1,footer.scrollWidth-footer.clientWidth];
    });
    assert(state[0]<=1 && state[1]<=1 && state[2] && state[3]<=1, JSON.stringify(state));
  };
  await page.goto(host);await page.waitForFunction(()=>!!template);
  await click('#real-example');
  await page.waitForFunction(()=>current && !busy && !$('comparison').hidden);
  assert.equal(count('/api/segment'),2);
  const base=await page.evaluate(()=>current.data.measurements_cm);
  for(const v of ['front','side']){
    await open(v);
    assert(await page.locator('#reframe').isVisible());
    await fits();
    const plain=await draft();
    const requests=count('/api/segment');
    await preview();await fits();
    const alt=await draft();
    assert.notEqual(alt,plain);
    assert.equal(count('/api/segment'),requests+1);
    assert(await page.evaluate(()=>!photos[editing.v].wideInput && editing.basis===photos[editing.v].alternative.info));
    if(v==='side')assert(await page.locator('#gap-tools').isVisible());
    await click('#boundary');
    await page.waitForSelector('#boundary-box');
    assert(await page.evaluate(()=>editing.boundary===photos[editing.v].alternative.info.boundary));
    if(process.env.SCREENSHOTS){
      mkdirSync(process.env.SCREENSHOTS,{recursive:true});
      await page.locator('#editor').screenshot({path:join(process.env.SCREENSHOTS,'reframe-'+v+'-'+width+'.png')});
    }
    await click('#compare-photo');assert.equal(await draft(),alt);
    await click('#compare-photo');await click('#boundary');
    await click('#undo');assert.equal(await draft(),plain);
    await preview();assert.equal(await draft(),alt);
    await click('#original');assert.equal(await draft(),plain);
    assert.equal(count('/api/segment'),requests+1);
    assert(await page.locator('#gap-tools').isHidden());
    await click('#undo');assert.equal(await draft(),alt);
    if(v==='front'){
      await close();
      assert.deepEqual(await page.evaluate(()=>current.data.measurements_cm),base);
      assert.equal(await page.evaluate(()=>photos.front.source),'ppmattingv2');
      await open(v);await preview();
      await click('#erase');
      const box=await page.locator('#paint-area').boundingBox();
      await page.mouse.click(box.x+box.width*.569,box.y+box.height*.44);
      assert(await page.locator('#reframe').isHidden());
      assert.notEqual(await draft(),alt);
      await click('#undo');assert.equal(await draft(),alt);
      assert.equal(await page.getAttribute('#reframe','aria-pressed'),'true');
    }
    await apply();
    assert.equal(await page.evaluate(view=>photos[view].source,v),'ppmattingv2_reframed');
    assert(await page.evaluate(()=>!current));
    assert.equal(count('/api/segment'),requests+2);
    await open(v);
    assert.equal(await draft(),alt);
    await apply();
    assert.equal(count('/api/segment'),requests+2);
  }
  await click('#submit');await page.waitForFunction(()=>current && !busy);
  assert(await page.locator('#comparison').isHidden());
  assert.equal(count('/api/real-reference'),1);
  const report=await page.evaluate(()=>current.data);
  assert.deepEqual(report.inputs,{height_cm:177,weight_kg:62,front:'ppmattingv2_reframed',side:'ppmattingv2_reframed'});
  const sites=['chest','waist','hip'];
  const values=sites.map(key=>report.measurements_cm[key]);
  for(const [i,cm] of [92.3185,81.1961,95.6492].entries())assert(Math.abs(values[i]-cm)<.03,values.join(','));
  await click('#swap');
  await open('side');
  assert.equal(await page.getAttribute('#reframe','aria-pressed'),'true');
  await close();await click('#swap');
  for(const v of ['front','side']){
    await open(v);await click('#original');await apply();
    assert(await page.evaluate(view=>photos[view].revision===photos[view].originalInfo.revision,v));
  }
  await click('#submit');await page.waitForFunction(()=>current && !busy);
  assert.deepEqual(await page.evaluate(()=>current.data.measurements_cm),base);
  assert.equal(count('/api/real-reference'),2);
  await click('#clear');
  await page.setInputFiles('#front',join(samples,'bodym','front.png'));
  await page.waitForFunction(()=>photos.front?.source==='mask');
  await open('front');assert(await page.locator('#reframe').isHidden());await close();
  if(width===320){
    await page.setInputFiles('#front',join(samples,'comfi','front.png'));
    await page.waitForFunction(()=>!!photos.front?.wideInput);
    await open('front');
    await page.route('**/api/segment',route=>route.fulfill({json:{reframe_status:'mismatch'}}),{times:1});
    await click('#reframe');await page.waitForFunction(()=>!editing.working && !!$('edit-error').textContent);
    assert.equal(await page.evaluate(()=>photos.front.source),'ppmattingv2');
    assert(await page.locator('#reframe').isHidden());
    await close();
    await page.setInputFiles('#front',join(samples,'comfi','front.png'));
    await page.waitForFunction(()=>!!photos.front?.wideInput);
    await open('front');
    let release;
    const delay=new Promise(resolve=>release=resolve);
    await page.route('**/api/segment',async route=>{
      await delay;
      await route.fulfill({json:{reframe_status:'identical'}}).catch(()=>{});
    },{times:1});
    await click('#reframe');await page.waitForFunction(()=>editing.reframing);
    await page.evaluate(()=>clearWorkspace());release();
    await page.waitForFunction(()=>!editing && !photos.front && !photos.side && !current);
    assert.equal(await page.textContent('#edit-error'),'');
  }
  assert.deepEqual(errors,[]);
  await page.close();console.log(width,'Landscape, local undo, clear, restore and export passed',values);
}

(async()=>{
  if(!process.env.CHROMIUM_EXECUTABLE)throw Error('Please set CHROMIUM_EXECUTABLE.');
  const browser=await chromium.launch({
    executablePath:process.env.CHROMIUM_EXECUTABLE,
    args:process.env.WEBGL?['--enable-unsafe-swiftshader','--use-angle=swiftshader']:['--disable-webgl']
  });
  try{for(const width of process.env.WEBGL?[1366]:[320,390,1366])await inspect(browser,width);}
  finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
