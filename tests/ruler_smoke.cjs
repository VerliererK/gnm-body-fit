// Exact ruler sections on local GLB files and on the fitted studio model.
'use strict';
const assert=require('node:assert/strict');
const {join,resolve}=require('node:path');
const {mkdirSync}=require('node:fs');
const {execFileSync}=require('node:child_process');
const {pathToFileURL}=require('node:url');
const {chromium}=require(process.env.PLAYWRIGHT_CORE||'playwright-core');
const root=resolve(__dirname,'..');
const fit=join(root,'outputs','fit');
const origin='http://127.0.0.1:'+(process.env.PORT||8765);
function reference(){
  // Use Python/SciPy on the same GLB independently. Test every millimetre,
  // including the stored half-centimetre rows and all intervening cuts.
  return JSON.parse(execFileSync(process.env.VENV_PYTHON||join(root,'.venv','bin','python'),['-c',`
import json
from pathlib import Path
import numpy as np
import trimesh
from gnm_model import body
from gnm_measure import torso_at
b=body()
out={}
for name in ('bodym_demo','bodym_height'):
    folder=Path('outputs/fit')/name
    mesh=trimesh.load(folder/'model.glb',process=False,force='mesh')
    rows=json.loads((folder/'torso.json').read_bytes())
    report=json.loads((folder/'measurements.json').read_bytes())
    low,high=(round(h*10) for h in report['ruler_range_cm'])
    assert 0<=10*rows[0]['height_cm']-low<=4 and 0<=high-10*rows[-1]['height_cm']<=4
    data=[]
    for step in range(low,high+1):
        ring=torso_at(b,np.asarray(mesh.vertices),step/1000)
        w,d=np.ptp(ring.points,axis=0)
        data.append([step/10,100*ring.area,100*w,100*d])
    out[name]=data
print(json.dumps(out))
`],{cwd:root,encoding:'utf8',env:{...process.env,PYTHONPATH:join(root,'scripts')}}));
}

