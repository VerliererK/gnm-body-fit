// Exercise paired capture end to end with a single changing canvas stream.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { cameraStream, chromiumArgs, monitorTones } from './pages_support.mjs';

const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const base = process.argv[2] || 'http://127.0.0.1:8766/';
assert.ok(['localhost','127.0.0.1','verliererk.github.io'].includes(new URL(base).hostname));
const browser = await chromium.launch(chromiumArgs());
try {
    const page = await browser.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true,serviceWorkers:'block'});
    page.setDefaultTimeout(35000);
    const errors = [];
    page.on('pageerror',e=>errors.push(e.message));
    await page.addInitScript(cameraStream);
    await page.addInitScript(monitorTones);
    // Headless builds may have no installed voices. Advertise two synthetic
    // services and ensure the application only ever selects the local one.
    await page.addInitScript(() => {
        const list = [
            {name:'Remote',lang:'zh-TW',voiceURI:'network',localService:false},
            {name:'Installed',lang:'zh-TW',voiceURI:'device',localService:true},
        ];
        window.locks=[];
        Object.defineProperty(navigator,'wakeLock',{value:{
            request:async type=>{
                const token={type,released:false,async release(){this.released=true;}};
                window.locks.push(token);
                return token;
            },
        }});
        window.cues = [];
        const synth = Object.assign(new EventTarget(),{
            getVoices:()=>list,
            speak:utterance=>{ window.cues.push([utterance.voice?.voiceURI,utterance.text]); },
            cancel:()=>{ window.cues.push('cancel'); },
        });
        Object.defineProperty(window,'speechSynthesis',{value:synth});
        Object.defineProperty(window,'SpeechSynthesisUtterance',{value:class {
            constructor(text) { this.text = text; }
        }});
    });
    const el = id => page.locator('#'+id);
    const click = id => el(id).click();
    const tip = text => page.waitForFunction(text=>document.getElementById('camera-feedback')?.textContent.includes(text),text);
    const change = next => page.evaluate(next=>{Object.assign(window.fixture,next);},next);
    const ready = () => page.waitForFunction(()=>document.getElementById('shoot')?.disabled===false);
    const tracked = () => page.evaluate(()=>window.fixture.tracks.map(t=>t.readyState));
    const durations = () => page.evaluate(()=>window.tones.map(t=>t[2]));
    const snap = async name => {
        if (process.env.PAGES_SCREENSHOTS)
            await page.screenshot({path:process.env.PAGES_SCREENSHOTS+'/pair-'+name+'.png'});
    };
    await page.goto(base+'?lang=zh-TW');
    await el('height').fill('174');
    await click('pair-camera');
    await snap('intro');
    assert.equal(await el('pair-voice').isVisible(),true);
    assert.equal(await el('pair-voice').isChecked(),false);
    await click('pair-voice');
    assert.deepEqual(await tracked(),[]);
    await change({sample:'bodym'});
    await click('pair-start');
    await ready();
    await snap('setup');
    assert.deepEqual(await tracked(),['live']);
    assert.equal(await el('countdown').isVisible(),false);
    assert.equal(await el('timer').isVisible(),false);
    assert.deepEqual(await page.evaluate(()=>window.cues),[]);
    await click('shoot');
    await el('countdown').waitFor();
    await snap('front');
    assert.deepEqual(await page.evaluate(()=>window.locks.map(t=>[t.type,t.released])),[['screen',false]]);
    await tip('正面已拍好');
    await snap('turn');
    const spoken = await page.evaluate(()=>window.cues.filter(Array.isArray));
    assert.ok(spoken.every(([id])=>id==='device'));
    assert.match(spoken[0][1],/面向鏡頭/);
    assert.match(spoken.at(-1)[1],/原地轉九十度/);
    await tip('像正面');
    assert.equal(await el('countdown').isVisible(),false);
    await snap('wrong');
    await change({view:'side',fill:.66});
    await tip('回到原來的站位');
    await snap('station');
    assert.equal(await el('countdown').isVisible(),false);
    await change({fill:.80});
    await el('countdown').waitFor();
    await snap('side');
    assert.equal(await page.locator('.reticle img').evaluate(img=>img.classList.contains('mirror')),true);
    await el('pair-confirm').waitFor();
    await snap('review');
    assert.deepEqual(await page.evaluate(()=>window.locks.map(t=>t.released)),[true]);
    assert.deepEqual(await tracked(),['ended']);
    assert.equal(await page.locator('.pair-shot canvas').count(),2);
    assert.equal(await page.locator('#cards canvas:visible').count(),0);
    assert.equal(await el('build').isEnabled(),false);
    // Retake only the side, keeping the very same front frame.
    await el('shot-front').locator('canvas').evaluate(c=>{c.dataset.tag='first';});
    await page.locator('[data-repeat=side]').click();
    await ready();
    const firstTones=await durations();
    assert.equal(firstTones.at(-1),540);
    await el('timer').selectOption('3');
    await click('shoot');
    await el('accept').waitFor();
    assert.deepEqual((await durations()).slice(firstTones.length),[140,140,140,540]);
    await click('accept');
    await page.locator('[data-repeat=side]').click();
    await ready();
    await el('timer').selectOption('0');
    await click('shoot');
    await el('accept').waitFor();
    assert.deepEqual((await durations()).slice(firstTones.length),[140,140,140,540,540]);
    await click('accept');
    await el('pair-confirm').waitFor();
    assert.equal(await el('shot-front').locator('canvas').getAttribute('data-tag'),'first');
    assert.deepEqual(await tracked(),['ended','ended','ended']);
    await click('pair-confirm');
    await page.locator('#card-front .assessment').waitFor();
    await page.locator('#card-side .assessment').waitFor();
    await page.waitForFunction(()=>document.getElementById('build').disabled===false);
    assert.equal(await el('pair-camera').isVisible(),false);
    assert.equal(await el('height').inputValue(),'174');
    await click('build');
    await el('results').waitFor();
    assert.equal(await page.locator('#primary strong').count(),3);
    console.log('Paired shot passed consent, one stream, 90° turn, retake, confirmation and fit.');
    await click('clear');
    await click('confirm-clear');
    await change({view:'front'});
    await click('pair-camera');
    await click('pair-audio');
    const before = await page.evaluate(()=>window.cues.length);
    const beforeTones=await durations();
    assert.equal(await el('voice-option').isVisible(),false);
    await click('pair-start');
    await ready();
    assert.equal(await el('audio').getAttribute('aria-pressed'),'false');
    await click('shoot');
    await tip('正面已拍好');
    await click('shoot');
    await el('pair-confirm').waitFor();
    assert.equal(await page.locator('.pair-shot canvas').count(),1);
    assert.equal(await page.locator('#cards canvas:visible').count(),0);
    assert.ok((await tracked()).every(s=>s==='ended'));
    await snap('partial');
    assert.equal(await page.evaluate(()=>window.cues.length),before);
    assert.deepEqual(await durations(),beforeTones);
    await click('pair-confirm');
    await page.locator('#card-front .assessment').waitFor();
    assert.equal(await page.locator('#card-side canvas').isVisible(),false);
    assert.equal(await el('build').isEnabled(),false);
    await click('clear');
    await click('confirm-clear');
    await click('pair-camera');
    await click('pair-start');
    await ready();
    await click('shoot');
    await tip('正面已拍好');
    assert.equal(await page.locator('#modal .close').getAttribute('aria-label'),'回到確認');
    await page.keyboard.press('Escape');
    await el('pair-confirm').waitFor();
    assert.equal(await page.locator('#modal .close').getAttribute('aria-label'),'關閉');
    assert.equal(await page.locator('.pair-shot canvas').count(),1);
    assert.ok((await tracked()).every(s=>s==='ended'));
    await click('shot-front');
    await click('shot-back');
    await page.keyboard.press('Escape');
    assert.equal(await el('modal').isVisible(),false);
    assert.equal(await page.locator('#cards canvas:visible').count(),0);
    await click('language');
    await page.setViewportSize({width:320,height:568});
    await click('pair-camera');
    await snap('small');
    assert.equal(await el('voice-option').isVisible(),false);
    await click('pair-start');
    await ready();
    await click('shoot');
    await el('countdown').waitFor();
    await snap('small-count');
    await page.keyboard.press('Escape');
    await page.waitForFunction(()=>window.fixture.tracks.every(t=>t.readyState==='ended'));
    assert.equal(await page.locator('#cards canvas:visible').count(),0);
    assert.deepEqual(await page.evaluate(()=>window.locks.map(t=>t.released)),[true,true,true,true,true]);
    assert.deepEqual(errors,[]);
    console.log('Paired shot passed partial recovery, silent capture, discard and cleanup.');
} finally {
    await browser.close();
}
