// Exercise failures only in a disposable Chromium profile served from loopback.
// The fixture reads the public build without rewriting files or contacting Pages.
import assert from 'node:assert/strict';
import { createReadStream } from 'node:fs';
import { readFile, stat } from 'node:fs/promises';
import { createServer } from 'node:http';
import { createRequire } from 'node:module';
import { extname, join } from 'node:path';
import { chromiumArgs, sampleCheck } from './pages_support.mjs';

const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const root = process.argv[2] || 'outputs/samples/pages';
const source = await readFile(join(root,'sw.js'),'utf8');
const entry = key => JSON.parse(source.split('\n').find(line=>line.startsWith('const '+key+' = ')).split(' = ')[1].slice(0,-1));
const files = entry('shell'), assets = entry('binaries'), bundles = entry('bundles');
const parts = name => bundles[name].parts.map(key=>assets[key].url);
const body = parts('body'), matte = parts('matte');
const models = Object.values(assets).map(item=>item.url);
const allowed = new Set([...files,...models,'sw.js']);
const types = {'.js':'text/javascript','.mjs':'text/javascript','.css':'text/css','.html':'text/html',
    '.svg':'image/svg+xml','.png':'image/png','.wasm':'application/wasm','.webmanifest':'application/manifest+json'};
const errors = [], requests = [];
const prefix = '/gnm-body-fit/';
let failure, update, paused, aborted;
const app = createServer(async (req,res) => {
    try {
        const url = new URL(req.url,'http://localhost');
        const name = url.pathname.slice(prefix.length) || 'index.html';
        if (req.method !== 'GET' || !url.pathname.startsWith(prefix) || !allowed.has(name) ||
            !/^[\w.-]+$/.test(name) || url.search && !['?lang=zh-TW','?lang=en'].includes(url.search)) {
            errors.push('Unexpected request '+req.method+' '+req.url);
            return res.writeHead(404).end();
        }
        const path = join(root,name);
        res.setHeader('Content-Type', types[extname(name)] || 'application/octet-stream');
        res.setHeader('Cache-Control','no-store');
        if (name==='sw.js') return res.end(update ? source.replace(/const revision = '[a-z0-9]+';/,"const revision = 'update2';") : source);
        if (name==='front.svg' && failure==='wrong-shell') return res.end('<svg></svg>');
        if (models.includes(name)) requests.push(name);
        if (name===body[2] && failure==='stall') {
            paused = true;
            res.on('close',()=>{aborted = true;});
            res.write('a');
            return;
        }
        if (name===matte[1] && failure==='offline') return res.writeHead(503).end();
        if (name===assets.simd.url && failure==='broken') {
            const bytes = await readFile(path);
            bytes[0] ^= 1;
            return res.end(bytes);
        }
        res.setHeader('Content-Length',(await stat(path)).size);
        const stream = createReadStream(path);
        stream.on('error',err=>res.destroy(err));
        res.on('close',()=>stream.destroy());
        stream.pipe(res);
    } catch (err) {
        errors.push(err.message);
        res.destroy();
    }
});
await new Promise(resolve=>app.listen(0,'127.0.0.1',resolve));
const base = 'http://127.0.0.1:'+app.address().port+prefix;
const browser = await chromium.launch(chromiumArgs());
try {
    const context = await browser.newContext({viewport:{width:360,height:640},isMobile:true,hasTouch:true});
    const open = async lang => {
        const tab = await context.newPage();
        tab.setDefaultTimeout(20000);
        tab.on('pageerror',err=>errors.push(err.message));
        await tab.goto(base+'?lang='+lang);
        await tab.waitForFunction(()=>!!navigator.serviceWorker.controller);
        return tab;
    };
    let page = await open('zh-TW');
    const el = id=>page.locator('#'+id);
    const click = id=>el(id).click();
    const check = async () => {
        await click('offline');
        await page.waitForFunction(()=>{
            const button = document.getElementById('prepare');
            return button && (button.hidden || !button.disabled);
        });
    };
    const ready = () => page.waitForFunction(()=>/已備妥|Ready/.test(document.getElementById('offline-state')?.textContent));
    const resume = () => page.waitForFunction(()=>{
        const button = document.getElementById('prepare');
        return button && !button.disabled && !button.hidden;
    });
    const escape = async () => {
        await page.keyboard.press('Escape');
        await el('modal').waitFor({state:'hidden'});
    };
    const damage = () => page.evaluate(async () => {
        const {assets}=await import('./assets.mjs');
        const store=await caches.open((await caches.keys()).find(k=>k.endsWith(':models')));
        const bytes=new Uint8Array(await (await store.match(assets.simd.url)).arrayBuffer());
        bytes[bytes.length-5]^=42;
        await store.put(assets.simd.url,new Response(bytes));
        await store.put(assets.scalar.url,new Response('interrupted'));
    });
    const until = async fn => {
        for (let round=0;round<100&&!fn();round++) await page.waitForTimeout(50);
        assert.ok(fn());
    };
    assert.equal(requests.length,0);
    // A bookmark or QR code opens a fresh document. A same-tab hash change
    // would bypass the worker and miss a broken offline navigation.
    await context.setOffline(true);
    for (const [path,lang] of [['?lang=zh-TW#guide','zh-Hant'],['index.html?lang=en#guide','en']]) {
        const guide=await context.newPage();
        guide.on('pageerror',err=>errors.push(err.message));
        const response=await guide.goto(base+path);
        assert.ok(response.fromServiceWorker());
        await guide.locator('#guide-practice').waitFor();
        assert.equal(await guide.locator('html').getAttribute('lang'),lang);
        await guide.keyboard.press('Escape');
        await guide.waitForFunction(()=>location.hash==='');
        assert.equal(guide.url(),base+path.split('#')[0]);
        await guide.close();
    }
    await context.setOffline(false);
    assert.deepEqual(requests,[]);
    console.log('Offline guide links opened in both languages before any model download.');
    // Missing shell files must be repaired with their pinned digest.
    await page.evaluate(async()=>{
        const store=await caches.open((await caches.keys()).find(k=>!k.endsWith(':models')));
        await store.delete('./front.svg');
    });
    failure='wrong-shell';
    await check();
    assert.match(await el('offline-state').textContent(),/離線儲存/);
    failure=null;
    await click('prepare');
    await resume();
    assert.match(await el('offline-state').textContent(),/下載約/);
    failure='stall';
    await click('prepare');
    await until(()=>paused);
    await click('offline-stop');
    await until(()=>aborted);
    await resume();
    assert.match(await el('offline-state').textContent(),/暫停/);
    failure='offline';
    await click('prepare');
    await resume();
    assert.match(await el('offline-state').textContent(),/網路/);
    failure=null;
    await click('prepare');
    await ready();
    for (const url of models) {
        const attempts = url===body[2] || url===matte[1] ? 2 : 1;
        assert.equal(requests.filter(name=>name===url).length,attempts,url);
    }
    await escape();
    requests.length=0;
    const checks=await page.evaluate(async()=>{
        const {asset,scratchSpace}=await import('./resources.mjs');
        const {assets,bundles}=await import('./assets.mjs');
        const {createEngine}=await import('./mesh.mjs');
        const engine=await createEngine(await asset('simd'));
        const errors=[],progress=[];
        for (const key of ['body','ort']) {
            // Leave the individual checksums intact and change only the full digest.
            const digest=bundles[key].sha256;
            bundles[key].sha256='0'.repeat(64);
            try {
                await asset(key,null,key==='body' ? {install:engine.loadModel} : {});
            } catch (err) {
                errors.push(err.code);
            } finally {
                bundles[key].sha256=digest;
            }
        }
        await asset('body',(...args)=>progress.push(args),{install:engine.loadModel});
        return {errors,progress,allocation:scratchSpace(Object.keys(assets)).byteLength};
    });
    assert.deepEqual(checks.errors,['integrity','integrity']);
    assert.equal(checks.allocation,7*1024*1024);
    assert.deepEqual(requests,[]);
    let previous=0;
    for (const [key,n,size] of checks.progress) {
        assert.equal(key,'body');
        assert.equal(size,bundles.body.bytes);
        assert.ok(n>=previous && n<=size);
        previous=n;
    }
    assert.equal(previous,bundles.body.bytes);
    await damage();
    requests.length=0;
    await check();
    assert.equal(await el('prepare').isVisible(),true);
    const repair=((assets.simd.bytes+assets.scalar.bytes)/1e6).toFixed(1)+' MB';
    assert.ok((await el('offline-state').textContent()).includes(repair));
    assert.deepEqual(requests,[]);
    await page.evaluate(()=>{
        window.storeFile=Cache.prototype.put;
        Cache.prototype.put=()=>Promise.reject(new DOMException('Full','QuotaExceededError'));
    });
    await click('prepare');
    await resume();
    assert.match(await el('offline-state').textContent(),/剩餘空間/);
    await page.evaluate(()=>{Cache.prototype.put=window.storeFile;});
    requests.length=0;
    failure='broken';
    await click('prepare');
    await resume();
    assert.match(await el('offline-state').textContent(),/完整/);
    failure=null;
    await click('prepare');
    await ready();
    assert.deepEqual(requests,[assets.simd.url,assets.simd.url,assets.scalar.url]);
    await escape();
    console.log('Offline downloads passed cancellation, retry, truncation, digest verification and selective repair.');
    // Repair a damaged cache while fitting directly, without opening Offline.
    await damage();
    await page.evaluate(async url=>{
        const store=await caches.open((await caches.keys()).find(k=>k.endsWith(':models')));
        const bytes=new Uint8Array(await (await store.match(url)).arrayBuffer());
        bytes[100]^=1;
        await store.put(url,new Response(bytes));
    },body[3]);
    requests.length=0;
    await click('sample');
    await el('results').waitFor();
    await sampleCheck(page,[89.0,78.0,97.1]);
    assert.deepEqual(requests,[assets.simd.url,body[3]]);
    await check();
    await click('prepare');
    await ready();
    await escape();
    assert.deepEqual(requests,[assets.simd.url,body[3],assets.scalar.url]);
    // Simulate the previous release's complete, unsplit downloads. Its GNM
    // projection differs only in one coefficient in the last part.
    await page.evaluate(async()=>{
        const {assets,bundles}=await import('./assets.mjs');
        const store=await caches.open((await caches.keys()).find(k=>k.endsWith(':models')));
        for (const [name,bundle] of Object.entries(bundles)) {
            const blobs=[];
            for (const key of bundle.parts) {
                const {url}=assets[key];
                blobs.push(await (await store.match(url)).blob());
                await store.delete(url);
            }
            let digest=bundle.sha256;
            if (name==='body') {
                const last=new Uint8Array(await blobs.at(-1).arrayBuffer());
                last[300000]^=1;
                blobs[blobs.length-1]=last;
                digest='1'.repeat(64);
            }
            const suffix=assets[bundle.parts[0]].url.split('.').at(-1);
            await store.put(bundle.legacy+digest.slice(0,16)+'.'+suffix,new Response(new Blob(blobs)));
        }
        const other=await caches.open('gnm-body-fit:/another-app/:models');
        await other.put('/another-app/keep.bin',new Response('leave intact'));
    });
    update=true;
    requests.length=0;
    await page.evaluate(async()=>{await (await navigator.serviceWorker.ready).update();});
    await el('update-note').waitFor();
    assert.equal(await el('results').isVisible(),true);
    await sampleCheck(page,[89.0,78.0,97.1]);
    const second = await open('en');
    await second.locator('#update-note').waitFor();
    await page.close();
    await second.close();
    // A new shell must activate only after both old clients have closed.
    page = await open('en');
    await check();
    assert.deepEqual(requests,[]);
    const tail=assets[bundles.body.parts.at(-1)];
    assert.ok((await el('offline-state').textContent()).includes((tail.bytes/1e6).toFixed(1)+' MB'));
    await click('prepare');
    await ready();
    assert.deepEqual(requests,[tail.url]);
    requests.length=0;
    const migrated=await page.evaluate(async()=>{
        const key='gnm-body-fit:'+new URL('./',location.href).pathname+':models';
        const store=await caches.open(key);
        const other=await caches.open('gnm-body-fit:/another-app/:models');
        return {urls:(await store.keys()).map(r=>r.url.split('/').at(-1)).sort(),
            other:await (await other.match('/another-app/keep.bin')).text()};
    });
    assert.deepEqual(migrated,{urls:[...models].sort(),other:'leave intact'});
    console.log('Upgrade downloaded',tail.bytes,'of',bundles.body.bytes,'GNM bytes, reused matting and ORT.');
    assert.match(await el('revision').textContent(),/update2/);
    assert.equal(await el('update-note').isVisible(),false);
    await escape();
    await context.setOffline(true);
    await page.goto(base+'index.html?lang=zh-TW');
    await el('sample').waitFor();
    assert.equal(await page.locator('html').getAttribute('lang'),'zh-Hant');
    assert.equal(await el('height').inputValue(),'');
    await click('sample');
    await el('results').waitFor();
    await sampleCheck(page,[89.0,78.0,97.1]);
    await el('measure-line').selectOption('arm_length');
    const arm=page.locator('[data-dimension=arm_length]');
    await arm.waitFor();
    assert.equal(await arm.locator('[data-anchor]').count(),3);
    assert.equal(await arm.locator('text').textContent(),'51.4 cm');
    assert.deepEqual(requests,[]);
    await context.close();
    console.log('Two-tab upgrade preserved the current fit, reused models and worked offline after activation.');

    // Storage failures must leave ordinary online fitting available.
    const limited = await browser.newContext({serviceWorkers:'block'});
    const fallback = await limited.newPage();
    fallback.on('pageerror',err=>errors.push(err.message));
    // Apply to the page and workers, including the worker that loads GNM.
    await limited.route('**/resources.mjs',async route=>{
        const response=await route.fetch();
        const denied="Object.defineProperty(self,'caches',{get(){throw new DOMException('Unavailable','SecurityError');}});\n";
        await route.fulfill({response,body:denied+await response.text()});
    });
    await fallback.goto(base+'?lang=en');
    await fallback.locator('#offline').click();
    await fallback.waitForFunction(()=>document.getElementById('offline-state')?.textContent.includes('unavailable'));
    await fallback.keyboard.press('Escape');
    await fallback.locator('#sample').click();
    await fallback.locator('#results').waitFor();
    await sampleCheck(fallback,[89.0,78.0,97.1]);
    assert.deepEqual(await fallback.evaluate(async()=>(await import('./resources.mjs')).modelCache()),null);
    await limited.close();
    assert.deepEqual(errors,[]);
    console.log('Storage-disabled fallback passed.');
} finally {
    await browser.close();
    app.closeAllConnections();
    app.close();
}
