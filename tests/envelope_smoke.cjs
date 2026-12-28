// Exercise the offline and loopback versions of the public HSRD-100 comparison.
'use strict';
const {chromium}=require(process.env.PLAYWRIGHT_CORE||'playwright-core');
const {join}=require('node:path');
const {pathToFileURL}=require('node:url');
const {mkdirSync,readFileSync}=require('node:fs');
const assert=require('node:assert/strict');
const dir=join(__dirname,'..','outputs','evaluation','photo');
const study=JSON.parse(readFileSync(join(dir,'envelope_hsrd.json')));
const url=process.argv[2]||pathToFileURL(join(dir,'envelope.html')).href;
async function run(browser,width){
  const page=await browser.newPage({viewport:{width,height:960},offline:url.startsWith('file:')});
  const issues=[];
  page.on('pageerror',e=>issues.push(e.message));
  page.on('request',r=>{if(r.url()!==url)issues.push(r.url());});
  await page.goto(url);
  await page.waitForSelector('#chart polygon');
  const shot=async stage=>{
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width);
    assert.deepEqual(await page.evaluate(()=>[...document.querySelectorAll('table,button,section,.stat')].filter(el=>el.clientWidth+1<el.scrollWidth).map(el=>el.outerHTML.slice(0,30))),[]);
    if(process.env.SCREENSHOTS){
      mkdirSync(process.env.SCREENSHOTS,{recursive:true});
      await page.screenshot({path:join(process.env.SCREENSHOTS,'envelope-'+width+'-'+stage+'.png'),fullPage:true});
    }
  };
  assert.deepEqual(await page.evaluate(()=>data.study),study);
  assert.equal(await page.textContent('#ratio'),'60%');
  assert.equal(await page.locator('#rows tr').count(),5);
  assert.equal(await page.locator('#chart polyline').count(),6);
  assert.deepEqual(await page.locator('#stats strong').allTextContents(),['5.80','9.98','28.33']);
  assert.deepEqual(await page.locator('#rows tr').first().locator('td').allTextContents(),['29.54','29.48','29.24']);
  await shot('default');
  const reading=()=>page.textContent('#rows');
  const before=await reading();
  const edges=()=>page.locator('#chart polyline').evaluateAll(nodes=>nodes.map(node=>[...node.points].map(p=>p.x)));
  const original=await edges();
  await page.click('#zoom');
  const enlarged=await edges();
  for(let line=0;line<6;line++){
    assert.equal(original[line].length,16);
    for(let i=0;i<16;i++){
      const ref=original[line%2][i];
      assert(Math.abs(enlarged[line][i]-ref-5*(original[line][i]-ref))<.0003);
    }
  }
  assert.equal(await reading(),before);
  await page.click('#height');
  assert.deepEqual(await page.locator('#stats strong').allTextContents(),['5.37','8.66','22.61']);
  assert.notEqual(await reading(),before);
  assert.equal(await page.textContent('#ratio'),'60%');
  await page.click('#higher');
  assert.equal(await page.textContent('#ratio'),'61.25%');
  await page.locator('#range').press('End');
  assert(await page.isDisabled('#higher'));
  assert.equal(await page.textContent('#ratio'),'68.75%');
  await page.locator('#range').press('Home');
  assert(await page.isDisabled('#lower'));
  assert.equal(await page.textContent('#ratio'),'50%');
  await page.locator('#chart').click();
  assert.equal(await page.textContent('#ratio'),'60%');
  await shot('height');
  await page.click('#weight');
  assert.equal(await reading(),before);
  await page.click('#zoom');
  assert.deepEqual(await edges(),original);
  assert.deepEqual(issues,[]);
  console.log(width,'HSRD side curves, two input modes, 16 levels and display-only magnification passed.');
  await page.close();
}
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE,args:['--disable-webgl']});
  try{for(const width of [1366,780,390,320])await run(browser,width);}
  finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
