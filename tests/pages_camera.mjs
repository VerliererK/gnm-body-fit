// Exercise the real capture code with a local synthetic camera. No webcam access.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { chromiumArgs, sampleCheck } from './pages_support.mjs';

const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const base = process.argv[2] || 'http://127.0.0.1:8766/';
assert.ok(['localhost','127.0.0.1','verliererk.github.io'].includes(new URL(base).hostname));
const browser = await chromium.launch(chromiumArgs());
try {
    const page = await browser.newPage({viewport:{width:390,height:844},hasTouch:true,isMobile:true,serviceWorkers:'block'});
    const errors = [];
    page.on('pageerror',error=>errors.push(error.message));
    page.setDefaultTimeout(18000);
    await page.addInitScript(() => {
        window.cameraFixture = { tracks:[], view:'front', reject:false, delay:0 };
        const f = window.cameraFixture;
        Object.defineProperty(navigator,'mediaDevices',{ value:{
            getUserMedia: async config => {
                if (config.audio !== false) throw Error('Unexpected microphone request');
                if (f.reject) throw new DOMException('Simulated denial','NotAllowedError');
                const image = new Image();
                image.src = 'bodym-'+f.view+'.png';
                await image.decode();
                const canvas = document.createElement('canvas');
                canvas.width=image.width;
                canvas.height=image.height;
                const ctx=canvas.getContext('2d');
                const stream=canvas.captureStream(12);
                const track=stream.getVideoTracks()[0];
                f.tracks.push(track);
                const paint = () => {
                    if (track.readyState === 'ended') return;
                    ctx.drawImage(image,0,0);
                    setTimeout(paint,100);
                };
                paint();
                await new Promise(resolve=>setTimeout(resolve,f.delay));
                return stream;
            },
        }});
    });
    await page.goto(base);
    const el = id => page.locator('#'+id);
    const shot = view => page.locator('#card-'+view+' [data-action="camera"]').click();
    const click = id => el(id).click();
    const ready = () => page.waitForFunction(()=>!document.querySelector('#shoot')?.disabled && document.querySelector('video')?.videoHeight);
    const stopped = () => page.waitForFunction(()=>window.cameraFixture.tracks.every(t=>t.readyState==='ended'));
    const immediate = async () => {
        await el('timer').selectOption('0');
        await click('shoot');
        await el('accept').waitFor();
        await stopped();
    };
    await el('height').fill('174');
    await el('weight').fill('56.7');
    await shot('front');
    await ready();
    assert.equal(await el('timer').inputValue(),'10');
    await click('flip');
    await ready();
    await click('outline');
    assert.equal(await page.locator('.reticle').isVisible(),false);
    await click('outline');
    await click('shoot');
    await el('countdown').waitFor();
    await click('shoot');
    assert.equal(await el('countdown').isVisible(),false);
    await immediate();
    await click('retake');
    await ready();
    await immediate();
    await click('accept');
    await page.locator('#card-front .assessment').waitFor();
    await page.evaluate(()=>{window.cameraFixture.view='side';});
    await shot('side');
    await ready();
    await click('turn');
    await el('timer').selectOption('auto');
    // Switching orientation must keep the preview and the shutter on screen.
    for (const [width,height] of [[320,568],[568,320],[667,375],[844,390],[1366,768],[390,844]]) {
        await page.setViewportSize({width,height});
        await page.waitForFunction(()=> {
            const win = document.querySelector('.camera-window').getBoundingClientRect();
            const frame = document.querySelector('.camera-frame').getBoundingClientRect();
            return frame.height > 130 && frame.width <= win.width+1 && frame.height <= win.height+1;
        });
        const clipped = await page.evaluate(() => {
            const controls = ['#shoot','#audio','#timer','#live','#flip','#outline','#turn','#file-instead'];
            return controls.filter(query => {
                const r = document.querySelector(query).getBoundingClientRect();
                return r.left<0 || r.right>innerWidth+1 || r.top<0 || r.bottom>innerHeight+1;
            });
        });
        assert.deepEqual(clipped,[],width+' × '+height);
    }
    await el('timer').selectOption('3');
    await click('shoot');
    await el('accept').waitFor();
    await stopped();
    await click('accept');
    await page.locator('#card-side .assessment').waitFor();
    await click('build');
    await el('results').waitFor();
    await sampleCheck(page,[89.0,78.0,97.1]);
    await click('back');
    await page.evaluate(()=>{window.cameraFixture.reject=true;});
    await shot('front');
    await el('camera-error').waitFor();
    assert.ok(await el('file-instead').isVisible());
    await page.evaluate(()=>{Object.assign(window.cameraFixture,{reject:false,delay:700});});
    await click('reconnect');
    await page.waitForFunction(()=>window.cameraFixture.tracks.some(t=>t.readyState==='live'));
    await page.keyboard.press('Escape');
    await page.waitForTimeout(980);
    await stopped();
    assert.deepEqual(errors,[]);
    console.log('Camera passed: preview, retake, timer, cancellation, flip, rejection, fallback, track cleanup and fit.');
} finally {
    await browser.close();
}
