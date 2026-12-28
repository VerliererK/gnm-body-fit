
'use strict';
// Use the public, textured HSRD scan projection with the real local matting and solver.
const {chromium}=require(process.env.PLAYWRIGHT_CORE||'playwright-core');
const {join,resolve}=require('node:path');
const {mkdirSync,mkdtempSync,readFileSync,rmSync}=require('node:fs');
const {tmpdir}=require('node:os');
const {execFileSync}=require('node:child_process');
const {pathToFileURL}=require('node:url');
const assert=require('node:assert/strict');
const origin='http://127.0.0.1:'+(process.env.PORT||8765);
const python=process.env.VENV_PYTHON||resolve(__dirname,'../.venv/bin/python');
async function download(page,key,name){
  const ready=page.waitForEvent('download');
  await page.click('#'+key);
  const file=await ready;
  assert.equal(file.suggestedFilename(),'GNM-Body-Fit'+name+'.'+key);
  return file.path();
}
async function checkOffline(browser,archive,data,glb,width){
  const tmp=mkdtempSync(join(tmpdir(),'body-fit-test-'));
  try{
    execFileSync(python,['-c',`
import sys,zipfile
from pathlib import Path
with zipfile.ZipFile(sys.argv[1]) as z:
    assert len(z.namelist())==10 and not z.testzip()
    for name in ('measurements.json','model.glb','viewer.html'):
        (Path(sys.argv[2])/name).write_bytes(z.read(name))
`,archive,tmp]);
    assert.deepEqual(JSON.parse(readFileSync(join(tmp,'measurements.json'))),data);
    assert(readFileSync(join(tmp,'model.glb')).equals(glb));
    const view=await browser.newPage({offline:true,viewport:{width,height:860}});
    const issues=[];
    view.on('pageerror',e=>issues.push(e.message));
    view.on('request',r=>{if(!r.url().startsWith('file:'))issues.push(r.url());});
    await view.goto(pathToFileURL(join(tmp,'viewer.html')).href);
    await view.waitForFunction(()=>!!viewer?.positions);
    assert.deepEqual(await view.evaluate(()=>payload.data),data);
    assert((await view.textContent('#warnings')).includes('微調腹背曲線'));
    assert.equal(await view.evaluate(()=>document.documentElement.scrollWidth),width);
    assert.deepEqual(issues,[]);
    await view.close();
  }finally{rmSync(tmp,{recursive:true,force:true});}
}

