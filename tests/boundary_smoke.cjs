'use strict';
// Inspect the original matte without touching a pixel of the uploaded mask.
const {chromium}=require(process.env.PLAYWRIGHT_CORE||'playwright-core');
const {join}=require('node:path');
const {mkdirSync}=require('node:fs');
const assert=require('node:assert/strict');
const origin='http://127.0.0.1:'+(process.env.PORT||8765);
const samples=join(__dirname,'..','examples');
async function run(browser,width){
  const page=await browser.newPage({viewport:{width,height:width<700?740:920}});
  const errors=[],posts=[];
  page.setDefaultTimeout(90000);
  page.on('pageerror',err=>errors.push(String(err)));
  page.on('request',r=>{
    const u=new URL(r.url());
    if(u.origin!==origin && !['blob:','data:'].includes(u.protocol))errors.push(u.origin);
    if(r.method()==='POST')posts.push(u.pathname);
  });
  const click=q=>page.locator(q).first().click();
  const visible=q=>page.waitForSelector(q,{state:'visible'});
  const hidden=q=>page.locator(q).isHidden();
  const close=async()=>{await click('#editor [data-close]');await page.waitForFunction(()=>!editing);};
  const open=async v=>{await click('#'+v+'-box .edit');await visible('#editor[open]');};
  const mask=()=>page.evaluate(()=>editing.mask.toDataURL());
  const displayed=()=>page.evaluate(()=>area.toDataURL());
  const checkFrame=async()=>{
    await visible('#boundary-box');
    assert(await page.evaluate(()=>{
      // The draft can be restored to the original even while the accepted
      // mask is still hand-edited and has no review window.
      const expected=photos[editing.v].originalInfo;
      if(editing.basis!==expected || editing.boundary!==expected.boundary)return false;
      const [x,y,w,h]=expected.boundary;
      const a=area.getBoundingClientRect(),v=viewport.getBoundingClientRect();
      const b=$('boundary-box').getBoundingClientRect(),dialog=$('editor');
      return editing.zoom>=1 && editing.focusing && !editing.checking &&
        dialog.scrollWidth<=dialog.clientWidth+1 && dialog.scrollHeight<=dialog.clientHeight+1 &&
        $('boundary').getAttribute('aria-pressed')==='true' &&
        b.left>=v.left-1 && b.top>=v.top-1 && b.right<=v.right+1 && b.bottom<=v.bottom+1 &&
        Math.abs(a.left+x*a.width/area.width-b.left)<1 &&
        Math.abs(a.top+y*a.height/area.height-b.top)<1 &&
        Math.abs(w*a.width/area.width-b.width)<1 && Math.abs(h*a.height/area.height-b.height)<1;
    }),'The full review window must be visible in the original mask coordinates.');
  };
  await page.goto(origin);await page.waitForFunction(()=>!!template);
  await click('#real-example');await visible('#results');
  const baseline=await page.evaluate(()=>current.data.measurements_cm);
  const other=await page.evaluate(()=>photos.side.boundary);
  await open('front');
  const first=await mask(),rendered=await displayed();
  assert(await hidden('#boundary-box'));
  await click('#boundary');await checkFrame();
  assert(await page.evaluate(()=>editing.tool==='pan' && !editing.history.length));
  assert.equal(await displayed(),rendered,'No frame may be burned into the display.');
  assert.equal(await mask(),first);
  if(process.env.SCREENSHOTS){
    mkdirSync(process.env.SCREENSHOTS,{recursive:true});
    await page.locator('#editor').screenshot({path:join(process.env.SCREENSHOTS,'boundary-'+width+'.png')});
  }
  const overlayPosition=await page.locator('#paint-area').boundingBox();
  await click('#compare-photo');
  assert.deepEqual(await page.locator('#paint-area').boundingBox(),overlayPosition);
  assert(await hidden('#boundary-box'));assert.notEqual(await displayed(),rendered);
  await click('#compare-photo');await checkFrame();
  assert.deepEqual(await page.locator('#paint-area').boundingBox(),overlayPosition);
  await click('#boundary');assert(await hidden('#boundary-box'));
  assert.equal(await page.textContent('#paint-fit'),'1×');
  await click('#boundary');await page.selectOption('#inspect-area','hip');
  assert(await hidden('#boundary-box'));
  await click('#boundary');await checkFrame();await click('#paint-fit');
  assert(await hidden('#boundary-box'));assert.equal(await mask(),first);
  await close();assert(await page.evaluate(()=>!$('boundary-box').hasAttribute('style')));
  assert.deepEqual(await page.evaluate(()=>current.data.measurements_cm),baseline);
  assert.deepEqual(posts,['/api/segment','/api/segment','/api/fit']);
  // Swap first to prove the selected window travels with its own image.
  await click('#swap');await open('front');
  assert.deepEqual(await page.evaluate(()=>editing.boundary),other);
  await click('#boundary');await checkFrame();
  await close();await click('#swap');await open('front');
  await click('#boundary');await checkFrame();
  const middle=await page.locator('#boundary-box').boundingBox();
  await click('#erase');await page.mouse.click(middle.x+middle.width/2,middle.y+middle.height/2);
  assert(await hidden('#boundary'));assert(await hidden('#boundary-box'));assert.notEqual(await mask(),first);
  await click('#undo');await visible('#boundary');assert.equal(await mask(),first);
  await click('#boundary');await checkFrame();await click('#apply');
  await page.waitForFunction(()=>!editing && photos.front.source==='ppmattingv2');
  assert.deepEqual(posts,['/api/segment','/api/segment','/api/fit']);
  assert(await page.evaluate(()=>photos.front.revision===photos.front.originalInfo.revision));
  await open('front');await click('#boundary');await checkFrame();await click('#erase');
  const frame=await page.locator('#boundary-box').boundingBox();
  await page.mouse.click(frame.x+frame.width/2,frame.y+frame.height/2);
  await click('#apply');
  await page.waitForFunction(()=>!editing && photos.front.source==='edited');
  assert.notEqual(await page.evaluate(()=>photos.front.mask.toDataURL()),first);
  await open('front');assert(await hidden('#boundary'));
  await click('#original');await click('#boundary');await checkFrame();
  assert(await page.evaluate(()=>photos.front.source==='edited' && !photos.front.boundary));
  await click('#undo');assert(await hidden('#boundary'));
  await click('#original');await click('#apply');
  await page.waitForFunction(()=>!editing && photos.front.source==='ppmattingv2');
  assert(await page.evaluate(()=>photos.front.revision===photos.front.originalInfo.revision));
  assert.equal(await page.evaluate(()=>photos.front.mask.toDataURL()),first);
  await click('#submit');await visible('#results');
  assert.deepEqual(await page.evaluate(()=>current.data.measurements_cm),baseline);
  assert.deepEqual(posts,['/api/segment','/api/segment','/api/fit','/api/segment','/api/segment','/api/fit']);
  await click('#clear');
  await page.setInputFiles('#front',join(samples,'hsrd','front.jpg'));
  await open('front');await click('#boundary');await checkFrame();await close();
  await page.setInputFiles('#front',join(samples,'bodym','front.png'));
  await page.waitForFunction(()=>photos.front?.source==='mask');await open('front');
  assert(await hidden('#boundary'));assert(await hidden('#boundary-box'));await close();
  await click('#clear');
  assert(await page.evaluate(()=>!Object.keys(photos).length && !editing && area.width===1));
  assert.deepEqual(errors,[]);
  await page.close();console.log(width,'Boundary inspection, swap, apply, undo and original mesh match passed');
}
(async()=>{
  if(!process.env.CHROMIUM_EXECUTABLE)throw Error('Please set CHROMIUM_EXECUTABLE.');
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE,
    args:process.env.WEBGL?['--enable-unsafe-swiftshader','--use-angle=swiftshader']:['--disable-webgl']});
  try{for(const width of (process.env.WEBGL?[1366]:[320,390,1366]))await run(browser,width);}
  finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
