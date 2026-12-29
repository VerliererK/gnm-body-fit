// Public COMFI and BodyM crops in a canvas stream exercise the live pose
// preview worker. No webcam, microphone, uploads or personal images.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { cameraStream, chromiumArgs } from './pages_support.mjs';

const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const base = process.argv[2] || 'http://127.0.0.1:8766/';
assert.ok(['localhost','127.0.0.1','verliererk.github.io'].includes(new URL(base).hostname));
const browser = await chromium.launch(chromiumArgs());
try {
    const page = await browser.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true,serviceWorkers:'block'});
    page.setDefaultTimeout(45000);
    const errors = [];
    page.on('console',m=>{ if(m.type()==='error')errors.push(m.text()); });
    page.on('pageerror',err=>errors.push(err.message));
    await page.addInitScript(cameraStream);
    const el = id => page.locator('#'+id);
    const click = id => el(id).click();
    const change = pose => page.evaluate(pose=>Object.assign(window.fixture,pose) && true,pose);
    const tip = text => page.waitForFunction(text=>document.querySelector('#camera-feedback')?.textContent.includes(text),text);
    const ready = () => page.waitForFunction(()=>document.querySelector('#shoot')?.disabled===false);
    const stopped = () => page.waitForFunction(()=>window.fixture.tracks.every(t=>t.readyState==='ended'));
    const arrows = () => el('landmarks').evaluate(canvas=>{
        const {width,height}=canvas;
        const {data}=canvas.getContext('2d').getImageData(0,0,width,height);
        const area=[0,0];
        for (let i=0;i<data.length;i+=4) {
            if (data[i]===255 && data[i+1]===219 && data[i+2]===119 && data[i+3]===255)
                area[Number((i/4)%width>=width/2)]++;
        }
        return area;
    });
    const open = async view => {
        await page.locator('#card-'+view+' [data-action=camera]').click();
        await ready();
    };
    const snap = async name => {
        if (process.env.PAGES_SCREENSHOTS)
            await page.screenshot({path:process.env.PAGES_SCREENSHOTS+'/live-'+name+'.png'});
    };
    await page.goto(base);
    await open('front');
    await snap('idle');
    await click('live');
    await tip('雙臂再張開');
    assert.ok((await arrows()).every(n=>n>150));
    await click('outline');
    assert.equal(await el('landmarks').isVisible(),false);
    await click('outline');
    await el('landmarks').waitFor();
    await snap('arms');
    await change({sample:'bodym'});
    await tip('全身已入鏡');
    assert.deepEqual(await arrows(),[0,0]);
    await snap('ready');
    // Crop one outstretched hand. The arrow must point back to centre in
    // mirrored display coordinates even when the box touches an edge.
    for (const [x,text,arrow] of [[.76,'畫面右邊','→'],[.24,'畫面左邊','←']]) {
        await change({x});
        await tip(text);
        assert.equal(await el('live-cue').textContent(),arrow);
        assert.ok(await el('live-rect').evaluate(box=>{
            const {left,width}=box.style;
            return parseFloat(left)<2 || parseFloat(left)+parseFloat(width)>98;
        }));
    }
    await snap('hand-edge');
    await change({x:.5});
    await tip('全身已入鏡');
    await change({sample:'comfi',x:0.26,fill:0.72});
    await tip('畫面左邊');
    assert.equal(await el('live-cue').textContent(),'←');
    await snap('left');
    await change({x:0.50,y:0.35,fill:0.8});
    await tip('頭頂太靠上');
    await change({y:0.65});
    await tip('腳底太靠下');
    await change({y:0.50,view:'side'});
    await tip('像側面');
    await el('timer').selectOption('auto');
    await click('shoot');
    assert.equal(await el('timer').isDisabled(),true);
    await page.waitForTimeout(1800);
    assert.equal(await el('countdown').isVisible(),false);
    await change({sample:'bodym',view:'front'});
    await el('countdown').waitFor();
    await snap('count');
    await change({frozen:true});
    await tip('相機畫面暫停');
    assert.equal(await el('countdown').isVisible(),false);
    await page.waitForTimeout(1800);
    assert.equal(await el('accept').isVisible(),false);
    await snap('stalled');
    await change({frozen:false});
    await el('countdown').waitFor();
    assert.equal(await el('countdown').textContent(),'3');
    await change({fill:0});
    await el('countdown').waitFor({state:'hidden'});
    await tip('請補光');
    for (const [cover,expected] of [
        ['#fff','避開強光'], ['#838383','檢查鏡頭'], ['#060606','請補光'],
    ]) {
        await change({cover});
        await tip(expected);
        assert.equal(await el('countdown').isVisible(),false);
        assert.equal(await el('landmarks').isVisible(),false);
        assert.equal(await el('live-rect').isVisible(),false);
    }
    await snap('dark');
    await change({fill:0.80,cover:null});
    await el('countdown').waitFor();
    assert.equal(await el('countdown').textContent(),'3');
    assert.equal(await el('accept').isVisible(),false);
    await click('shoot');
    assert.equal(await el('timer').isEnabled(),true);
    assert.equal(await el('live').getAttribute('aria-pressed'),'false');
    console.log('Live preview passed framing, mirror, wrong view, stall, lighting, occlusion, restart and cancel.');
    await change({sample:'comfi',fill:0.8,view:'side'});
    await page.keyboard.press('Escape');
    await stopped();
    await open('side');
    await click('live');
    await tip('兩腳平行');
    assert.deepEqual(await arrows(),[0,0]);
    await snap('walking');
    await change({sample:'bodym'});
    await el('timer').selectOption('auto');
    await click('audio');
    await click('shoot');
    await el('countdown').waitFor();
    await el('accept').waitFor();
    await stopped();
    await snap('accepted');
    assert.deepEqual(await page.locator('.camera-frame canvas:visible').evaluate(c=>[c.width,c.height]),[720,1080]);
    await click('retake');
    await ready();
    assert.equal(await el('live').getAttribute('aria-pressed'),'false');
    assert.equal(await el('countdown').isVisible(),false);
    await click('live');
    await page.keyboard.press('Escape');
    await stopped();
    assert.deepEqual(errors,[]);
    console.log('Steady shot passed side capture, full resolution, retake and preview disposal.');
} finally {
    await browser.close();
}
