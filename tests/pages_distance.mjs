// A full-sized camera source places the same subjects at different apparent
// heights. Use the actual pose network, shutter and subsequent photo pipeline.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {cameraStream, chromiumArgs} from './pages_support.mjs';

const {chromium}=createRequire(import.meta.url)(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const base=process.argv[2] || 'http://127.0.0.1:8766/';
assert.ok(['localhost','127.0.0.1','verliererk.github.io'].includes(new URL(base).hostname));
const browser=await chromium.launch(chromiumArgs());
try {
    const page=await browser.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true,serviceWorkers:'block'});
    page.setDefaultTimeout(35000);
    const errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    await page.addInitScript(cameraStream);
    const el=id=>page.locator('#'+id);
    const click=id=>el(id).click();
    const tip=text=>page.waitForFunction(text=>document.getElementById('camera-feedback')?.textContent.includes(text),text);
    const change=value=>page.evaluate(next=>{Object.assign(window.fixture,next);},value);
    const ready=()=>page.waitForFunction(()=>document.querySelector('#shoot')?.disabled===false);
    const snap=async name=>{
        if (process.env.PAGES_SCREENSHOTS)
            await page.screenshot({path:process.env.PAGES_SCREENSHOTS+'/distance-'+name+'.png'});
    };
    const crop=()=>page.locator('video').evaluate(video=>Number(video.style.getPropertyValue('--crop')));
    const shot=view=>el('shot-'+view).locator('canvas').evaluate(canvas=>{
        const {width,height}=canvas;
        const {data}=canvas.getContext('2d').getImageData(0,0,width,height);
        let top=height,left=width,right=0,bottom=0;
        for(let i=0;i<width*height;i++) if (data[i*4]>128) {
            const x=i%width,y=Math.floor(i/width);
            top=Math.min(top,y); bottom=Math.max(bottom,y);
            left=Math.min(left,x); right=Math.max(right,x);
        }
        return {size:[width,height],height:(bottom-top+1)/height,
            margin:Math.min(left/width,top/height,1-(right+1)/width,1-(bottom+1)/height)};
    });
    await page.goto(base+'?lang=zh-TW');
    await el('height').fill('174');
    await change({sample:'bodym',fill:.38,x:.65});
    await click('pair-camera');
    assert.ok(await el('pair-crop').isChecked());
    await snap('setup');
    await click('pair-start');
    await ready();
    await click('shoot');
    await tip('畫面右邊');
    assert.equal(await crop(),1);
    await snap('recentre');
    await change({x:.5});
    await tip('調整中央取景');
    assert.equal(await el('countdown').isVisible(),false);
    await snap('framing');
    await el('camera-zoom').waitFor();
    const zoom=await crop();
    assert.ok(zoom>=1.75 && zoom<=2.2);
    assert.equal(await el('countdown').isVisible(),false);
    await el('countdown').waitFor();
    await snap('front');
    await tip('正面已拍好');
    // Deliberately take a step away. A second, moving crop would hide it.
    await change({view:'side',fill:.32});
    await tip('比正面照小');
    assert.equal(await crop(),zoom);
    assert.equal(await el('countdown').isVisible(),false);
    await snap('step');
    await change({fill:.45});
    await tip('比正面照大');
    assert.equal(await crop(),zoom);
    assert.equal(await el('countdown').isVisible(),false);
    await change({fill:.38});
    await el('countdown').waitFor();
    assert.equal(await crop(),zoom);
    await snap('side');
    await el('pair-confirm').waitFor();
    await snap('review');
    const expected=[Math.round(720/zoom),Math.round(1080/zoom)];
    for(const view of ['front','side']) {
        const photo=await shot(view);
        assert.deepEqual(photo.size,expected);
        assert.ok(Math.abs(photo.height-.38*zoom)<.01);
        assert.ok(photo.margin>.04);
    }
    await page.locator('[data-repeat=side]').click();
    await ready();
    assert.equal(await crop(),zoom);
    await change({fill:.45});
    await click('shoot');
    await tip('比正面照大');
    assert.equal(await el('countdown').isVisible(),false);
    await change({fill:.38});
    await el('accept').waitFor();
    await click('accept');
    assert.deepEqual((await shot('side')).size,expected);
    // A manual front retake discards the previous position. Do not compare
    // the next side shot with a discarded front frame.
    await change({view:'front'});
    await page.locator('[data-repeat=front]').click();
    await ready();
    await el('timer').selectOption('0');
    await click('shoot');
    await click('accept');
    await change({view:'side',fill:.45});
    await page.locator('[data-repeat=side]').click();
    await ready();
    await click('shoot');
    await el('countdown').waitFor();
    await click('shoot');
    await click('file-instead');
    await click('pair-confirm');
    await el('build').click();
    await el('results').waitFor();
    assert.equal(await page.locator('#primary strong').count(),3);
    console.log('Distant capture at '+zoom+'× passed centring, pose, margins, same crop, side retake and fit.');
    await click('clear');
    await click('confirm-clear');
    await change({view:'front',fill:.38});
    await click('pair-camera');
    await click('pair-crop');
    await click('pair-practice');
    await click('practice-back');
    assert.equal(await el('pair-crop').isChecked(),false);
    await click('pair-start');
    await ready();
    await click('shoot');
    await tip('往前一步');
    await page.waitForTimeout(1700);
    assert.equal(await crop(),1);
    assert.equal(await el('camera-zoom').isVisible(),false);
    assert.equal(await el('countdown').isVisible(),false);
    await page.keyboard.press('Escape');
    await page.waitForFunction(()=>window.fixture.tracks.every(t=>t.readyState==='ended'));
    await change({sample:'comfi',fill:.38});
    await click('pair-camera');
    await click('pair-start');
    await ready();
    await click('shoot');
    await el('camera-zoom').waitFor();
    await tip('雙臂再張開');
    await snap('arms');
    assert.equal(await el('countdown').isVisible(),false);
    await click('shoot');
    assert.equal(await crop(),1);
    await page.keyboard.press('Escape');
    await page.waitForFunction(()=>window.fixture.tracks.every(t=>t.readyState==='ended'));
    assert.deepEqual(errors,[]);
    console.log('Distant capture passed disabling, cancellation and rechecking arm gaps on real photo input.');
} finally {
    await browser.close();
}
