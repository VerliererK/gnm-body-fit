'use strict';
// Only the bundled public silhouettes are loaded in this flow.
const {chromium}=require(process.env.PLAYWRIGHT_CORE||'playwright-core');
const {join}=require('node:path');
const {mkdirSync}=require('node:fs');
const assert=require('node:assert/strict');
const origin='http://127.0.0.1:'+(process.env.PORT||8765);
const sample=join(__dirname,'..','examples','bodym');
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
  await page.goto(origin);await page.waitForFunction(()=>!!template);
  const raw=await page.evaluate(async()=>{
    const img=await decodedImage('/sample/front.png');
    const buf=canvasFor(img.width,img.height);
    const ctx=buf.getContext('2d');
    ctx.drawImage(img,0,0);
    ctx.fillStyle='black';ctx.fillRect(0,0,buf.width,129);
    return buf.toDataURL().split(',')[1];
  });
  await page.fill('#height','174');
  await page.setInputFiles('#side',{name:'partial.png',mimeType:'image/png',buffer:Buffer.from(raw,'base64')});
  await page.setInputFiles('#front',join(sample,'side.png'));
  await page.waitForFunction(()=>!$('swap').hidden);
  await click('#swap');
  await page.waitForFunction(()=>$('status').textContent.includes('正面剪影的頭頂'));
  assert(!(await page.isDisabled('#submit')));
  await click('#front-box .edit');
  await page.waitForSelector('#editor[open]');
  const before=await page.evaluate(()=>editing.mask.toDataURL());
  const positions=[];
  for(const part of ['head','chest','waist','hip','feet']){
    await page.selectOption('#inspect-area',part);
    const info=await page.evaluate(()=>{
      const editor=$('editor'),v=$('paint-viewport');
      const r=$('paint-area').getBoundingClientRect(),vr=v.getBoundingClientRect();
      return {zoom:editing.zoom,pos:v.scrollTop,undo:editing.history.length,
        above:(vr.top-r.top)/r.height,below:(vr.bottom-r.top)/r.height,
        h:editor.scrollHeight-editor.clientHeight,w:editor.scrollWidth-editor.clientWidth};
    });
    assert(info.zoom>0 && info.undo===0,JSON.stringify(info));
    assert(info.w<=1 && info.h<=1,JSON.stringify(info));
    if(part==='head')assert(info.above<=129/960 && info.below>129/960,JSON.stringify(info));
    if(part==='feet')assert(info.below>=933/960,JSON.stringify(info));
    positions.push(info.pos);
    if(process.env.SCREENSHOTS && part==='head'){
      mkdirSync(process.env.SCREENSHOTS,{recursive:true});
      await page.locator('#editor').screenshot({path:join(process.env.SCREENSHOTS,'coverage-'+width+'.png')});
    }
    if(part==='chest')await click('#compare-photo');
  }
  assert(positions[0]<positions[2] && positions[2]<positions[4],JSON.stringify(positions));
  assert(await page.evaluate(()=>editing.preview));
  await click('#paint-fit');
  assert.deepEqual(await page.evaluate(()=>[editing.zoom,editing.history.length,viewport.scrollTop]),[0,0,0]);
  assert.equal(await page.evaluate(()=>editing.mask.toDataURL()),before);
  assert.equal(posts.length,2);
  await click('#editor [data-close]');await page.waitForFunction(()=>!editing);
  await click('#submit');await page.waitForSelector('#results');
  const msg=await page.evaluate(()=>current.data.diagnostics.capture_advice?.join(' '));
  assert.match(msg,/正面剪影的頭頂/);
  if(width<=900)await page.waitForFunction(()=>{
    const r=$('status').getBoundingClientRect();
    return r.top>=0 && r.top<18 && r.bottom<innerHeight;
  });
  await page.setInputFiles('#front',join(sample,'front.png'));
  await page.waitForFunction(()=>!!photos.front?.mask && !$('status').textContent.includes('剪影的頭頂'));
  assert(await page.isHidden('#results'));
  await click('#clear');
  assert.deepEqual(posts,['/api/segment','/api/segment','/api/fit','/api/segment']);
  if(width===320){
    // The wide frame has far more background than the portrait mask.
    await page.setInputFiles('#front',join(sample,'..','comfi','front.png'));
    await page.waitForFunction(()=>photos.front?.mask?.width===1280);
    await click('#front-box .edit');
    await page.waitForSelector('#editor[open]');
    await click('#compare-photo');
    for(const part of ['head','feet']){
      await page.selectOption('#inspect-area',part);
      const hit=await page.evaluate(part=>{
        const frame=viewport.getBoundingClientRect(),r=area.getBoundingClientRect();
        const {ctx,mask}=editing;
        const px=ctx.getImageData(0,0,mask.width,mask.height).data;
        let i=part==='head'?0:px.length-4;
        while(i>=0 && i<px.length && px[i]<128)i+=part==='head'?4:-4;
        if(i<0 || i>=px.length)return false;
        const x=r.left+((i/4)%mask.width+.5)*r.width/mask.width;
        const y=r.top+(Math.floor(i/4/mask.width)+.5)*r.height/mask.height;
        return editing.preview && !editing.history.length &&
          x>=frame.left && x<frame.right && y>=frame.top && y<frame.bottom;
      },part);
      assert(hit,part+' should be in view after zoom');
    }
    assert.equal(posts.length,5);
    await click('#editor [data-close]');
    await click('#clear');
  }
  assert.deepEqual(errors,[]);
  await page.close();console.log(width,'Partial view, editor navigation and alert removal passed');
}
(async()=>{
  if(!process.env.CHROMIUM_EXECUTABLE)throw Error('Please set CHROMIUM_EXECUTABLE.');
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE,
    args:process.env.WEBGL?['--enable-unsafe-swiftshader','--use-angle=swiftshader']:['--disable-webgl']});
  try{for(const width of (process.env.WEBGL?[1366]:[390,320,1366]))await run(browser,width);}
  finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
