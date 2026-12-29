// Check paired camera, weight and retake conditions and offline assets.
'use strict';
const {chromium}=require(process.env.PLAYWRIGHT_CORE||'playwright-core');
const {join}=require('node:path');
const {pathToFileURL}=require('node:url');
const {readFileSync,mkdirSync}=require('node:fs');
const assert=require('node:assert/strict');
const folder=join(__dirname,'..','outputs','evaluation','photo');
const pageURL=process.argv[2]||pathToFileURL(join(folder,'guide.html')).href;
const json=name=>JSON.parse(readFileSync(join(folder,name+'.json'),'utf8'));
const camera=json('camera').cases;
async function check(browser,width){
  const page=await browser.newPage({viewport:{width,height:965}});
  const failures=[];
  page.on('pageerror',e=>failures.push(e.message));
  page.on('console',m=>{if(m.type()==='error')failures.push(m.text());});
  page.on('request',r=>{if(!r.url().startsWith('data:')&&r.url()!==pageURL)failures.push(r.url());});
  await page.goto(pageURL);
  await page.waitForSelector('#factors button');
  const shot=async k=>{
    await page.evaluate(async()=>{for(const im of document.images)await im.decode();});
    if(process.env.SCREENSHOTS){
      mkdirSync(process.env.SCREENSHOTS,{recursive:true});
      await page.screenshot({path:join(process.env.SCREENSHOTS,'guide-'+width+'-'+k+'.png'),fullPage:true});
    }
  };
  const fits=async()=>assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  const text=async selector=>page.locator(selector).textContent();
  const pick=async (id,key)=>page.click('#'+id+' [data-value="'+key+'"]');
  await shot('start');
  assert.equal(await text('#change'),camera.side_10.macro_change_cm.toFixed(2));
  await page.click('#tape summary');
  await page.click('#grid summary');
  await page.click('#camera-all summary');
  await page.click('#repeat-detail summary');
  await pick('factors','roll');
  await pick('conditions','roll_6');
  assert.equal(await text('#change'),camera.roll_6.macro_change_cm.toFixed(2));
  await fits();
  for(const [split,sign,mode,flag] of [
    ['testB','under','height','all'],
    ['testA','over','height_weight','pose_or_calibration'],
  ]){
    await pick('split',split);
    await pick('sign',sign);
    const row=json('weight_offsets_'+split).offsets.at(-1);
    await pick('kg',row.absolute_kg);
    assert.equal(await text('#mae'),row[sign].macro_mae_cm.toFixed(2));
    await pick('repeat-split',split);
    await pick('repeat-input',mode);
    await pick('repeat-warnings',flag);
    const group=json('retake_'+split)[mode][flag];
    assert.ok((await text('#repeat-count')).startsWith(group.people+' 人'));
    assert.equal(await text('#repeat-errors tr:first-child td:first-of-type'),group.baseline_mae_cm.toFixed(2));
    await fits();
  }
  const sample=json('retake_case');
  const quality=json('quality_testB');
  for(const mode of ['height','recorded']){
    await pick('selection-input',mode);
    for(const direction of ['front','side','both']){
      await pick('swap-view',direction);
      const run=sample.modes[mode][direction];
      assert.equal(await text('#case-table tr.active td:nth-child(3)'),run.mae_cm.toFixed(2));
      assert.equal(await page.locator('#case-next').getAttribute('src'),'data:image/png;base64,'+run.overlay);
      const sel=quality.selection[direction][mode];
      assert.equal(await text('#selection-testB tr.active td:nth-child(3)'),sel.disagreement.mae_cm.toFixed(2));
      assert.equal(await text('#selection-testB tr.active td:nth-child(2)'),sel.random_mae_cm.toFixed(2));
      const correct=(run.score<sample.modes[mode].original.score)===(run.mae_cm<sample.modes[mode].original.mae_cm);
      assert.equal((await text('#case-answer')).includes('反而'),!correct);
      await fits();
    }
  }
  await shot('details');
  if(width===1366&&process.env.GUIDE_PDF){
    await pick('factors','side');
    await pick('conditions','side_10');
    await pick('split','testB');
    await pick('kg',2);
    await pick('repeat-split','testB');
    await pick('repeat-warnings','pose_or_calibration');
    await page.pdf({path:process.env.GUIDE_PDF,format:'A4',printBackground:true,margin:{top:'11mm',bottom:'11mm',left:'12mm',right:'12mm'}});
  }
  assert.deepEqual(failures,[]);
  console.log('Paired guide checks passed at '+width+' px');
  await page.close();
}
(async()=>{
  if(!process.env.CHROMIUM_EXECUTABLE)throw Error('Please set CHROMIUM_EXECUTABLE.');
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE,args:['--disable-webgl']});
  try{for(const width of [1366,320])await check(browser,width);}
  finally{await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