async function run(browser,width,expected){
  const page=await browser.newPage({viewport:{width,height:970}});
  page.setDefaultTimeout(90000);
  const errors=[],requests=[];
  page.on('pageerror',e=>errors.push(e.message));
  page.on('request',r=>{
    const u=new URL(r.url());
    if(u.origin===origin)requests.push(u.pathname);
    else if(!['file:','data:','blob:'].includes(u.protocol))errors.push(r.url());
  });
  const click=s=>page.locator(s).first().click();
  const target=page.locator('#ruler-target');
  const slider=page.locator('#ruler-height');
  const section=()=>page.evaluate(()=>[viewer.active,viewer.slice.height_cm,viewer.slice.girth_cm]);
  const shot=async id=>{
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    if(process.env.SCREENSHOTS){
      mkdirSync(process.env.SCREENSHOTS,{recursive:true});
      await page.screenshot({path:join(process.env.SCREENSHOTS,'ruler-'+width+'-'+id+'.png'),fullPage:true});
    }
  };
  async function compare(name){
    const result=await page.evaluate(rows=>{
      let maximum=0;
      const first=rows[0][0],last=rows[rows.length-1][0];
      if(+viewer.slider.min!==first || +viewer.slider.max!==last ||
        viewer.sectionAt(first-.1) || viewer.sectionAt(last+.1))throw Error('Ruler range mismatch');
      for(const [h,g,w,d] of rows){
        const v=viewer.sectionAt(h);
        maximum=Math.max(maximum,Math.abs(v.girth_cm-g),Math.abs(v.width_cm-w),Math.abs(v.depth_cm-d));
        if(h!==v.height_cm || !Number.isFinite(maximum))throw Error('Missing level '+h);
      }
      if(viewer.sectionAt(-1)||viewer.sectionAt(400)||viewer.sectionAt(NaN))throw Error('Invalid section accepted');
      return maximum;
    },expected[name]);
    assert(result<.001,'Centimetre error '+result);
    console.log(name,expected[name].length,'ruler levels, maximum GLB difference',result,'cm');
  }
  const open=async()=>{
    await click('#ruler summary');
    await page.waitForFunction(()=>viewer.active==='slice');
    assert.equal(await slider.getAttribute('step'),'0.1');
  };
  const jump=async()=>{
    await target.fill('105.1');
    await target.press('Enter');
    const [mode,h,g]=await section();
    assert.equal(mode,'slice');assert.equal(h,105.1);
    assert.equal(await slider.inputValue(),'105.1');
    assert(await target.evaluate(e=>e.scrollWidth<=e.clientWidth+1));
    assert.equal(await page.innerText('#ruler-level'),'105.1 cm');
    assert.equal(await page.innerText('#ruler-girth'),g.toFixed(1)+' cm');
    assert(Math.abs(expected.bodym_demo.find(x=>x[0]===105.1)[1]-g)<.001);
    assert.equal(await page.evaluate(()=>new Set(viewer.paths.slice.map(p=>p[1])).size),1);
    assert.equal(await page.evaluate(()=>viewer.paths.slice[0][1]),1.051);
    for(const value of ['','0','260','105.12']){
      await target.fill(value);await click('#ruler-set');
      assert.equal(await target.getAttribute('aria-invalid'),'true');
      assert((await page.innerText('#ruler-message')).length>0);
      assert.deepEqual(await section(),[mode,h,g]);
    }
    await target.press('Escape');
    assert.equal(await target.inputValue(),'105.1');
    assert.equal(await page.innerText('#ruler-message'),'');
    await slider.press('ArrowRight');assert.equal(await target.inputValue(),'105.6');
    await slider.press('Shift+ArrowLeft');assert.equal(await target.inputValue(),'105.5');
    await target.fill('105.1');await click('#ruler-set');
    assert.deepEqual(await section(),[mode,h,g]);
  };
  await page.goto(pathToFileURL(join(fit,'bodym_demo','viewer.html')).href);
  await open();await compare('bodym_demo');await jump();await shot('file');
  assert(await page.locator('#ruler-photo').isHidden());
  await page.goto(pathToFileURL(join(root,'outputs','samples','bodym','comparison.html')).href);
  await open();await jump();
  const before=await section();
  await click('[data-input=height]');
  await compare('bodym_height');
  assert.equal(await target.inputValue(),'105.1');
  assert.notEqual((await section())[2],before[2]);
  await click('[data-input=both]');
  assert.deepEqual(await section(),before);
  await page.goto(origin);
  await click('#example');
  await page.waitForSelector('#results:visible');
  await open();await jump();await shot('studio');
  const level=await section();
  await click('#ruler-photo');
  await page.waitForSelector('#project-view:visible');
  assert.equal(await page.getAttribute('[data-location=slice]','aria-pressed'),'true');
  assert((await page.innerText('#project-measurement')).includes('105.1 cm'));
  await click('#trunk-layer');
  await shot('overlay');
  const d=await page.evaluate(()=>{
    let delta=0;
    for(const view of current.projection.views){
      for(const [site,arcs] of Object.entries(view.lines)){
        const ring={height_cm:current.data.section_heights_cm[site],path_xz_m:current.paths[site].map(p=>[p[0],p[2]])};
        const projected=projectionView.projectSlice(ring,view.camera);
        for(const key of ['near','far']){
          if(projected[key].length!==arcs[key].length)throw Error('Missing vertex in '+site);
          arcs[key].forEach(([x,y],i)=>{
            const [u,v]=projected[key][i];delta=Math.max(delta,Math.hypot(x-u,y-v));
          });
        }
      }
    }
    return delta;
  });
  assert(d<.01,'Camera mismatch '+d+' px');
  await click('#project-model');
  assert.deepEqual(await section(),level);
  assert.equal(requests.filter(s=>s==='/api/fit').length,1);
  await click('#clear');
  assert(await page.evaluate(()=>!viewer.slice && !viewer.positions && !viewer.edges && !viewer.limits &&
    !projectionView.slice && !viewer.target.value && !viewer.target.min && !viewer.target.max &&
    !viewer.hint.textContent && !viewer.message.textContent));
  assert.deepEqual(errors,[]);
  await page.close();
  console.log(width,'Offline/online exact ruler and camera projection passed');
}
(async()=>{
  if(!process.env.CHROMIUM_EXECUTABLE)throw Error('Please set CHROMIUM_EXECUTABLE.');
  const expected=reference();
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE,
    args:process.env.WEBGL?['--enable-unsafe-swiftshader','--use-angle=swiftshader']:['--disable-webgl']});
  try{for(const width of process.env.WEBGL?[1366]:[1366,320,390])await run(browser,width,expected);}
  finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
