'use strict';
// 40 metadata and format combinations. No external photos, browser install or downloads.
const {chromium}=require(process.env.PLAYWRIGHT_CORE||'playwright-core');
const {execFileSync}=require('node:child_process');
const {mkdtempSync,rmSync}=require('node:fs');
const {join,resolve}=require('node:path');
const {tmpdir}=require('node:os');
const assert=require('node:assert/strict');
const origin='http://127.0.0.1:'+(process.env.PORT||8765);
const python=process.env.VENV_PYTHON||resolve(__dirname,'../.venv/bin/python');
function produce(dir){
  execFileSync(python,['-c',`
from pathlib import Path
import sys,pillow_heif
from PIL import Image,ImageDraw
pillow_heif.register_heif_opener()
im=Image.new("RGB",(224,416),"black")
pen=ImageDraw.Draw(im)
for rect in ((96,16,127,399),(80,80,143,224),(80,225,103,399),(120,225,143,399),
             (48,80,79,207),(144,80,191,111),(144,368,175,399)):
    pen.rectangle(rect,"white")
m=Image.Transpose
inverse=(None,m.FLIP_LEFT_RIGHT,m.ROTATE_180,m.FLIP_TOP_BOTTOM,m.TRANSPOSE,m.ROTATE_90,m.TRANSVERSE,m.ROTATE_270)
for code,method in enumerate(inverse,1):
    source=im if method is None else im.transpose(method)
    exif=Image.Exif()
    exif[274]=code
    exif[315]='not for export'
    for fmt,ext in (("PNG","png"),("JPEG","jpg"),("WEBP","webp"),("HEIF","heic"),("AVIF","avif")):
        source.save(Path(sys.argv[1])/f"{code}.{ext}",fmt,quality=99,exif=exif.tobytes())
`,dir]);
}
async function run(browser,dir){
  const page=await browser.newPage({viewport:{width:390,height:760}});
  page.setDefaultTimeout(45000);
  const errors=[],requests=[];
  page.on('pageerror',e=>errors.push(e.message));
  page.on('request',r=>{
    const u=new URL(r.url());
    if(u.origin!==origin && !['blob:','data:'].includes(u.protocol))errors.push(u.origin);
    if(r.method()==='POST')requests.push(u.pathname);
  });
  await page.goto(origin);await page.waitForFunction(()=>!!template);
  const mismatches=[];
  for(const kind of ['png','webp','jpg','heic','avif']){
    for(let i=1;i<=8;i++){
      const name=i+'.'+kind;
      await page.setInputFiles('#front',join(dir,name));
      await page.waitForFunction(()=>photos.front?.mask || errors.front);
      assert.equal(await page.evaluate(()=>errors.front || ''),'',name);
      await page.click('#front-box .edit');await page.waitForSelector('#editor[open]');
      const details=await page.evaluate(()=>{
        const {width,height}=editing.mask;
        const input=editing.original.data,mask=editing.ctx.getImageData(0,0,width,height).data;
        let diff=0;
        for(let p=0;p<input.length;p+=4)diff+=Number((input[p]>127)!==(mask[p]>127));
        return [photos.front.source,width,height,diff,
          ...[[56,168],[56,312],[112,32],[112,232],[160,384],[161,168]].map(([x,y])=>input[(y*width+x)*4]>127)];
      });
      const [source,w,h,d,...pattern]=details;
      if(source!=='mask' || w!==224 || h!==416 || d!==0 ||
        pattern.join(',')!=='true,false,true,true,true,false')mismatches.push([name,details]);
      await page.keyboard.press('Escape');await page.waitForFunction(()=>!editing);
      await page.click('#clear');
    }
  }
  assert.deepEqual(requests,Array(40).fill('/api/segment'));
  assert.deepEqual(errors,[]);
  assert.deepEqual(mismatches,[]);
  console.log('All 8 orientations × 5 formats align with the editor and binary mask.');
  await page.close();
}
(async()=>{
  if(!process.env.CHROMIUM_EXECUTABLE)throw Error('Please set CHROMIUM_EXECUTABLE.');
  const dir=mkdtempSync(join(tmpdir(),'gnm-orientation-'));
  try{
    produce(dir);
    const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE,args:['--disable-webgl']});
    try{await run(browser,dir);}finally{await browser.close();}
  }finally{rmSync(dir,{recursive:true,force:true});}
})().catch(e=>{console.error(e);process.exitCode=1;});
