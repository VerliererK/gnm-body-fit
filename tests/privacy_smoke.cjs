// Exercise clear, including a late fit response and an unavailable generic mesh.
'use strict';
const {chromium}=require(process.env.PLAYWRIGHT_CORE||'playwright-core');
const {join}=require('node:path');
const assert=require('node:assert/strict');
const origin='http://127.0.0.1:'+(process.env.PORT||8765);
const base=join(__dirname,'..','examples','bodym');
async function run(browser,noTemplate){
  const page=await browser.newPage({viewport:{width:noTemplate?390:1366,height:860}});
  page.setDefaultTimeout(90000);
  const errors=[];
  page.on('pageerror',e=>errors.push(String(e)));
  page.on('request',r=>{
    const url=new URL(r.url());
    if(url.origin!==origin && !['blob:','data:'].includes(url.protocol))errors.push(url.origin);
  });
  await page.addInitScript(absent=>{
    const originalFetch=window.fetch.bind(window);
    const create=URL.createObjectURL, revoke=URL.revokeObjectURL;
    window.urls=new Set();
    URL.createObjectURL=(object)=>{
      const url=create.call(URL,object);window.urls.add(url);return url;
    };
    URL.revokeObjectURL=url=>{window.urls.delete(url);revoke.call(URL,url);};
    window.fetch=async (url,options)=>{
      if(absent && url==='/api/template')throw new Error('Test offline template');
      const response=await originalFetch(url,options);
      if(url==='/api/fit' && window.delayFit){
        const parsed=await response.json();
        window.pending=options.signal;
        // Mimic an operation whose last bytes were downloaded before the abort.
        return {ok:true,json:async()=>{
          await new Promise(resolve=>window.resumeFit=resolve);
          return parsed;
        }};
      }
      return response;
    };
  },noTemplate);
  const visible=s=>page.waitForSelector(s,{state:'visible'});
  const click=s=>page.locator(s).click();
  const frame=()=>page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
  async function checkEmpty(){
    await frame();
    const leftovers=await page.evaluate(()=>{
      const present=[];
      for(const id of ['front','side','weight','height']){
        if(document.getElementById(id).value)present.push(id);
      }
      if(current || retake.before || busy || fitJob || editing || Object.keys(photos).length ||
          Object.keys(segmentJobs).length || urls.size || downloads.size)present.push('session');
      if(viewer.torso.length || viewer.paths.slice || viewer.slice || viewer.positions || viewer.edges ||
          projectionView.slice || viewer.target.value || viewer.target.min || viewer.target.max ||
          viewer.hint.textContent || viewer.message.textContent)present.push('ruler data');
      if(viewer.dimension || Object.keys(viewer.lengths).length ||
          document.querySelector('[data-dimension]'))present.push('length guides');
      if(document.querySelector('.thumb[src], #overlay img[src], #retake img[src], #ruler polygon[points]'))present.push('image');
      if(document.querySelector('#ruler-height[aria-valuetext], #ruler-height[min], #ruler-height[max]'))present.push('range');
      for(const item of document.querySelectorAll('#ruler b, #retake td, #weight-check td, #status, #scale span, #selected')){
        if(item.textContent.trim())present.push(item.id||item.tagName);
      }
      if(!template){
        if(viewer.assets.body || viewer.height || viewer.width)present.push('mesh');
        const check=document.createElement('canvas'), ctx=check.getContext('2d');
        ctx.drawImage(document.getElementById('mesh'),0,0,64,64);
        if(ctx.getImageData(0,0,64,64).data.some(Boolean))present.push('pixels');
      }
      if(localStorage.length || sessionStorage.length)present.push('storage');
      return present;
    });
    assert.deepEqual(leftovers,[]);
    for(const s of ['#retake','#results','#ruler','#waiting'])assert(await page.locator(s).isHidden(),s);
  }
  await page.goto(origin);
  await page.waitForFunction(missing=>missing ? document.getElementById('status').className==='error' : !!template,noTemplate);
  await page.fill('#height','174');
  await page.fill('#weight','56.7');
  for(const key of ['front','side']){
    await page.setInputFiles('#'+key,join(base,key+'.png'));
    await visible('#'+key+'-box.loaded');
  }
  await click('#submit');await visible('#results');
  await click('#keep-result');
  await click('#ruler summary');
  await visible('#ruler-height[aria-valuetext]');
  await page.locator('#ruler-height').press('ArrowRight');
  await click('[data-tab=table]');
  await click('#all-values [data-key=arm_length]');
  await visible('svg[data-dimension=arm_length]');
  assert.equal(await page.evaluate(()=>urls.size),2);
  const [saved]=await Promise.all([page.waitForEvent('download'),click('#glb')]);
  assert.equal(await saved.failure(),null);
  await saved.delete();
  if(noTemplate){
    await click('#clear');
  }else{
    await page.evaluate(()=>window.delayFit=true);
    await click('#submit');
    await page.waitForFunction(()=>!!window.resumeFit);
    assert(await page.locator('#clear').isEnabled());
    await click('#clear');
    assert(await page.evaluate(()=>window.pending.aborted));
    await page.evaluate(()=>{window.resumeFit();delete window.resumeFit;});
  }
  await checkEmpty();
  await page.fill('#height','162');
  await page.setInputFiles('#front',join(base,'front.png'));
  await visible('#front-box.loaded');
  await page.evaluate(()=>window.dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true})));
  await checkEmpty();
  assert.deepEqual(errors,[]);
  console.log(noTemplate?'Missing template':'Late response','clear passed');
  await page.close();
}
(async()=>{
  if(!process.env.CHROMIUM_EXECUTABLE)throw Error('Please set CHROMIUM_EXECUTABLE.');
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE,
    args:process.env.WEBGL?['--enable-unsafe-swiftshader','--use-angle=swiftshader']:['--disable-webgl']});
  try{for(const missing of [false,true])await run(browser,missing);}
  finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
