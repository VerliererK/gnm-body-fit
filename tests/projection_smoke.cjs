'use strict';
// Compare the read-only projected tapes and the GLB display. No third-party requests.
const {chromium}=require(process.env.PLAYWRIGHT_CORE||'playwright-core');
const {join}=require('node:path');
const {mkdirSync}=require('node:fs');
const assert=require('node:assert/strict');
const origin='http://127.0.0.1:'+(process.env.PORT||8765);
async function run(browser,width) {
  const page=await browser.newPage({viewport:{width,height:880}});
  const errors=[], requests=[];
  page.setDefaultTimeout(120000);
  page.on('pageerror',e=>errors.push(String(e)));
  page.on('request',r=>{
    const u=new URL(r.url());
    if(u.origin===origin)requests.push(u.pathname);
    else if(!['blob:','data:'].includes(u.protocol))errors.push(u.origin);
  });
  const click=key=>page.locator(key).first().click();
  const visible=key=>page.waitForSelector(key,{state:'visible'});
  const clickSite=k=>click('[data-location='+k+']');
  const blank=async()=>{
    assert(await page.locator('#project-view').isHidden());
    assert.equal(await page.evaluate(()=>projectionView.canvas.width*projectionView.canvas.height),1);
    assert.equal(await page.locator('#project-measurement').textContent(),'');
    assert.equal(await page.getAttribute('#photo-layer','aria-pressed'),'false');
  };
  async function inspect(tag){
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    if(process.env.SCREENSHOTS){
      mkdirSync(process.env.SCREENSHOTS,{recursive:true});
      await page.locator('.preview').screenshot({path:join(process.env.SCREENSHOTS,'inspect-'+width+'-'+tag+'.png')});
    }
  }
  async function signature(){
    await visible('#project-view');
    return page.evaluate(()=>{
      const ctx=projectionView.canvas.getContext('2d');
      const data=ctx.getImageData(0,0,1440,1280).data;
      let orange=0,teal=0,sum=0;
      for(let i=0;i<data.length;i+=4){
        if(data[i]===194 && data[i+1]===77 && data[i+2]===8)orange++;
        if(data[i]===0 && data[i+1]===117 && data[i+2]===103)teal++;
        sum+=data[i]+data[i+1]+data[i+2];
      }
      return {orange,teal,sum};
    });
  }
  await page.goto(origin);
  await page.waitForFunction(()=>!!template);
  const useScan=width!==320;
  await click(useScan?'#scan-example':'#example');
  await visible('#results');
  await click('[data-tab=overlay]');
  await visible('#overlay img');
  assert.equal(await page.locator('#photo-layer').isVisible(),useScan);
  await inspect('full');
  const signatures=[];
  for(const k of ['chest','waist','natural_waist','hip']){
    await clickSite(k);
    const actual=await page.textContent('#project-measurement');
    const [value,level]=await page.evaluate(key=>[current.data.measurements_cm[key],current.data.section_heights_cm[key]],k);
    assert(actual.includes(value.toFixed(1)+' cm') && actual.includes('離地 '+level.toFixed(1)+' cm'));
    const pixels=await signature();
    assert(pixels.orange>100 && pixels.teal>200);
    signatures.push(pixels.sum);
  }
  assert(new Set(signatures).size>=3);
  await click('#trunk-layer');
  const zoom=await signature();
  assert.notEqual(zoom.sum,signatures[3]);
  await inspect('zoom');
  if(useScan){
    await click('#photo-layer');
    const photo=await signature();
    assert(Math.abs(photo.sum-zoom.sum)>1000000);
    await inspect('photo');
    await click('#photo-layer');
    assert.deepEqual(await signature(),zoom);
    // Simulate a delayed preview decoder. A hidden tab must never retain a bitmap.
    await page.evaluate(()=>{
      const decode=projectionView.decode;
      const hold=new Promise(resolve=>{window.continueDecode=resolve;});
      projectionView.decode=async src=>{const image=await decode(src);await hold;return image;};
    });
    await click('#photo-layer');
  }
  await click('#project-model');
  await visible('#selected');
  assert.equal(await page.evaluate(()=>viewer.active),'hip');
  if(useScan){
    await page.evaluate(()=>window.continueDecode());
    await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
  }
  await blank();
  await click('[data-tab=overlay]');
  await visible('#project-view');
  assert.equal(await page.getAttribute('[data-location=hip]','aria-pressed'),'true');
  await clickSite('hip');
  await visible('#overlay img');
  await clickSite('waist');
  await click('#clear');
  await blank();
  assert.equal(requests.filter(x=>x==='/api/fit').length,1);
  assert.equal(requests.filter(x=>x==='/api/segment').length,2);
  assert.deepEqual(errors,[]);
  await page.close();
  console.log(width,'Projection, image toggle, original fit and clear passed');
}
(async()=>{
  if(!process.env.CHROMIUM_EXECUTABLE)throw Error('Please set CHROMIUM_EXECUTABLE.');
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE,
    args:process.env.WEBGL?['--enable-unsafe-swiftshader','--use-angle=swiftshader']:['--disable-webgl']});
  try{for(const width of (process.env.WEBGL?[1366]:[390,320,1366]))await run(browser,width);}
  finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
