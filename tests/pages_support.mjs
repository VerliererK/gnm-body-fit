import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

export function pagesURL() {
    const site = new URL(process.argv[2] || 'http://127.0.0.1:8766/');
    const local = ['localhost', '127.0.0.1'].includes(site.hostname);
    assert.ok((local && ['http:', 'https:'].includes(site.protocol)) ||
        (site.protocol === 'https:' && site.origin === process.env.PAGES_ORIGIN),
        'Use loopback or set PAGES_ORIGIN to the trusted HTTPS origin');
    assert.ok(site.href.endsWith('/'), 'Provide a Pages directory URL ending in /');
    return site;
}

export function launchChromium(extra = []) {
    const executablePath = process.env.CHROMIUM_EXECUTABLE;
    if (!executablePath) throw Error('Set CHROMIUM_EXECUTABLE to an installed Chromium');
    // The Node-only parity check also imports this module in CI.
    const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_CORE || 'playwright-core');
    return chromium.launch({ executablePath, args:['--enable-unsafe-swiftshader',...extra] });
}

export async function sampleCheck(page, expected) {
    const text = await page.locator('#primary strong').allTextContents();
    assert.deepEqual(text.map(Number), expected);
    assert.ok(await page.locator('#model').isVisible());
    assert.equal(await page.locator('#render-error').isVisible(),false);
    console.log('Browser measurements (cm)', text.join(' / '));
}

// Record the actual timing calls while allowing the Web Audio graph to run.
export function monitorTones() {
    window.tones = [];
    const start = OscillatorNode.prototype.start, stop = OscillatorNode.prototype.stop;
    OscillatorNode.prototype.start = function(time) {
        this.started = time;
        return start.call(this,time);
    };
    OscillatorNode.prototype.stop = function(time) {
        window.tones.push([this.frequency.value, Math.round(1000*this.started), Math.round(1000*(time-this.started))]);
        return stop.call(this,time);
    };
}

// Runs in an isolated browser context. The same camera stays live as the fixture turns.
export function cameraStream() {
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
                if (state.frozen) { setTimeout(paint,90); return; }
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
                if (state.cover) {
                    ctx.fillStyle = state.cover;
                    ctx.fillRect(0,0,canvas.width,canvas.height);
                }
                setTimeout(paint,90);
            };
            paint();
            return stream;
        },
    }});
}
