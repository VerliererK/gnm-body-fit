'use strict';
// One known missing stripe on the licensed public silhouette. No external files or services.
const {chromium}=require(process.env.PLAYWRIGHT_CORE||'playwright-core');
const {join}=require('node:path');
const {readFileSync,mkdirSync}=require('node:fs');
const assert=require('node:assert/strict');
const origin='http://127.0.0.1:'+(process.env.PORT||8765);
const root=join(__dirname,'..','outputs');
const front=join(__dirname,'..','examples','bodym','front.png');
const reference=JSON.parse(readFileSync(join(root,'fit','bodym_demo','measurements.json'),'utf8'));
async function run(browser,width){
  const page=await browser.newPage({viewport:{width,height:width<700?740:920}});
  const errors=[],posts=[];
  page.setDefaultTimeout(120000);
  page.on('pageerror',err=>errors.push(String(err)));
  page.on('request',r=>{
    const u=new URL(r.url());
    if(u.origin!==origin && !['blob:','data:'].includes(u.protocol))errors.push(u.origin);
    if(r.method()==='POST')posts.push(u.pathname);
  });
  const click=q=>page.locator(q).first().click();
  const visible=q=>page.waitForSelector(q,{state:'visible'});
  const sample=()=>page.evaluate(()=>editing.ctx.getImageData(334,465,1,1).data[0]);
  const orange=()=>page.evaluate(()=>Array.from(paintCtx.getImageData(334,465,1,1).data));
  await page.goto(origin);await page.waitForFunction(()=>!!template);
  const source=await page.evaluate(async()=>{
    const img=await decodedImage('/sample/side.png');
    const dst=canvasFor(img.width,img.height);
    const ctx=dst.getContext('2d');
    ctx.drawImage(img,0,0);
    ctx.fillStyle='black';ctx.fillRect(332,365,5,166);
    return dst.toDataURL().split(',')[1];
  });
  await page.fill('#height','174');await page.fill('#weight','56.7');
  // Upload in the wrong order. The repair must only be offered after a swap.
  await page.setInputFiles('#front',{name:'split.png',mimeType:'image/png',buffer:Buffer.from(source,'base64')});
  await page.setInputFiles('#side',front);await visible('#swap');
  await click('#front-box .edit');await visible('#editor[open]');
  assert(await page.locator('#gap-preview').isHidden());
  await click('#editor [data-close]');await page.waitForFunction(()=>!editing);
  await click('#swap');await page.waitForFunction(()=>photos.side.gaps?.length===166);
  assert((await page.textContent('#status')).includes('預覽補縫'));
  await click('#side-box .edit');await visible('#gap-preview');
  assert.equal(await sample(),0);
  const before=await orange();
  await click('#gap-preview');await visible('#gap-accept');
  assert(await page.isDisabled('#apply') && await page.isDisabled('#erase'));
  assert.equal(await sample(),0);
  assert.deepEqual(await orange(),[255,139,26,255]);
  await click('#paint-larger');
  await page.selectOption('#inspect-area','waist');
  assert(await page.evaluate(()=>{
    const frame=viewport.getBoundingClientRect(),r=area.getBoundingClientRect();
    const x=r.left+334*r.width/area.width,y=r.top+405*r.height/area.height;
    return editing.checking && !editing.history.length &&
      frame.left<x && x<frame.right && frame.top<y && y<frame.bottom;
  }));
  await click('#compare-photo');assert(await page.isDisabled('#gap-accept'));
  assert.deepEqual(await orange(),[0,0,0,255]);
  await click('#compare-photo');assert.deepEqual(await orange(),[255,139,26,255]);
  assert(await page.evaluate(()=>$('editor').scrollWidth<=$('editor').clientWidth+1));
  if(process.env.SCREENSHOTS){
    mkdirSync(process.env.SCREENSHOTS,{recursive:true});
    await page.locator('#editor').screenshot({path:join(process.env.SCREENSHOTS,'gaps-'+width+'.png')});
  }
  assert(await page.evaluate(()=>$('editor').scrollHeight<=$('editor').clientHeight+1));
  await click('#gap-cancel');
  assert.deepEqual(await orange(),before);
  assert(await page.isDisabled('#undo'));
  await click('#gap-preview');await click('#gap-accept');
  assert.equal(await sample(),255);assert(await page.locator('#gap-preview').isHidden());
  await click('#undo');assert.equal(await sample(),0);
  // A manual edit invalidates a proposal until the original pixels are restored.
  await click('#paint-fit');
  await page.locator('#paint-area').click({position:{x:5,y:5}});
  assert(await page.locator('#gap-preview').isHidden());
  await click('#undo');await visible('#gap-preview');
  await click('#gap-preview');await click('#gap-accept');
  assert.equal(await sample(),255);
  assert.equal(await page.evaluate(()=>photos.side.mask.getContext('2d').getImageData(334,465,1,1).data[0]),0);
  assert.equal(posts.length,2);
  await click('#apply');
  await page.waitForFunction(()=>photos.side.source==='edited' && !editing);
  assert.equal(await page.evaluate(()=>photos.side.mask.getContext('2d').getImageData(334,465,1,1).data[0]),255);
  assert(!(await page.textContent('#status')).includes('預覽補縫'));
  await click('#submit');await visible('#results');
  const data=await page.evaluate(()=>current.data);
  assert.equal(data.inputs.side,'edited');
  assert.deepEqual(data.measurements_cm,reference.measurements_cm);
  assert.deepEqual(posts,['/api/segment','/api/segment','/api/segment','/api/fit']);
  await click('#clear');assert(await page.evaluate(()=>!Object.keys(photos).length && !editing));
  assert.deepEqual(errors,[]);
  await page.close();console.log(width,'Local gap repair, undo, swap and mesh match passed');
}
(async()=>{
  if(!process.env.CHROMIUM_EXECUTABLE)throw Error('Please set CHROMIUM_EXECUTABLE.');
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE,
    args:process.env.WEBGL?['--enable-unsafe-swiftshader','--use-angle=swiftshader']:['--disable-webgl']});
  try{for(const width of (process.env.WEBGL?[1366]:[390,320,1366]))await run(browser,width);}
  finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