async function run(browser,width){
  const page=await browser.newPage({viewport:{width,height:880}});
  const issues=[],posts=[];
  page.setDefaultTimeout(75000);
  page.on('pageerror',e=>issues.push(String(e)));
  page.on('request',r=>{
    const url=new URL(r.url());
    if(url.origin!==origin && !['blob:','data:'].includes(url.protocol))issues.push(url.origin);
    if(r.method()==='POST')posts.push(url.pathname);
  });
  const click=key=>page.locator(key).first().click();
  const wait=()=>page.waitForFunction(()=>!!current && !busy);
  const data=()=>page.evaluate(()=>current.data);
  const masks=()=>page.evaluate(()=>views.map(v=>photos[v].mask.toDataURL()));
  const cleared=()=>page.evaluate(()=>!current && !sideTrial.original && !sideTrial.refined &&
    $('side-refine').hidden && !$('refine-summary').textContent && !$('download-version').textContent &&
    ![...document.querySelectorAll('#refine-pair output')].some(e=>e.textContent));
  const shot=async(name)=>{
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width);
    if(!process.env.SCREENSHOTS)return;
    mkdirSync(process.env.SCREENSHOTS,{recursive:true});
    await page.locator('.preview').screenshot({path:join(process.env.SCREENSHOTS,'refine-'+width+'-'+name+'.png')});
  };
  await page.goto(origin);await page.waitForFunction(()=>!!template);
  assert(await cleared());
  await click('#scan-example');await wait();
  const before=await data(),original=await masks();
  assert(!before.diagnostics.side_refinement);
  assert(await page.evaluate(()=>current.can_refine && !angleTrial.original));
  await click('#ruler summary');
  await page.fill('#ruler-target','110.1');await click('#ruler-set');
  await click('#ruler-photo');await page.waitForSelector('#project-view:visible');
  await click('#trunk-layer');await click('#photo-layer');
  assert(await page.isVisible('#refine-action'));
  assert((await page.textContent('#refine-summary')).includes('3–4 m'));
  await shot('offer');
  await click('#refine-action');await wait();
  const after=await data(),detail=after.diagnostics.side_refinement;
  assert(detail?.applied);
  assert.deepEqual(after.inputs,before.inputs);
  assert(detail.max_size_change_mm<=.002);
  assert(detail.max_site_shift_mm<=10 && detail.max_ruler_change_mm<=5);
  assert.equal(detail.ruler_levels,17);
  assert((await page.textContent('#refine-summary')).includes(detail.max_ruler_change_mm.toFixed(1)+' mm'));
  assert(detail.midpoint_residual_mm[1]<detail.midpoint_residual_mm[0]);
  assert.equal(Object.keys(after.measurements_cm).length,19);
  for(const key in after.measurements_cm)
    assert(Math.abs(after.measurements_cm[key]-before.measurements_cm[key])<=.0003);
  const matched=async()=>{
    await page.waitForFunction(()=>!$('project-view').hidden && $('project-measurement').textContent.includes('110.1 cm'));
    for(const key of ['#trunk-layer','#photo-layer','[data-location=slice]'])
      assert.equal(await page.getAttribute(key,'aria-pressed'),'true');
    assert(await page.evaluate(()=>current.torso.length && viewer.slice.height_cm===110.1));
  };
  await matched();
  assert.equal(await page.textContent('.refine-row.active span'),'細修版');
  assert((await page.textContent('#download-version')).includes('細修版'));
  await shot('trial');
  const archive=await download(page,'zip','-refined');
  const glb=readFileSync(await download(page,'glb','-refined'));
  await checkOffline(browser,archive,after,glb,width);
  await click('#refine-action');await matched();
  assert.deepEqual(await data(),before);
  const originalGlb=readFileSync(await download(page,'glb',''));
  assert(!originalGlb.equals(glb));
  assert.equal(await page.textContent('.refine-row.active span'),'原模型');
  await click('[data-location=chest]');
  await click('#refine-action');
  await page.waitForFunction(()=>projectionView.site==='chest' && !$('project-view').hidden);
  assert.deepEqual(await data(),after);
  assert.deepEqual(await masks(),original);
  assert.deepEqual(posts,['/api/segment','/api/segment','/api/fit','/api/fit']);
  await click('[data-tab=model]');
  await click('[data-pose=side]');
  assert(await page.evaluate(()=>viewer.positions.length>0 && viewer.paths.chest.length>8));
  await page.fill('#weight','');
  assert(await cleared());
  if(width===320){
    await click('#submit');await wait();
    await click('[data-tab=overlay]');
    const saved=await data();
    await page.route('**/api/fit',r=>r.fulfill({status:200,json:{
      data:{diagnostics:{side_refinement:{applied:false,message:'輪廓未改善，已保留原模型。'}}}
    }}),{times:1});
    await click('#refine-action');await wait();
    assert.deepEqual(await data(),saved);
    assert.equal(await page.textContent('#refine-summary'),'輪廓未改善，已保留原模型。');
    assert(await page.isHidden('#refine-action'));
    assert(await page.isHidden('#refine-pair'));
    assert.equal(await page.textContent('#download-version'),'');
    assert.equal(await page.evaluate(()=>sideTrial.refined),null);
    await click('#clear');
    assert(await cleared());
  }
  if(width===390){
    await click('#submit');await wait();
    await click('[data-tab=overlay]');
    const saved=await data();
    await page.route('**/api/fit',r=>r.fulfill({status:400,json:{error:'無法完成試算。'}}),{times:1});
    await click('#refine-action');await wait();
    assert.deepEqual(await data(),saved);
    assert((await page.textContent('#refine-summary')).includes('保留原模型'));
    await page.evaluate(()=>{
      const previous=api;
      window.released=false;
      api=async(...params)=>{
        const out=await previous(...params);
        await new Promise(resolve=>{window.finishTrial=resolve;});
        window.released=true;
        return out;
      };
    });
    await click('#refine-action');await page.waitForFunction(()=>!!window.finishTrial);
    await click('#clear');await page.evaluate(()=>window.finishTrial());
    await page.waitForFunction(()=>window.released);
    assert(await cleared());
    assert(await page.evaluate(()=>!Object.keys(photos).length && !downloads.size && !fitJob &&
      !localStorage.length && !sessionStorage.length));
  }
  assert.deepEqual(issues,[]);
  await page.close();
  console.log(width,'Refined and original meshes, ruler, comparison, local ZIP and clearing passed.');
}
(async()=>{
  if(!process.env.CHROMIUM_EXECUTABLE)throw Error('Set CHROMIUM_EXECUTABLE');
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE,
    args:process.env.WEBGL?['--enable-unsafe-swiftshader','--use-angle=swiftshader']:['--disable-webgl']});
  try{for(const width of (process.env.WEBGL?[1366]:[320,390,1366]))await run(browser,width);}
  finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
