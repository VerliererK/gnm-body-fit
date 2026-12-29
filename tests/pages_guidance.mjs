// Test both photo orders, guidance after upload, retake cancellation and the
// movement from a specific warning to a visible example. Public fixtures only.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { readFile } from 'node:fs/promises';
import { cameraStream, chromiumArgs, sampleCheck } from './pages_support.mjs';

const { chromium }=createRequire(import.meta.url)(process.env.PLAYWRIGHT_CORE||'playwright-core');
const base=process.argv[2] || 'http://127.0.0.1:8766/';
assert.ok(['127.0.0.1','localhost','verliererk.github.io'].includes(new URL(base).hostname));
const browser=await chromium.launch(chromiumArgs());
try {
    const context=await browser.newContext({viewport:{width:390,height:844},hasTouch:true,isMobile:true});
    const page=await context.newPage();
    const errors=[];
    page.setDefaultTimeout(65000);
    page.on('pageerror',e=>errors.push(e.message));
    await page.addInitScript(cameraStream);
    await page.goto(base+'?lang=zh-TW');
    const el=id=>page.locator('#'+id);
    const click=id=>el(id).click();
    const card=(view,action)=>page.locator('#card-'+view+' [data-action="'+action+'"]');
    const part=key=>page.locator('[data-part="'+key+'"]');
    const snap=async tag=>{
        if (process.env.PAGES_SCREENSHOTS)
            await page.screenshot({path:process.env.PAGES_SCREENSHOTS+'/check-'+tag+'.png',fullPage:true,animations:'disabled'});
    };
    const close=async()=>{
        await page.keyboard.press('Escape');
        await el('modal').waitFor({state:'hidden'});
    };
    const upload=async(view,source=view)=>{
        await el('file-'+view).setInputFiles({
            name:'fixture.png',mimeType:'image/png',buffer:await readFile(new URL('../examples/bodym/'+source+'.png',import.meta.url)),
        });
        await card(view,'compare').waitFor();
        await el('busy').waitFor({state:'hidden'});
    };
    const pixels=()=>page.evaluate(()=>['pose-mask','pose-sample'].map(id=>{
        const canvas=document.getElementById(id);
        const data=canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height).data;
        let count=0;
        for (let j=3;j<data.length;j+=4) if (data[j]>0) count++;
        return count;
    }));
    const guide=async view=>{
        await click('pose-link');
        assert.match(await el('demo-shot').textContent(),view==='side'?/側面/:/正面/);
        await close();
    };
    await click('guide');
    await page.locator('.floor-guide summary').click();
    assert.equal(await page.locator('.floor-guide figure').count(),2);
    await snap('ground');
    await page.locator('[data-tab="2"]').click();
    await page.locator('.floor-guide summary').click();
    assert.match(await el('modal-body').textContent(),/平視目標/);
    await snap('ground-side');
    await close();
    await upload('front');
    await click('guide');
    await click('guide-practice');
    assert.equal(await el('practice-pair').count(),0);
    await close();
    await guide('side');
    await card('front','compare').click();
    const all=await pixels();
    assert.ok(all.every(count=>count>2500));
    await part('torso').click();
    assert.notDeepEqual(await pixels(),all);
    assert.match(await el('pose-action').textContent(),/看見背景/);
    await snap('torso');
    await click('pose-help');
    assert.match(await el('modal-body').textContent(),/25–35°/);
    assert.equal(await el('pose-mask').count(),0);
    await close();
    await card('front','compare').click();
    await click('pose-retake');
    await page.waitForFunction(()=>document.getElementById('shoot')?.disabled===false);
    await close();
    await page.waitForFunction(()=>window.fixture.tracks.every(track=>track.readyState==='ended'));
    assert.equal(await card('front','compare').isVisible(),true);
    await card('front','remove').click();
    await upload('side');
    await guide('front');
    await upload('front');
    await page.waitForFunction(()=>!document.getElementById('build').disabled);
    assert.match(await el('build').textContent(),/填寫身高/);
    await click('build');
    assert.equal(await page.evaluate(()=>document.activeElement.id),'height');
    await el('height').fill('174');
    await el('weight').fill('12');
    assert.match(await el('build').textContent(),/確認體重/);
    await click('build');
    assert.equal(await page.evaluate(()=>document.activeElement.id),'weight');
    await el('weight').fill('56.7');
    assert.match(await el('build').textContent(),/建立 3D/);
    await snap('ready');
    await card('side','compare').click();
    await part('feet').click();
    assert.match(await el('pose-action').textContent(),/兩個腳跟/);
    assert.ok((await pixels()).every(count=>count>2500));
    await snap('feet');
    await click('pose-edit');
    await el('painting').waitFor();
    await click('done-mask');
    await el('modal').waitFor({state:'hidden'});
    await click('build');
    await el('results').waitFor();
    await sampleCheck(page,[89.0,78.0,97.1]);
    await page.evaluate(()=>{ location.hash='guide'; });
    await el('guide-practice').waitFor();
    await page.locator('[data-tab="1"]').click();
    assert.equal(await el('demo-shot').count(),0);
    await close();
    await page.waitForFunction(()=>location.hash==='');
    await sampleCheck(page,[89.0,78.0,97.1]);
    await page.locator('#warnings [data-advice=setup]').click();
    assert.equal(await page.locator('[data-tab="0"]').getAttribute('aria-pressed'),'true');
    await close();
    assert.equal(await el('results').isVisible(),true);
    await click('back');
    await card('front','remove').click();
    await upload('front','side');
    await page.locator('#pair-notice.danger').waitFor();
    await card('front','compare').click();
    assert.match(await el('pose-warning').textContent(),/像側面/);
    await close();
    await click('clear');
    await click('confirm-clear');
    await click('language');
    await click('sample-more');
    await page.locator('[data-example=comfi]').click();
    await el('results').waitFor();
    await page.locator('#warnings [data-advice=side]').click();
    assert.equal(await part('feet').getAttribute('aria-pressed'),'true');
    await page.locator('.pose-check .modal-actions [data-close]').click();
    await sampleCheck(page,[97.8,78.3,97.0]);
    await page.locator('#warnings [data-advice=side]').click();
    await click('pose-back');
    assert.equal(await el('results').isVisible(),false);
    await snap('comfi');
    await card('side','compare').click();
    assert.equal(await part('feet').getAttribute('aria-pressed'),'true');
    assert.match(await el('pose-warning').textContent(),/legs/);
    for (const [width,height] of [[320,568],[568,320],[844,390],[390,844],[1024,768]]) {
        await page.setViewportSize({width,height});
        await snap('side-'+width);
        const stats=await el('modal-body').evaluate(body=>[body.scrollWidth-body.clientWidth,body.scrollHeight-body.clientHeight]);
        assert.equal(stats[0],0,'Overflow '+width);
        assert.ok(stats[1]<=1,'Button below fold '+width+'×'+height+' by '+stats[1]+' px');
    }
    await close();
    await click('clear');
    await click('confirm-clear');
    assert.equal(await page.locator('#pose-mask,#pose-sample').count(),0);
    assert.equal(await page.locator('#cards canvas:visible').count(),0);
    assert.deepEqual(errors,[]);
    console.log('Both shot orders, input focus, comparison, retakes, pose warnings and fitting passed.');
} finally {
    await browser.close();
}
