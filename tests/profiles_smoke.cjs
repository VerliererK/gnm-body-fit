// Verify the same numerical inputs, geometry, synchronization and original foregrounds.
'use strict';
const {chromium}=require(process.env.PLAYWRIGHT_CORE||'playwright-core');
const assert=require('node:assert/strict');
const {join}=require('node:path');
const {pathToFileURL}=require('node:url');
const {mkdirSync}=require('node:fs');
const screenshots=process.env.SCREENSHOTS;
const url=process.argv[2]||pathToFileURL(join(__dirname,'..','outputs','evaluation','photo','profiles.html')).href;
async function run(browser,width){
  const page=await browser.newPage({viewport:{width,height:930}});
  page.setDefaultTimeout(30000);
  const issues=[];
  page.on('pageerror',e=>issues.push(e.message));
  page.on('request',r=>{if(r.url()!==url)issues.push(r.url());});
  await page.goto(url);
  await page.waitForFunction(()=>document.querySelectorAll('#references tbody tr').length===6);
  const select=(id,key)=>page.click('#'+id+' [data-key="'+key+'"]');
  const screen=async name=>{
    if(screenshots)await page.screenshot({path:join(screenshots,'profiles-'+name+'-'+width+'.png'),fullPage:true});
  };
  const settled=async()=>page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(true)))));
  const check=async()=>{
    await settled();
    const data=await page.evaluate(()=>{
      const scales=[];
      viewers.forEach(v=>{v.onRender=o=>scales.push(o.scale);v.render();v.onRender=null;});
      const state=viewers.map(v=>[v.height,v.yaw,v.pitch,v.zoom,v.active]);
      const clipped=[...document.querySelectorAll('button,table,.person,.group,.source')].filter(n=>n.scrollWidth>n.clientWidth+1).map(n=>n.className);
      return {w:document.documentElement.scrollWidth,clipped,scales,state};
    });
    assert.equal(data.w,width);
    assert.deepEqual(data.clipped,[]);
    assert.deepEqual(data.state[0],data.state[1]);
    assert(data.scales[0]>0&&Math.abs(data.scales[0]-data.scales[1])<0.0002);
  };
  if(width===1366){
    const valid=await page.evaluate(async()=>{
      for(const entry of cases.groups.flatMap(g=>g.people)){
        const bytes=await crypto.subtle.digest('SHA-256',unpack(entry));
        const hex=[...new Uint8Array(bytes)].map(x=>x.toString(16).padStart(2,'0')).join('');
        if(hex!==entry.sha256)return false;
      }
      return true;
    });
    assert(valid);
  }
  const expected=[[165.5,63.3],[168,56.8],[164,54]];
  for(let i=0;i<3;i++){
    await select('cohort',i);
    await check();
    assert.deepEqual(await page.evaluate(()=>[cases.groups[group].height,cases.groups[group].weight]),expected[i]);
    assert(await page.evaluate(()=>viewers.every(v=>Math.abs(v.height*100-cases.groups[group].height)<.0001)));
    if(!i)await screen('overview');
    for(const site of ['waist','chest','hip']){
      await select('sites',site);await check();
      assert(await page.evaluate(k=>viewers.every(v=>v.active===k),site));
      assert.equal(await page.locator('#references tr.current').count(),2);
      const difference=await page.evaluate(()=>{
        const [a,b]=members();
        const model=b.cm[site]-a.cm[site],scan=b.scan[site]-a.scan[site];
        return [Math.sign(model*scan),model,document.querySelector('#geometry tr td:last-child').textContent];
      });
      const text=await page.locator('#finding').textContent();
      assert.equal(text.includes('判反'),difference[0]<0);
      assert(Math.abs(parseFloat(difference[2].replace('−','-'))-difference[1])<.0051);
    }
    await select('modes','images');
    await page.waitForFunction(()=>[...document.querySelectorAll('.source img')].every(e=>e.complete&&e.clientHeight>50&&e.naturalWidth>0));
    await settled();
    const images=await page.evaluate(()=>[...document.querySelectorAll('.source img')].map(img=>{
      const a=img.getBoundingClientRect(),b=img.closest('.source').getBoundingClientRect();
      return [a.height,Math.abs(a.width-a.height*img.naturalWidth/img.naturalHeight),a.left>=b.left&&a.right<=b.right];
    }));
    assert.equal(images.length,4);
    assert(images.every(([h,d,inside])=>h===images[0][0]&&d<1.1&&inside),JSON.stringify(images));
    if(i===0)await screen('images');
    await select('modes','mesh');
  }
  await select('views','side');await select('scale','torso');
  await check();
  assert(await page.evaluate(()=>viewers.every(v=>v.zoom>2&&v.yaw===-Math.PI/2)));
  await page.locator('canvas').last().press('ArrowLeft');
  await check();
  const left=page.locator('canvas').first();
  await left.press('Home');await check();
  const b=await left.boundingBox();
  await page.mouse.move(b.x+b.width/2,b.y+b.height/2);
  await page.mouse.down();await page.mouse.move(b.x+b.width*.82,b.y+b.height*.69,{steps:3});await page.mouse.up();
  await check();
  assert(await page.evaluate(()=>viewers.every(v=>v.yaw>0&&v.pitch>0)));
  await page.locator('#references tr[data-key="waist"] button').first().click();
  await check();
  assert.equal(await page.evaluate(()=>site),'waist');
  assert.deepEqual(issues,[]);
  await page.close();
  console.log('All three matched pairs, six meshes and twelve silhouettes passed at',width);
}
(async()=>{
  if(!process.env.CHROMIUM_EXECUTABLE)throw Error('Set CHROMIUM_EXECUTABLE.');
  if(screenshots)mkdirSync(screenshots,{recursive:true});
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE,args:process.env.WEBGL?
    ['--enable-unsafe-swiftshader','--use-angle=swiftshader']:['--disable-webgl']});
  try{for(const width of process.env.WEBGL?[1366]:[1366,860,390,320])await run(browser,width);}
  finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
