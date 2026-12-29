// Exercise real pointer capture, multitouch, editing and a second WASM fit.
// All images come from the bundled BodyM example in a disposable profile.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { readFile } from 'node:fs/promises';
import { chromiumArgs, sampleCheck } from './pages_support.mjs';

const { chromium }=createRequire(import.meta.url)(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const base=process.argv[2] || 'http://127.0.0.1:8766/';
assert.ok(['localhost','127.0.0.1','verliererk.github.io'].includes(new URL(base).hostname));
const browser=await chromium.launch(chromiumArgs());
try {
    const context=await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
    const page=await context.newPage();
    const errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    page.setDefaultTimeout(60000);
    const el=id=>page.locator('#'+id);
    const click=id=>el(id).click();
    const tool=name=>page.locator('[data-tool="'+name+'"]').click();
    const mode=name=>page.locator('[data-mode="'+name+'"]').click();
    const edit=async()=>{
        await page.locator('#card-front [data-action=edit]').click();
        await mode('mask');
    };
    const saved=async()=>{
        await click('done-mask');
        await el('modal').waitFor({state:'hidden'});
    };
    const unchanged=async()=>{
        assert.doesNotMatch(await page.locator('#card-front .photo-copy').textContent(),/手動修正/);
    };
    const signature=()=>el('painting').evaluate(async canvas=>{
        const image=canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height);
        return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',image.data)));
    });
    const manual=async()=>{
        const next=page.waitForEvent('download');
        await page.locator('[data-save=json]').click();
        const report=JSON.parse(await readFile(await (await next).path()));
        return report.diagnostics.edited_views;
    };
    const sample=async()=>{
        await el('results').waitFor();
        await sampleCheck(page,[89.0,78.0,97.1]);
        assert.deepEqual(await manual(),[]);
        await click('back');
    };
    const client=await context.newCDPSession(page);
    const touch=(type,...points)=>client.send('Input.dispatchTouchEvent',{
        type:'touch'+type,
        touchPoints:points.map(([x,y],id)=>({x,y,id})),
    });
    await page.goto(base+'?lang=zh-TW');
    await click('sample');
    await sample();
    await edit();
    const before=await signature();
    const {x,y,width,height}=await el('painting').boundingBox();
    const point=[Math.round(x+width/2),Math.round(y+height*.43)];
    const [cx,cy]=point;
    await tool('add');
    await page.touchscreen.tap(cx,cy);
    assert.equal(await el('undo').isDisabled(),true);
    await tool('erase');
    await touch('Start',point);
    await el('loupe').waitFor();
    assert.notDeepEqual(await signature(),before);
    if (process.env.PAGES_SCREENSHOTS)
        await page.screenshot({path:process.env.PAGES_SCREENSHOTS+'/edit-zoom.png'});
    await touch('Cancel');
    await el('loupe').waitFor({state:'hidden'});
    assert.deepEqual(await signature(),before);
    assert.equal(await el('undo').isDisabled(),true);
    await touch('Start',point);
    await touch('Start',point,[cx+20,cy]);
    await touch('Move',[cx-25,cy],[cx+45,cy]);
    await touch('End');
    assert.ok(Number.parseFloat(await el('zoom-fit').textContent())>2);
    assert.deepEqual(await signature(),before);
    await click('zoom-fit');
    await click('zoom');
    assert.equal(await el('zoom-fit').textContent(),'2×');
    await tool('pan');
    const top=(await el('painting').boundingBox()).y;
    await page.mouse.move(cx,cy);
    await page.mouse.down();
    await page.mouse.move(cx,cy+35,{steps:3});
    await page.mouse.up();
    assert.ok((await el('painting').boundingBox()).y>top+30);
    await click('unzoom');
    await tool('erase');
    await page.touchscreen.tap(cx,cy);
    const dot=await signature();
    assert.notDeepEqual(dot,before);
    await click('undo');
    assert.deepEqual(await signature(),before);
    await click('redo');
    assert.deepEqual(await signature(),dot);
    await page.keyboard.press('Control+z');
    assert.deepEqual(await signature(),before);
    await page.keyboard.press('Control+Shift+z');
    assert.deepEqual(await signature(),dot);
    await click('undo');
    await saved();
    await unchanged();
    await edit();
    await tool('erase');
    await page.touchscreen.tap(cx,cy);
    await page.keyboard.press('Escape');
    await edit();
    assert.deepEqual(await signature(),before);
    console.log('Mask editor passed no-op, single tap, undo/redo, cancel, pinch and pan.');
    // A short stroke on the right edge of the torso must affect a new fit.
    const edge=await el('painting').evaluate(canvas=>{
        const {width,height}=canvas;
        const line=Math.floor(height*.43);
        const row=canvas.getContext('2d').getImageData(0,line,width,1).data;
        let i=Math.floor(width/2);
        while (i<width && row[4*i]===15) i++;
        if (i===width || i<=width/2) throw Error('Missing torso edge');
        const rect=canvas.getBoundingClientRect();
        return [rect.x+i*rect.width/width,rect.y+line*rect.height/height];
    });
    await tool('add');
    await el('brush').fill('48');
    await page.mouse.move(...edge);
    await page.mouse.down();
    await page.mouse.move(edge[0],edge[1]+height*.06,{steps:12});
    await page.mouse.up();
    const altered=await signature();
    assert.notDeepEqual(altered,before);
    await saved();
    assert.match(await page.locator('#card-front .photo-copy').textContent(),/手動修正/);
    await click('build');
    await el('results').waitFor();
    const changed=(await page.locator('#primary strong').allTextContents()).map(Number);
    assert.notDeepEqual(changed,[89.0,78.0,97.1]);
    assert.deepEqual(await manual(),['front']);
    assert.match(await el('result-about').textContent(),/正面剪影已修正/);
    await click('back');
    await edit();
    assert.deepEqual(await signature(),altered);
    await click('original-mask');
    assert.deepEqual(await signature(),before);
    await click('undo');
    assert.deepEqual(await signature(),altered);
    await click('redo');
    await saved();
    await unchanged();
    await click('build');
    await sample();
    console.log('Changed fit (cm)',changed.join(' / '),'then restored original measurements.');
    for (const lang of ['zh-Hant','en']) {
        if (lang==='en') await click('language');
        await edit();
        for (const [width,height] of [[320,568],[568,320],[844,390],[390,844],[1024,768]]) {
            await page.setViewportSize({width,height});
            const {visible,noScroll}=await page.evaluate(()=>{
                const body=document.getElementById('modal-body');
                const fit=body.querySelector('#done-mask').getBoundingClientRect();
                return {
                    visible:fit.bottom<=innerHeight && fit.right<=innerWidth,
                    noScroll:body.scrollWidth<=body.clientWidth && body.scrollHeight<=body.clientHeight+1,
                };
            });
            assert.ok(visible && noScroll,lang+' '+width+'×'+height);
        }
        await page.keyboard.press('Escape');
    }
    await click('clear');
    await click('confirm-clear');
    assert.equal(await page.locator('#painting,#loupe').count(),0);
    assert.equal(await page.locator('#cards canvas:visible').count(),0);
    assert.deepEqual(errors,[]);
    console.log('Mask editor passed bilingual portrait and landscape layout, restoration and clear.');
} finally {
    await browser.close();
}
