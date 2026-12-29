// Some phones store the JPEG in sensor orientation and use EXIF to turn it
// upright. Exercise the same decoder as the file picker, using public data.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { chromiumArgs, sampleCheck } from './pages_support.mjs';

const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const base = process.argv[2] || 'http://127.0.0.1:8766/';
const site = new URL(base);
assert.ok(['localhost','127.0.0.1','verliererk.github.io'].includes(site.hostname));
const browser = await chromium.launch(chromiumArgs());
try {
    const page = await browser.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true,serviceWorkers:'block'});
    page.setDefaultTimeout(60000);
    const errors = [];
    page.on('pageerror',error=>errors.push(error.message));
    page.on('request',req=>{
        const url = new URL(req.url());
        if (url.protocol==='blob:') return;
        if (req.method()!=='GET' || req.postData() || url.origin!==site.origin ||
            !url.pathname.startsWith(site.pathname) || url.search || url.href.includes('test-phone') ||
            url.pathname.endsWith('.onnx')) errors.push(req.url());
    });
    await page.goto(base);
    const report = await page.evaluate(async ()=>{
        const { decode } = await import('./jobs.mjs');
        const jpeg = canvas=>new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',1));
        // One big-endian TIFF entry, Orientation (0x0112), in an APP1 segment.
        const tagged = (blob,orientation)=>new Blob([blob.slice(0,2),Uint8Array.of(
            0xff,0xe1,0,34, 69,120,105,102,0,0, 77,77,0,42,0,0,0,8,
            0,1, 1,18,0,3,0,0,0,1,0,orientation,0,0, 0,0,0,0,
        ),blob.slice(2)],{type:'image/jpeg'});
        const canvas = document.createElement('canvas');
        const ctx = canvas.getContext('2d');
        function pattern(w,h) {
            canvas.width = w;
            canvas.height = h;
            for (const [i,color] of ['#ff0000','#00ff00','#0000ff','#ffff00'].entries()) {
                ctx.fillStyle = color;
                ctx.fillRect((i%2)*w/2,(i>>1)*h/2,w/2,h/2);
            }
            return jpeg(canvas);
        }
        const pixels = c=>c.getContext('2d').getImageData(0,0,c.width,c.height).data;
        const w=96, h=64, input=await pattern(w,h), raw=pixels(await decode(input));
        const mismatches = [];
        for (let orientation=1; orientation<=8; orientation++) {
            const decoded = await decode(tagged(input,orientation));
            const swap = orientation>=5;
            if (decoded.width!==(swap?h:w) || decoded.height!==(swap?w:h)) throw Error('Wrong orientation size');
            const data = pixels(decoded);
            let count = 0;
            for (let y=0;y<h;y++) for (let x=0;x<w;x++) {
                const u=w-1-x, v=h-1-y;
                const [dx,dy]=[[x,y],[u,y],[u,v],[x,v],[y,x],[v,x],[v,u],[y,u]][orientation-1];
                const a=4*(y*w+x), b=4*(dy*decoded.width+dx);
                if (raw[a]!==data[b] || raw[a+1]!==data[b+1] || raw[a+2]!==data[b+2]) count++;
            }
            mismatches.push(count);
        }
        const large = await pattern(4032,3024);
        canvas.width=canvas.height=1;
        const portrait = await decode(tagged(large,6));
        const corner = portrait.getContext('2d').getImageData(40,40,1,1).data;
        const size = [portrait.width,portrait.height];
        portrait.width=portrait.height=1;

        // Store the two public silhouettes sideways in opposite directions.
        const photos = {};
        for (const view of ['front','side']) {
            const img = new Image();
            img.src = 'bodym-'+view+'.png';
            await img.decode();
            canvas.width = img.naturalHeight;
            canvas.height = img.naturalWidth;
            if (view==='front') ctx.setTransform(0,-1,1,0,0,canvas.height);
            else ctx.setTransform(0,1,-1,0,canvas.width,0);
            ctx.drawImage(img,0,0);
            const file = tagged(await jpeg(canvas),view==='front'?6:8);
            photos[view] = await new Promise(resolve=>{
                const reader = new FileReader();
                reader.onload = ()=>resolve(reader.result.split(',')[1]);
                reader.readAsDataURL(file);
            });
        }
        return {mismatches,size,corner:[...corner],photos};
    });
    assert.deepEqual(report.mismatches,Array(8).fill(0));
    assert.deepEqual(report.size,[1350,1800]);
    assert.ok(report.corner[2]>240 && report.corner[0]<10 && report.corner[1]<10);
    console.log('All eight EXIF orientations match pixel for pixel. A 4032 × 3024 test JPEG rotated to 1350 × 1800.');
    await page.locator('#height').fill('174');
    await page.locator('#weight').fill('56.7');
    for (const [view,encoded] of Object.entries(report.photos)) {
        await page.locator('#file-'+view).setInputFiles({
            name:'test-phone-'+view+'.jpg',mimeType:'image/jpeg',buffer:Buffer.from(encoded,'base64'),
        });
        await page.locator('#card-'+view+' .assessment').waitFor();
    }
    await page.locator('#build').click();
    await page.locator('#results').waitFor();
    await sampleCheck(page,[89.0,78.0,97.1]);
    assert.deepEqual(errors,[]);
    console.log('Sideways public JPEGs corrected, paired and fitted without a matting download.');
} finally {
    await browser.close();
}
