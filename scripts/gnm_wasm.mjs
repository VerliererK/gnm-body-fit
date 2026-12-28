// Local runner for gnm_wasm.py. No Python reference outputs are exposed to WASM.
import { readFile, writeFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

// This same function runs inside Node and in the Chromium page.
async function run({ engine, inputs, folder, warmup, repeats }) {
    const browser = engine === 'chromium';
    const { createEngine } = await import(browser ? '/mesh.mjs' : '../wasm/mesh.mjs');
    const read = browser
        ? async name => new Uint8Array(await (await fetch('/' + name)).arrayBuffer())
        : async name => (await import('node:fs/promises')).readFile(folder + '/' + name);
    const wasm = await read('gnm_mesh.wasm');
    const model = await read('model.bin');
    const coefficients = await read('calibration.bin');
    const masks = await read('masks.bin');
    const start = performance.now();
    const core = await createEngine(wasm);
    await core.loadCalibration(coefficients, inputs.coefficients_sha256);
    const body = await core.loadModel(model, inputs.model_sha256);
    const init_ms = performance.now() - start;
    const xs = Object.values(inputs.parameters);
    const times = [];
    for (let i = 0; i < warmup + repeats; i++) {
        const x = xs[i % xs.length];
        const t = performance.now();
        body.generate(x);
        times.push(performance.now() - t);
    }
    const arrays = [body.faces.slice()];
    const measured = {};
    for (const [name, x] of Object.entries(inputs.parameters)) {
        const { vertices, joints } = body.generate(x);
        arrays.push(vertices.slice(), joints.slice());
        const t = performance.now();
        measured[name] = body.measure();
        measured[name].time_ms = performance.now() - t;
        measured[name].torso = body.torsoProfile(measured[name].bounds);
    }
    // Independently solve for the shape using the silhouettes and stature.
    const pairs = {};
    for (const pair of inputs.pairs) {
        const entry = { fits: {} };
        const t0 = performance.now();
        for (const view of ['front', 'side']) {
            const { offset, width, height } = pair[view];
            const mask = masks.subarray(offset, offset + width * height);
            const profile = core.setMask(view, width, height, mask);
            entry[view] = ['width', 'span', 'total', 'centre', 'count'].flatMap(k => Array.from(profile[k]));
        }
        entry.profile_ms = performance.now() - t0;
        const { full, compact } = core.descriptors();
        entry.features = [...full, ...compact];
        for (const job of pair.jobs) {
            const t = performance.now();
            const result = body.fit(pair.height_cm, job.weight_kg, job.geometry);
            const time_ms = performance.now() - t;
            const { vertices, joints, values, steps, flags, cameras, targets, score, parameters } = result;
            arrays.push(vertices.slice(), joints.slice());
            entry.fits[job.key] = {
                values, targets, flags, steps, cameras, score, time_ms,
                projection: result.projection,
                parameters: Array.from(parameters),
            };
        }
        pairs[pair.key] = entry;
    }
    const blob = new Blob(arrays);
    // Playwright transports JSON values. Encode after timing the WASM calls.
    const data = browser ? await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result.split(',')[1]);
        reader.onerror = () => reject(reader.error);
        reader.readAsDataURL(blob);
    }) : new Uint8Array(await blob.arrayBuffer());
    return {
        data,
        stats: {
            memory_bytes: body.memoryBytes,
            init_ms,
            first_ms: times[0],
            times_ms: times.slice(warmup),
            measured,
            pairs,
        },
    };
}

async function inChromium(options) {
    const { CHROMIUM_EXECUTABLE, PLAYWRIGHT_CORE } = process.env;
    if (!CHROMIUM_EXECUTABLE) throw Error('Set CHROMIUM_EXECUTABLE to an installed Chromium');
    const { chromium } = createRequire(import.meta.url)(PLAYWRIGHT_CORE || 'playwright-core');
    const browser = await chromium.launch({ executablePath: CHROMIUM_EXECUTABLE });
    try {
        const page = await browser.newPage({ serviceWorkers: 'block' });
        // Virtual loopback origin for module loading and Web Crypto. No HTTP server.
        const origin = 'http://127.0.0.1';
        const files = new Map([
            ['/mesh.mjs', fileURLToPath(new URL('../wasm/mesh.mjs', import.meta.url))],
            ['/gnm_mesh.wasm', join(options.folder, 'gnm_mesh.wasm')],
            ['/model.bin', join(options.folder, 'model.bin')],
            ['/calibration.bin', join(options.folder, 'calibration.bin')],
            ['/masks.bin', join(options.folder, 'masks.bin')],
        ]);
        await page.route('**/*', route => {
            const url = new URL(route.request().url());
            if (url.origin !== origin) return route.abort();
            if (url.pathname === '/') {
                return route.fulfill({ contentType: 'text/html', body: '<!doctype html>' });
            }
            if (!files.has(url.pathname)) return route.abort();
            return route.fulfill({ path: files.get(url.pathname) });
        });
        await page.goto(origin);
        const result = await page.evaluate(run, { ...options, folder: undefined });
        result.data = Buffer.from(result.data, 'base64');
        result.stats.runtime = 'Chromium ' + browser.version();
        return result;
    } finally {
        await browser.close();
    }
}

const [folder, engine, warmup, repeats] = process.argv.slice(2);
if (!['node', 'chromium'].includes(engine)) throw Error('Expected node or chromium');
const inputs = JSON.parse(await readFile(join(folder, 'parameters.json'), 'utf8'));
const options = { folder, engine, inputs, warmup: Number(warmup), repeats: Number(repeats) };
const { data, stats } = engine === 'chromium' ? await inChromium(options) : await run(options);
if (engine === 'node') stats.runtime = process.version;
await writeFile(join(folder, 'mesh.bin'), data);
console.log(JSON.stringify(stats));
