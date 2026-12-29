// Play a whole practice sequence with real Web Audio timing. No camera,
// selected files or inference weights are needed for this introduction.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { chromiumArgs, monitorTones } from './pages_support.mjs';

const {chromium}=createRequire(import.meta.url)(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const base=process.argv[2] || 'http://127.0.0.1:8766/';
assert.ok(['127.0.0.1','localhost','verliererk.github.io'].includes(new URL(base).hostname));
const browser=await chromium.launch(chromiumArgs());
try {
    const page=await browser.newPage({viewport:{width:390,height:844},hasTouch:true,isMobile:true,serviceWorkers:'block'});
    const errors=[];
    page.setDefaultTimeout(19000);
    page.on('pageerror',e=>errors.push(e.message));
    page.on('request',r=>{
        if (r.method()!=='GET' || /\.(onnx|wasm|bin)$/.test(r.url())) errors.push(r.url());
    });
    await page.addInitScript(monitorTones);
    await page.addInitScript(()=>{
        const demo=window.demo={spoken:[],cameras:0};
        Object.defineProperty(navigator,'mediaDevices',{value:{
            getUserMedia:()=>{ demo.cameras++; throw Error('Unexpected camera prompt'); },
        }});
        const synth=Object.assign(new EventTarget(),{
            getVoices:()=>[{name:'Installed',voiceURI:'device',lang:'zh-TW',localService:true}],
            speak:({text})=>demo.spoken.push(text),
            cancel:()=>{},
        });
        Object.defineProperty(window,'speechSynthesis',{value:synth});
        Object.defineProperty(window,'SpeechSynthesisUtterance',{value:class {
            constructor(text) { this.text=text; }
        }});
    });
    const el=id=>page.locator('#'+id);
    const click=id=>el(id).click();
    const phase=i=>page.locator('#practice[data-phase="'+i+'"]').waitFor();
    const feet=loc=>loc.evaluateAll(nodes=>nodes.map(node=>{
        const m=new DOMMatrix(getComputedStyle(node).transform);
        return [Math.round(m.a),Math.round(m.b)];
    }));
    const count=()=>el('practice-count').waitFor();
    const snap=async name=>{
        if (process.env.PAGES_SCREENSHOTS)
            await page.screenshot({path:process.env.PAGES_SCREENSHOTS+'/practice-'+name+'.png'});
    };
    const observed=()=>page.evaluate(()=>({...window.demo,tones:window.tones}));
    await page.goto(base+'?lang=zh-TW#guide');
    await el('guide-practice').waitFor();
    await snap('guide');
    await click('guide-practice');
    await phase(0);
    assert.equal(await el('practice-audio').getAttribute('aria-pressed'),'false');
    assert.match(await el('practice-back').innerText(),/返回圖解/);
    await click('practice-back');
    assert.equal(await page.evaluate(()=>document.activeElement.id),'guide-practice');
    await page.keyboard.press('Escape');
    await page.waitForFunction(()=>location.hash==='');
    assert.deepEqual(await observed(),{spoken:[],tones:[],cameras:0});
    await el('height').fill('174');
    await page.goto(base+'?lang=zh-TW#guide');
    await el('guide-practice').waitFor();
    await page.keyboard.press('Escape');
    await page.waitForFunction(()=>location.hash==='');
    assert.equal(await el('height').inputValue(),'174');
    await click('pair-camera');
    // A hash change while a different sheet is active must not replace it.
    await page.evaluate(()=>{ location.hash='guide'; });
    await page.waitForFunction(()=>location.hash==='');
    assert.equal(await el('pair-start').isVisible(),true);
    const floor=page.locator('.floor-guide summary');
    const mark=async()=>{
        await floor.click();
        await page.waitForFunction(()=>{
            const scroll=document.querySelector('.pair-scroll').getBoundingClientRect();
            const info=document.querySelector('.floor-info').getBoundingClientRect();
            const title=document.querySelector('.floor-guide summary').getBoundingClientRect();
            return info.width>0 && title.top>=scroll.top-1 && info.bottom<=scroll.bottom+1;
        });
    };
    await mark();
    await snap('mark');
    assert.deepEqual(await feet(page.locator('.floor-guide .turn-feet')),[[0,1],[1,0]]);
    assert.match(await el('modal-body').textContent(),/平視目標/);
    await floor.click();
    await click('pair-voice');
    await snap('start');
    await click('pair-practice');
    await phase(0);
    assert.deepEqual(await feet(page.locator('#practice .turn-feet')),[[0,1]]);
    await snap('front');
    await count();
    assert.equal(await el('practice-count').innerText(),'3');
    await snap('count');
    await phase(1);
    await snap('turn');
    assert.equal(await el('practice-count').isVisible(),false);
    assert.match(await el('practice').innerText(),/90°/);
    await phase(2);
    assert.deepEqual(await feet(page.locator('#practice .turn-feet')),[[1,0]]);
    await count();
    await snap('side');
    await phase(3);
    await snap('done');
    const {tones,spoken,cameras}=await observed();
    assert.equal(cameras,0);
    assert.equal(tones.length,10);
    assert.deepEqual(tones.map(t=>t[2]),[140,140,140,140,140,140,140,140,140,540]);
    assert.ok(Math.abs(tones[5][1]-tones[4][1]-230)<25);
    assert.equal(spoken.length,2);
    assert.match(spoken[0],/面向鏡頭/);
    assert.match(spoken[1],/轉九十度/);
    assert.ok(!spoken.join('').includes('174'));
    await click('practice-again');
    await phase(0);
    await click('practice-audio');
    await click('practice-back');
    assert.equal(await el('pair-audio').isChecked(),false);
    assert.equal(await el('voice-option').isVisible(),false);
    const muted=await observed();
    await click('pair-practice');
    await count();
    await page.evaluate(()=>{
        Object.defineProperty(document,'hidden',{configurable:true,value:true});
        document.dispatchEvent(new Event('visibilitychange'));
        delete document.hidden;
    });
    await el('pair-practice').waitFor();
    assert.deepEqual(await observed(),muted);
    await page.keyboard.press('Escape');
    assert.equal(await el('height').inputValue(),'174');
    console.log('Practice passed real countdown, turn and finish tones, voice, replay, mute and background interruption.');
    await click('pair-camera');
    await page.evaluate(()=>{ AudioContext.prototype.resume=async()=>{throw Error('Denied');}; });
    await click('pair-practice');
    await count();
    assert.equal(await el('practice-audio').isDisabled(),true);
    assert.match(await el('practice-tone').innerText(),/無法使用/);
    await click('practice-back');
    assert.equal(await el('pair-audio').isChecked(),false);
    assert.deepEqual(await observed(),muted);
    await page.keyboard.press('Escape');
    await page.reload();
    // Play the entire sequence in each viewport without waiting 12 s per run.
    await page.clock.install();
    await page.clock.pauseAt(new Date(Date.now()+2000));
    await click('pair-camera');
    await click('pair-practice');
    await page.clock.runFor(2000);
    await click('practice-pause');
    const held=await observed();
    await page.clock.runFor(15000);
    await phase(0);
    assert.equal(await el('practice-count').textContent(),'3');
    assert.match(await el('practice-tone').innerText(),/已暫停/);
    assert.deepEqual(await observed(),held);
    await snap('paused');
    await click('practice-pause');
    await page.clock.runFor(3000);
    await phase(1);
    await click('practice-pause');
    const turn=await observed();
    await page.clock.runFor(12000);
    await phase(1);
    assert.deepEqual(await observed(),turn);
    await click('practice-pause');
    await page.clock.runFor(7000);
    await phase(3);
    assert.equal(await el('practice-pause').isVisible(),false);
    await page.keyboard.press('Escape');
    console.log('Floor alignment and pausing through countdown and turn passed.');
    for(const lang of ['zh-TW','en']) {
        if (lang==='en') await click('language');
        for(const [width,height] of [[320,568],[360,640],[390,844],[568,320],[667,375],[844,390],[1024,768]]) {
            await page.setViewportSize({width,height});
            await click('guide');
            await snap('guide-'+lang+'-'+width);
            assert.equal(await el('modal-body').evaluate(node=>node.scrollWidth-node.clientWidth),0);
            await click('guide-practice');
            assert.equal(await el('practice-pair').isVisible(),false);
            if (width===390) {
                await click('practice-audio');
                await click('practice-audio');
            }
            await page.clock.runFor(12000);
            await phase(3);
            assert.match(await el('practice').innerText(),lang==='en'?/same spot/:/同一處/);
            await snap('guide-done-'+lang+'-'+width);
            const actions=await page.locator('.modal-actions button:visible').evaluateAll(nodes=>nodes.map(n=>{
                const r=n.getBoundingClientRect();
                return [n.id,Math.round(r.top),[r.top+2,r.bottom-2].every(y=>n.contains(document.elementFromPoint(r.x+r.width/2,y)))];
            }));
            assert.deepEqual(actions.map(a=>a[0]),['practice-again','practice-back','practice-pair']);
            assert.ok(actions.every(([,y,visible])=>visible && Math.abs(y-actions[0][1])<2),JSON.stringify({width,lang,actions}));
            await click('practice-pair');
            assert.equal(await el('pair-audio').isChecked(),width!==390);
            assert.equal(await page.evaluate(()=>document.activeElement.id),'pair-steady');
            assert.equal((await observed()).cameras,0);
            if (width===390) await click('pair-audio');
            await snap('setup-'+lang+'-'+width);
            await mark();
            await snap('mark-'+lang+'-'+width);
            assert.equal(await page.locator('.pair-scroll').evaluate(node=>node.scrollWidth-node.clientWidth),0);
            await floor.click();
            const accessible=await page.evaluate(()=>{
                const panel=document.querySelector('.pair-scroll');
                if (panel.scrollWidth>panel.clientWidth) return 'overflow';
                for (const el of document.querySelectorAll('.selfie #modal-body :is(input,button)')) {
                    if (!el.getClientRects().length) continue;
                    el.scrollIntoView({block:'center'});
                    const r=el.getBoundingClientRect();
                    if (![r.top+2,r.bottom-2].every(y=>el.contains(document.elementFromPoint(r.x+r.width/2,y))))
                        return el.id;
                }
                return null;
            });
            assert.equal(accessible,null,'Pair settings clipped at '+lang+' '+width+' · '+accessible);
            await click('pair-practice');
            await phase(0);
            await snap(lang+'-'+width);
            for (const [step,advance] of [[0,0],[1,5000],[2,3000],[3,4000]]) {
                if (advance) await page.clock.runFor(advance);
                await phase(step);
                if (step===3) await snap('done-'+lang+'-'+width);
                const excess=await el('modal-body').evaluate(node=>node.scrollWidth-node.clientWidth);
                assert.equal(excess,0,'Horizontal scrolling at '+lang+' '+width);
                const controls=['practice-back','practice-audio','practice-tone'];
                controls.push(step===3?'practice-again':'practice-pause');
                for (const id of controls) {
                    const visible=await el(id).evaluate(node=>{
                        const r=node.getBoundingClientRect();
                        return [r.top+2,r.bottom-2].every(y=>node.contains(document.elementFromPoint(r.left+r.width/2,y)));
                    });
                    assert.ok(visible,id+' clipped at '+lang+' '+width+' phase '+step);
                }
            }
            await page.keyboard.press('Escape');
            await el('modal').waitFor({state:'hidden'});
        }
    }
    assert.equal((await observed()).cameras,0);
    assert.deepEqual(errors,[]);
    console.log('Practice passed portrait and landscape with both languages, no camera or model requests.');
} finally {
    await browser.close();
}
