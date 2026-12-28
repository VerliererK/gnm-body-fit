// Check the single-scan diagnostic and the physical location of each 3D path.
'use strict';
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const assert = require('node:assert/strict');
const { join } = require('node:path');
const { pathToFileURL } = require('node:url');
const { mkdirSync,readFileSync } = require('node:fs');
const root = join(__dirname,'..','outputs','samples','hsrd');
const source = JSON.parse(readFileSync(join(root,'case.json'),'utf8'));
const url = pathToFileURL(join(root,'case.html')).href;

async function inspect(browser,width){
  const page = await browser.newPage({ viewport:{width,height:970} });
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  page.on('request',r=>{if(r.url()!==url&&!r.url().startsWith('data:'))errors.push(r.url());});
  await page.goto(url);
  await page.locator('#layers button').first().waitFor();
  await page.evaluate(async()=>{for(const el of document.images) await el.decode();});
  const shot=async name=>{
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    if(process.env.SCREENSHOTS){
      mkdirSync(process.env.SCREENSHOTS,{recursive:true});
      await page.screenshot({ path:join(process.env.SCREENSHOTS,'scan-'+width+'-'+name+'.png'),fullPage:true });
    }
  };
  await shot('initial');
  assert.equal(await page.locator('#layers button').count(),5);
  assert.deepEqual(await page.locator('#layers button').allTextContents(),['50%','55%','60%','65%','67.5%']);
  assert.equal(await page.locator('.scan-images img').count(),2);
  await page.locator('#scan-context summary').click();
  const original=await page.locator('#scan-quality').innerText();
  assert(original.includes('99.59%'));
  for(const mode of ['both','height','both']){
    const entry=source.estimates[mode].rgb;
    await page.locator('[data-fit='+mode+']').click();
    assert((await page.locator('#scan-mean').innerText()).includes(entry.girth_mae_cm.toFixed(2)));
    assert.equal(original===await page.locator('#scan-quality').innerText(),mode==='both');
    for(let i=0;i<5;i++){
      await page.locator('#layers button').nth(i).click();
      const difference=entry.sections[i].girth_cm-source.reference[i].girth_cm;
      assert.equal(parseFloat(await page.locator('#scan-error').innerText()),Number(difference.toFixed(2)));
      const data=await page.evaluate(()=>[viewer.active,viewer.paths[viewer.active],viewer.height]);
      assert.equal(data[0],'layer'+i);
      const ring=data[1];
      const length=ring.reduce((s,[x,y,z],n)=>{
        const prev=ring[(n+ring.length-1)%ring.length];
        assert(Math.abs(y*100-entry.sections[i].height_cm)<.0002);
        return s+Math.hypot(x-prev[0],z-prev[2]);
      },0)*100;
      assert(Math.abs(length-entry.sections[i].girth_cm)<.003);
    }
  }
  await shot('highest');
  await page.locator('#primary [data-section=waist]').click();
  assert.equal(await page.evaluate(()=>viewer.active),'waist');
  await page.locator('#ruler summary').click();
  await page.waitForFunction(()=>viewer.active==='slice');
  await page.locator('#layers button').nth(1).click();
  assert.equal(await page.evaluate(()=>viewer.active),'layer1');
  assert.deepEqual(errors,[]);
  console.log('Offline scan comparison passed at '+width+' px');
  await page.close();
}
(async()=>{
  if(!process.env.CHROMIUM_EXECUTABLE)throw Error('Please set CHROMIUM_EXECUTABLE.');
  const browser=await chromium.launch({
    executablePath:process.env.CHROMIUM_EXECUTABLE,
    args:process.env.WEBGL?['--enable-unsafe-swiftshader','--use-angle=swiftshader']:['--disable-webgl']
  });
  try {
    for (const width of process.env.WEBGL?[1366]:[1366,390,320]) await inspect(browser,width);
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
