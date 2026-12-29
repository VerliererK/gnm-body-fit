// Driven by scripts/gnm_browser_check.py on a locally built Pages directory.
// Return public-example masks, measurements and their landmarks.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { createRequire } from 'node:module';
import { readFile } from 'node:fs/promises';
import { json } from 'node:stream/consumers';
import { pathToFileURL } from 'node:url';
import { inflateSync } from 'node:zlib';
import { chromiumArgs } from './pages_support.mjs';

async function reviews(rows) {
    const root = pathToFileURL(process.argv[2]+'/');
    const { assets, bundles, lengthSites, review } = await import(new URL('assets.mjs',root));
    const {joints,crotch}=lengthSites;
    assert.deepEqual(Object.keys(joints).sort(),['arm_length','forearm_length','shin_length',
        'shoulder_width','thigh_length','upper_arm_length']);
    for (const [key,ids] of Object.entries(joints)) {
        assert.equal(ids.length,key==='arm_length'?3:2);
        assert.ok(ids.every(i=>Number.isInteger(i) && i>=0 && i<64));
    }
    assert.deepEqual(joints.arm_length.slice(0,2),joints.upper_arm_length);
    assert.deepEqual(joints.arm_length.slice(1),joints.forearm_length);
    assert.ok(crotch.length>0 && crotch.every(i=>Number.isInteger(i) && i>=0 && i<37105));
    const { unpack, inspect, tiltWarning } = await import(new URL('review.mjs',root));
    const { createEngine } = await import(new URL('mesh.mjs',root));
    const read = k => readFile(new URL(assets[k].url,root));
    // CI builds with a different BLAS and Rust toolchain. Verify its actual
    // output against the packaged manifest before the Pages artifact is sent.
    assert.deepEqual(Object.keys(bundles).sort(),['body','matte','ort']);
    for (const bundle of Object.values(bundles)) {
        const hash = createHash('sha256');
        let size = 0;
        for (const key of bundle.parts) {
            const part = await read(key);
            assert.equal(part.length,assets[key].bytes);
            assert.ok(part.length>0 && part.length<=7*1024*1024);
            assert.equal(createHash('sha256').update(part).digest('hex'),assets[key].sha256);
            hash.update(part);
            size += part.length;
        }
        assert.equal(size,bundle.bytes);
        assert.equal(hash.digest('hex'),bundle.sha256);
    }
    const model = unpack(await read('review'),review);
    const engine = await createEngine(await read('simd'));
    let max = 0;
    for (const {view,shape:[h,w],pixels,coverage,tilt} of rows) {
        const mask = inflateSync(Buffer.from(pixels,'base64'));
        const p = engine.setMask(view,w,h,mask);
        const actual = inspect(p,w,view,model);
        assert.deepEqual(actual.coverage.map(end=>view+'_'+end),coverage);
        if (tilt === null) assert.equal(actual.tilt,null);
        else {
            assert.ok(Number.isFinite(actual.tilt));
            max = Math.max(max,Math.abs(actual.tilt-tilt));
        }
    }
    assert.ok(max < 0.0001,'Unexpected perspective score difference: '+max);
    for (const [a,b,expected] of [[null,30,null],[15,15,'high'],[-11,-11,'low'],
            [25,-20,null],[25,-10,'high'],[9,-20,'low'],[-10,12,null]]) {
        assert.equal(tiltWarning(a,b,review.tilt),expected);
    }
    return { count:rows.length, max };
}

async function photos(cases,url) {
    assert.equal(new URL(url).hostname,'127.0.0.1');
    const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_CORE || 'playwright-core');
    const browser = await chromium.launch(chromiumArgs());
    try {
        const page = await browser.newPage({serviceWorkers:'block'});
        const errors = [];
        page.on('pageerror',error=>errors.push(error.message));
        await page.goto(url);
        const results = await page.evaluate(async cases => {
            const { decode, segment, profile, solve, closeJobs } = await import('./jobs.mjs');
            const output = {};
            const encode = bytes => {
                let s = '';
                for (let i=0;i<bytes.length;i+=8192)
                    s += String.fromCharCode(...bytes.subarray(i,i+8192));
                return btoa(s);
            };
            for (const {key,height,weight,files} of cases) {
                const entries = {};
                const data = output[key] = {};
                for (const [i,view] of ['front','side'].entries()) {
                    const blob = new Blob([Uint8Array.from(atob(files[i]),c=>c.charCodeAt(0))],
                        {type:key==='hsrd'?'image/jpeg':'image/png'});
                    const canvas = await decode(blob);
                    const { mask } = await segment(canvas);
                    entries[view] = {canvas,mask};
                    const p = await profile(view,entries[view]);
                    data[view] = {mask:encode(p.mask)};
                }
                for (const [mode,kg] of [['weighted',weight],['height_only',null]]) {
                    const {values,lengths}=await solve(entries,height,kg);
                    data[mode]={values,lengths};
                }
                closeJobs();
            }
            return output;
        },cases);
        assert.deepEqual(errors,[]);
        return results;
    } finally {
        await browser.close();
    }
}

const request = await json(process.stdin);
const result = request.reviews ? await reviews(request.reviews) : await photos(request.photos,request.url);
console.log(JSON.stringify(result));
