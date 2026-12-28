// Public COMFI and BodyM crops in a canvas stream exercise the live pose
// preview worker. No webcam, microphone, uploads or personal images.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { chromiumArgs } from './pages_support.mjs';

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
    await page.addInitScript(()=>{
        const state = window.fixture = { sample:'comfi', view:'front', x:0.5, y:0.5, fill:0.80, tracks:[] };
        Object.defineProperty(navigator,'mediaDevices',{value:{
            getUserMedia:async config=>{
                if (config.audio !== false) throw Error('Microphone requested');
                const images = {};
                for (const sample of ['comfi','bodym']) for (const view of ['front','side']) {
                    const image = new Image();
                    image.src = sample+'-'+view+'.png';
                    await image.decode();
                    images[sample+view]=image;
                }
                const canvas = document.createElement('canvas');
                canvas.width=720;
                canvas.height=1080;
                const ctx = canvas.getContext('2d');
                const stream = canvas.captureStream(12);
                const track = stream.getVideoTracks()[0];
                state.tracks.push(track);
                const paint = () => {
                    if (track.readyState==='ended') return;
                    const {sample,view,x,y,fill} = state;
                    const [top,h,cx] = sample==='bodym'
                        ? (view==='front' ? [59,875,363.5] : [92,824,351.5])
                        : (view==='front' ? [127,504,727.5] : [135,452,838]);
                    const scale = canvas.height*fill/h;
                    ctx.fillStyle = sample==='bodym'?'black':'#dfe6ed';
                    ctx.fillRect(0,0,canvas.width,canvas.height);
                    const image = images[sample+view];
                    if (fill) ctx.drawImage(image,x*canvas.width-cx*scale,y*canvas.height-(top+h/2)*scale,
                        image.width*scale,image.height*scale);
                    setTimeout(paint,90);
                };
                paint();
                return stream;
            },
        }});
    });
    const el = id => page.locator('#'+id);
    const click = id => el(id).click();
    const change = pose => page.evaluate(pose=>Object.assign(window.fixture,pose) && true,pose);
    const tip = text => page.waitForFunction(text=>document.querySelector('#camera-feedback')?.textContent.includes(text),text);
    const ready = () => page.waitForFunction(()=>document.querySelector('#shoot')?.disabled===false);
    const stopped = () => page.waitForFunction(()=>window.fixture.tracks.every(t=>t.readyState==='ended'));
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
    await snap('arms');
    await change({sample:'bodym'});
    await tip('全身已入鏡');
    await snap('ready');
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
    await change({fill:0});
    await el('countdown').waitFor({state:'hidden'});
    assert.equal(await el('accept').isVisible(),false);
    await click('shoot');
    assert.equal(await el('timer').isEnabled(),true);
    assert.equal(await el('live').getAttribute('aria-pressed'),'false');
    console.log('Live preview passed framing, mirrored movement, wrong view, occlusion and cancel.');
    await change({sample:'comfi',fill:0.8,view:'side'});
    await page.keyboard.press('Escape');
    await stopped();
    await open('side');
    await click('live');
    await tip('兩腳平行');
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
