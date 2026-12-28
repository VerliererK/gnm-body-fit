'use strict';
// Use an actual 3D mesh at a known inclination. No photos or generation API.
const {chromium}=require(process.env.PLAYWRIGHT_CORE||'playwright-core');
const {join,resolve}=require('node:path');
const {mkdirSync,mkdtempSync,readFileSync,rmSync}=require('node:fs');
const {tmpdir}=require('node:os');
const {execFileSync}=require('node:child_process');
const {pathToFileURL}=require('node:url');
const assert=require('node:assert/strict');
const root=resolve(__dirname,'..');
const origin='http://127.0.0.1:'+(process.env.PORT||8765);
const python=process.env.VENV_PYTHON||join(root,'.venv','bin','python');
function masks(){
  const result=execFileSync(python,['-c',`
import sys, base64, json
sys.path[:0]=['scripts','tests']
from test_perspective import capture, encode
print(json.dumps([base64.b64encode(encode(x)).decode() for x in capture()]))
`],{cwd:root});
  return JSON.parse(result).map((s,i)=>({
    name:'anon-'+i+'.png',mimeType:'image/png',buffer:Buffer.from(s,'base64')
  }));
}
async function downloaded(page,selector){
  const event=page.waitForEvent('download');
  await page.click(selector);
  return event;
}
async function checkOffline(browser,archive,data,glb,width){
  const tmp=mkdtempSync(join(tmpdir(),'body-perspective-'));
  try{
    // Read only the model and the self-contained viewer; nothing is executed by Python.
    execFileSync(python,['-c',`
import json,sys,zipfile
from pathlib import Path
with zipfile.ZipFile(sys.argv[1]) as z:
    assert len(z.namelist())==10
    for name in ('measurements.json','model.glb','viewer.html'):
        (Path(sys.argv[2])/name).write_bytes(z.read(name))
`,archive,tmp]);
    assert.deepEqual(JSON.parse(readFileSync(join(tmp,'measurements.json'))),data);
    assert(readFileSync(join(tmp,'model.glb')).equals(glb));
    const viewerPage=await browser.newPage({offline:true,viewport:{width,height:840}});
    const issues=[];
    viewerPage.on('pageerror',e=>issues.push(e.message));
    viewerPage.on('request',r=>{if(!r.url().startsWith('file:'))issues.push(r.url());});
    await viewerPage.goto(pathToFileURL(join(tmp,'viewer.html')).href);
    await viewerPage.waitForFunction(()=>!!viewer?.positions);
    assert.deepEqual(await viewerPage.evaluate(()=>payload.data),data);
    assert((await viewerPage.textContent('#warnings')).includes('透視校正已套用'));
    assert.equal(await viewerPage.evaluate(()=>document.documentElement.scrollWidth),width);
    assert.deepEqual(issues,[]);
    await viewerPage.close();
  }finally{rmSync(tmp,{recursive:true,force:true});}
}
async function run(browser,width,pair){
  const page=await browser.newPage({viewport:{width,height:880}});
  const issues=[],posts=[];
  page.setDefaultTimeout(60000);
  page.on('pageerror',e=>issues.push(String(e)));
  page.on('request',r=>{
    const u=new URL(r.url());
    if(u.origin!==origin && !['blob:','data:'].includes(u.protocol))issues.push(u.origin);
    if(r.method()==='POST')posts.push(u.pathname);
  });
  const wait=()=>page.waitForFunction(()=>!!current && !busy);
  const click=key=>page.locator(key).first().click();
  const detail=()=>page.evaluate(()=>current.data);
  const masksNow=()=>page.evaluate(()=>views.map(v=>photos[v].mask.toDataURL()));
  const clear=async()=>assert(await page.evaluate(()=>
    !current && !busy && !angleTrial.original && !angleTrial.corrected &&
    $('perspective').hidden && !$('perspective-summary').textContent &&
    !$('download-version').textContent && ![...document.querySelectorAll('#perspective td')].some(t=>t.textContent)
  ));
  const shot=async(id,name)=>{
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width);
    if(process.env.SCREENSHOTS){
      mkdirSync(process.env.SCREENSHOTS,{recursive:true});
      await page.locator(id).screenshot({path:join(process.env.SCREENSHOTS,'angle-'+width+'-'+name+'.png')});
    }
  };
  await page.goto(origin);await page.waitForFunction(()=>!!template);
  await clear();
  await page.fill('#height','170');await page.fill('#weight','64');
  await page.setInputFiles('#front',pair[0]);await page.setInputFiles('#side',pair[1]);
  await page.waitForFunction(()=>!$('submit').disabled);
  assert((await page.textContent('#status')).includes('俯拍'));
  await click('#swap');assert((await page.textContent('#status')).includes('放反'));
  await click('#swap');assert((await page.textContent('#status')).includes('俯拍'));
  const before=await masksNow();
  await click('#submit');await wait();
  const raw=await detail();
  assert.equal(raw.diagnostics.perspective.direction,'high');
  assert.equal(raw.diagnostics.perspective.applied,false);
  assert(await page.isVisible('#try-perspective'));
  assert(await page.isHidden('#perspective-sizes'));
  await shot('#perspective','offer');
  await click('#try-perspective');
  await page.waitForFunction(()=>!!angleTrial.corrected && !busy);
  const trial=await detail();
  assert(trial.diagnostics.perspective.applied);
  assert.notDeepEqual(trial.measurements_cm,raw.measurements_cm);
  assert.equal(await page.textContent('#state'),'校正版');
  assert((await page.textContent('#download-version')).includes('校正'));
  assert.equal(await page.evaluate(()=>current.capture_score),null);
  assert(await page.isVisible('#perspective-sizes'));
  for(const k of ['chest','waist','hip']){
    const [a,b]=await page.locator('[data-perspective-site="'+k+'"] td').allTextContents();
    assert.equal(a,raw.measurements_cm[k].toFixed(2));
    assert.equal(b,trial.measurements_cm[k].toFixed(2));
  }
  await shot('#perspective','trial');
  // Static tape from Python vs custom ruler in the original image frame.
  const delta=await page.evaluate(()=>{
    let max=0;
    for(const view of current.projection.views){
      if(!view.camera.warp)throw Error('No transform');
      for(const [k,arcs] of Object.entries(view.lines)){
        const ring={height_cm:current.data.section_heights_cm[k],
          path_xz_m:current.paths[k].map(p=>[p[0],p[2]])};
        const xy=projectionView.projectSlice(ring,view.camera);
        for(const sign of ['near','far']){
          if(xy[sign].length!==arcs[sign].length)throw Error('Tape split mismatch '+k);
          arcs[sign].forEach(([u,v],i)=>{
            const [x,y]=xy[sign][i];max=Math.max(max,Math.hypot(x-u,y-v));
          });
        }
      }
    }
    return max;
  });
  assert(delta<.012,'camera difference '+delta);
  await click('#ruler summary');
  await page.fill('#ruler-target','105.1');await click('#ruler-set');
  await click('#ruler-photo');await page.waitForSelector('#project-view:visible');
  assert((await page.textContent('#project-measurement')).includes('105.1 cm'));
  await shot('.preview','ruler');
  const archive=await downloaded(page,'#zip'),model=await downloaded(page,'#glb');
  assert.equal(archive.suggestedFilename(),'GNM-Body-Fit-perspective.zip');
  assert.equal(model.suggestedFilename(),'GNM-Body-Fit-perspective.glb');
  await checkOffline(browser,await archive.path(),trial,readFileSync(await model.path()),width);
  await click('#try-perspective');assert.deepEqual(await detail(),raw);
  const base=await downloaded(page,'#glb');
  assert.equal(base.suggestedFilename(),'GNM-Body-Fit.glb');
  assert(!readFileSync(await base.path()).equals(readFileSync(await model.path())));
  await click('#try-perspective');assert.deepEqual(await detail(),trial);
  assert.deepEqual(await masksNow(),before);
  assert.deepEqual(posts,['/api/segment','/api/segment','/api/fit','/api/fit']);
  await click('#keep-result');
  assert(await page.evaluate(()=>retake.before.data.diagnostics.perspective.applied && retake.before.capture_score===null));
  await page.fill('#weight','');await clear();
  assert(await page.evaluate(()=>!retake.before));
  await click('#submit');await wait();
  assert.equal((await detail()).inputs.weight_kg,null);
  // A trial that fails or is cancelled must not replace or restore a cleared result.
  if(width===390){
    const saved=await detail();
    await page.route('**/api/fit',r=>r.fulfill({status:400,json:{error:'此對照無法完成。'}}),{times:1});
    await click('#try-perspective');
    await page.waitForFunction(()=>!busy && $('status').className==='error');
    assert.deepEqual(saved,await detail());
    assert(await page.isVisible('#zip'));
    assert(await page.evaluate(()=>!angleTrial.corrected));
  }
  await page.evaluate(()=>{
    const original=api;
    window.released=false;
    api=async(...params)=>{
      const out=await original(...params);
      await new Promise(resolve=>{window.finishTrial=resolve;});
      window.released=true;
      return out;
    };
  });
  await click('#try-perspective');await page.waitForFunction(()=>!!window.finishTrial);
  await click('#clear');await page.evaluate(()=>window.finishTrial());
  await page.waitForFunction(()=>window.released);await clear();
  assert(await page.evaluate(()=>!Object.keys(photos).length && !downloads.size && !fitJob &&
    !localStorage.length && !sessionStorage.length));
  assert.deepEqual(issues,[]);
  await page.close();
  console.log(width,'Both models, mesh/ruler, offline ZIP, cancellation passed. Max projection difference',delta,'px');
}
(async()=>{
  if(!process.env.CHROMIUM_EXECUTABLE)throw Error('Set CHROMIUM_EXECUTABLE');
  const pair=masks();
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE,
    args:process.env.WEBGL?['--enable-unsafe-swiftshader','--use-angle=swiftshader']:['--disable-webgl']});
  try{for(const width of (process.env.WEBGL?[1366]:[320,390,1366]))await run(browser,width,pair);}
  finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
