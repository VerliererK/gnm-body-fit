// Serve over loopback or open the self-contained page. A shoulder convention
// changes the reference only, a weight toggle replaces the fitted geometry.
'use strict';
const { chromium }=require(process.env.PLAYWRIGHT_CORE||'playwright-core');
const assert=require('node:assert/strict');
const { join }=require('node:path');
const { pathToFileURL }=require('node:url');
const { mkdirSync,readFileSync }=require('node:fs');
const root=join(__dirname,'..','outputs','evaluation','photo');
const source=JSON.parse(readFileSync(join(root,'comfi.json'),'utf8'));
const url=process.argv[2]||pathToFileURL(join(root,'comfi.html')).href;
async function check(browser,width){
  const page=await browser.newPage({viewport:{width,height:980}});
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  page.on('request',r=>{if(r.url()!==url&&!r.url().startsWith('data:'))errors.push(r.url());});
  page.on('console',m=>{if(m.type()==='error')errors.push(m.text());});
  await page.goto(url);
  await page.waitForSelector('#length-table tr');
  await page.evaluate(async()=>{for(const im of document.images)await im.decode();});
  const text=s=>page.locator(s).innerText();
  const click=(key,value)=>page.locator('[data-'+key+'='+value+']').click();
  const shot=async name=>{
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    if(process.env.SCREENSHOTS){
      mkdirSync(process.env.SCREENSHOTS,{recursive:true});
      await page.screenshot({path:join(process.env.SCREENSHOTS,'motion-'+width+'-'+name+'.png'),fullPage:true});
    }
  };
  await shot('entry');
  assert.equal(await page.locator('#frames img').count(),4);
  assert.equal(await page.getAttribute('#frames','data-show'),'photo');
  for(const layer of ['mask','overlay','photo']){
    await click('image',layer);
    assert.equal(await page.getAttribute('#frames','data-show'),layer);
    assert.equal(await page.getAttribute('[data-image='+layer+']','aria-pressed'),'true');
  }
  await page.locator('#motion-details summary').click();
  assert.equal(await page.locator('#method-table tr').count(),5);
  assert.equal(await page.locator('#group-table tr').count(),8);
  const height=source.example.predictions_cm.height;
  const table=await text('#length-table');
  for(const mode of ['height','height_weight']){
    await click('fit',mode);
    const model=source.example.predictions_cm[mode];
    const expected=await page.evaluate(()=>[data.inputs,metrics.upper_arm_length]);
    assert.equal(expected[1],model.upper_arm_length);
    assert.equal(expected[0].weight_kg,mode==='height'?null:62);
    assert.equal(await page.evaluate(()=>data.inputs.front),'ppmattingv2');
    await page.evaluate(()=>{window.originalMesh=viewer.assets.body;});
    for (const ref of ['supplied','markers','supplied']){
      await click('ref',ref);
      const r=ref==='markers'?source.example.marker_shoulder_cm:source.example.reference_cm;
      const group=ref==='markers'?source.shoulder_sensitivity:source;
      assert.equal(await page.evaluate(()=>viewer.assets.body===window.originalMesh),true);
      const mae=source.primary_segments.reduce((a,k)=>a+Math.abs(model[k]-r[k]),0)/4;
      assert.equal(await text('#individual'),mae.toFixed(2));
      assert.equal(await text('#cohort'),group.modes[mode].four_segments_mae_cm.toFixed(2));
      for(const k of Object.keys(height)){
        const row=' tr[data-value='+k+'] td';
        const [refCell,est,diff]=await page.locator('#length-table'+row).allTextContents();
        assert.equal(refCell,r[k].toFixed(2));
        assert.equal(est,model[k].toFixed(2));
        assert(Math.abs(Number(diff)-model[k]+r[k])<=.00501);
        const [metric]=await page.locator('#group-table'+row).allTextContents();
        assert.equal(metric,group.modes[mode].measurements[k].mae.toFixed(2));
      }
    }
  }
  assert.equal(await text('#length-table'),table);
  await click('image','overlay');
  await click('ref','markers');
  await shot('alternate');
  await page.locator('#primary [data-section=hip]').click();
  await page.waitForFunction(()=>viewer.active==='hip');
  await page.locator('#ruler summary').click();
  await page.waitForFunction(()=>viewer.active==='slice');
  await click('fit','height');
  assert.equal(await page.evaluate(()=>viewer.active),'slice');
  assert.deepEqual(errors,[]);
  console.log('COMFI photo, references and mesh passed at '+width+' px');
  await page.close();
}
(async()=>{
  if(!process.env.CHROMIUM_EXECUTABLE)throw Error('Please set CHROMIUM_EXECUTABLE.');
  const browser=await chromium.launch({
    executablePath:process.env.CHROMIUM_EXECUTABLE,
    args:process.env.WEBGL?['--enable-unsafe-swiftshader','--use-angle=swiftshader']:['--disable-webgl']
  });
  try{
    for(const width of process.env.WEBGL?[1366]:[1366,800,390,320])await check(browser,width);
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
