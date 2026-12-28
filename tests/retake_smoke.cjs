// Exercise explicit, memory-only comparison using the two fixed public BodyM pairs.
'use strict';
const {chromium}=require(process.env.PLAYWRIGHT_CORE||'playwright-core');
const {join}=require('node:path');
const {readFileSync, mkdirSync}=require('node:fs');
const assert=require('node:assert/strict');
const origin='http://127.0.0.1:'+(process.env.PORT||8765);
const root=join(__dirname,'..','outputs');
const base=join(__dirname,'..','examples','bodym');
const study=JSON.parse(readFileSync(join(root,'evaluation','photo','retake_case.json'))).modes.recorded;
async function run(browser,width){
  const page=await browser.newPage({viewport:{width,height:860}});
  page.setDefaultTimeout(120000);
  const errors=[],requests=[];
  page.on('pageerror',e=>errors.push(String(e)));
  page.on('request',r=>{
    const u=new URL(r.url());
    if(u.origin===origin)requests.push(u.pathname);
    else if(!['blob:','data:'].includes(u.protocol))errors.push('Unexpected request '+u.origin);
  });
  const visible=id=>page.waitForSelector(id,{state:'visible'});
  const hidden=sel=>page.locator(sel).isHidden();
  const click=id=>page.click('#'+id);
  async function shot(label) {
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    if(process.env.SCREENSHOTS){
      mkdirSync(process.env.SCREENSHOTS,{recursive:true});
      await page.screenshot({fullPage:true,path:join(process.env.SCREENSHOTS,'retake-'+width+'-'+label+'.png')});
    }
  }
  async function upload(key,name){
    await page.setInputFiles('#'+key,join(base,name));
    await visible('#'+key+'-box.loaded .edit');
  }
  async function fit(name){
    await visible('#submit:enabled');
    await click('submit');
    await visible('#results');
    assert(await hidden('#comparison'));
    const values=await page.evaluate(()=>({m:current.data.measurements_cm,q:current.capture_score}));
    for(const k of ['chest','waist','hip'])assert(Math.abs(values.m[k]-study[name].cm[k])<.001);
    assert(Math.abs(values.q-study[name].score)<1e-6);
  }
  await page.goto(origin);
  await page.waitForSelector('#waiting[hidden]',{state:'attached'});
  await page.fill('#height','174');
  await page.fill('#weight','56.7');
  await upload('front','front.png');
  await upload('side','side.png');
  await fit('original');
  await visible('#retake-offer');
  const prior=await page.evaluate(()=>current.zip);
  await click('keep-result');
  await visible('#retake');
  assert(await hidden('#retake-offer'));
  assert(await hidden('#retake-pair'));
  assert.deepEqual(await page.evaluate(()=>Object.keys(retake.before).sort()),['capture_score','data','overlay','tokens','zip']);
  await shot('pinned');
  await click('retake-upload');
  await upload('side','second_side.png');
  assert(await hidden('#results'));
  assert(await hidden('#retake-pair'));
  await fit('side');
  await visible('#retake-pair');
  assert.match(await page.textContent('#retake-status'),/更換側面/);
  assert.match(await page.textContent('#retake-explain'),/前次的指標較低/);
  await click('retake-details summary');
  await page.evaluate(async()=>{for(const img of document.querySelectorAll('.retake-images img'))await img.decode();});
  await shot('side');
  assert.equal(await page.evaluate(()=>retake.before.zip===current.zip),false);
  const [saved]=await Promise.all([page.waitForEvent('download'),click('download-before')]);
  assert.equal(saved.suggestedFilename(),'GNM-Body-Fit-previous.zip');
  assert.equal(Buffer.compare(readFileSync(await saved.path()),Buffer.from(prior,'base64')),0);
  await saved.delete();
  await upload('front','second_front.png');
  assert(await hidden('#retake-pair'));
  assert.equal(await page.locator('#retake-pair td').first().textContent(),'');
  await fit('both');
  assert.match(await page.textContent('#retake-status'),/更換兩張/);
  for(const key of ['chest','waist','hip']){
    const cells=await page.locator('[data-retake='+key+'] td').allTextContents();
    assert(Math.abs(Number(cells[0])-study.original.cm[key])<.006);
    assert(Math.abs(Number(cells[1])-study.both.cm[key])<.006);
    assert(Math.abs(Number(cells[2])-study.both.cm[key]+study.original.cm[key])<.006);
  }
  await shot('both');
  assert.equal(requests.filter(x=>x==='/api/fit').length,3);
  assert(!requests.includes('/api/example-reference'));
  await click('end-retake');
  await visible('#keep-result');
  assert(await hidden('#retake'));
  assert.equal(await page.evaluate(()=>retake.before),null);
  assert.equal(await page.locator('.retake-images img[src]').count(),0);
  await click('keep-result');
  await page.fill('#weight','61');
  assert(await hidden('#retake'));
  assert(await hidden('#retake-offer'));
  assert.equal(await page.evaluate(()=>retake.before),null);
  assert.equal(await page.evaluate(()=>localStorage.length+sessionStorage.length),0);
  if(width===390){
    await page.fill('#weight','56.7');
    await fit('both');
    await click('keep-result');
    await click('clear');
    assert(await hidden('#retake'));
    assert.equal(await page.evaluate(()=>retake.before),null);
    await upload('front','front.png');
    await upload('side','side.png');
    // Move the two leg outlines apart only in a disposable test input.
    const widened=await page.evaluate(async()=>{
      const canvas=photos.side.mask;
      const ctx=canvas.getContext('2d');
      const copy=document.createElement('canvas');
      copy.width=canvas.width;copy.height=canvas.height;
      copy.getContext('2d').drawImage(canvas,0,0);
      const w=canvas.width,h=canvas.height;
      ctx.save();ctx.beginPath();ctx.rect(0,h*.54,w,h*.4);ctx.clip();ctx.globalCompositeOperation='lighten';
      ctx.drawImage(copy,Math.floor(h*.047),0);ctx.restore();
      return canvas.toDataURL().split(',')[1];
    });
    await page.setInputFiles('#side',{name:'altered.png',mimeType:'image/png',buffer:Buffer.from(widened,'base64')});
    await visible('#side-box.loaded .edit');
    await page.fill('#height','174');
    await visible('#submit:enabled');
    assert.match(await page.textContent('#status'),/小腿到膝蓋/);
    await click('submit');await visible('#results');
    assert.match(await page.textContent('#status'),/小腿到膝蓋/);
    assert.equal(await page.evaluate(()=>current.data.diagnostics.capture_advice.length),1);
    await shot('alignment');
    await click('keep-result');
    await click('example');await visible('#comparison');
    assert(await hidden('#retake'));
    assert(await hidden('#retake-offer'));
    assert.equal(await page.evaluate(()=>retake.before),null);
  }
  assert.deepEqual(errors,[]);
  console.log(width,'Verified previous ZIP, same-person retakes and reset.');
  await page.close();
}
(async()=>{
  if(!process.env.CHROMIUM_EXECUTABLE)throw Error('Please set CHROMIUM_EXECUTABLE.');
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE,
    args:process.env.WEBGL?['--enable-unsafe-swiftshader','--use-angle=swiftshader']:['--disable-webgl']});
  try{for(const width of [390,320,1366])await run(browser,width);}
  finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
