import { asset, issue, serve } from './worker.mjs';
import { directMask, modelInput, matteMask } from './pixels.mjs';

let runtime, session;
async function createSession(progress) {
    if (session) return;
    if (!runtime) {
        const ort = await import('./ort.wasm.min.mjs');
        ort.env.wasm.numThreads = 1;
        ort.env.wasm.proxy = false;
        ort.env.wasm.wasmPaths = { mjs: new URL('./ort-wasm-simd-threaded.mjs', import.meta.url).href };
        ort.env.wasm.wasmBinary = (await asset('ort', progress)).buffer;
        runtime = ort;
    }
    const model = await asset('matte', progress);
    progress('loading');
    try {
        session = await runtime.InferenceSession.create(model, {
            executionProviders: ['wasm'], enableCpuMemArena: false, enableMemPattern: false,
        });
        runtime.env.wasm.wasmBinary = undefined;
    } catch {
        throw issue('runtime');
    }
}

serve(async (command, { image, mode }, progress) => {
    const quick = command === 'preview';
    if (!quick) {
        const direct = directMask(image, mode);
        if (direct) return [direct, [direct.mask.buffer]];
    }
    await createSession(progress);
    progress('segmenting');
    // A landscape frame loses too many rows if the same long side is used
    // in both orientations. Keep the full frame for off-centre subjects.
    const previewSize = image.width > image.height ? 704 : 416;
    const { input, dims } = modelInput(image, quick ? previewSize : 960);
    const tensor = new runtime.Tensor('float32', input, dims);
    const answers = await session.run({ img: tensor });
    try {
        const output = answers[session.outputNames[0]];
        const result = matteMask(image, output.data, output.dims);
        return [result, [result.mask.buffer]];
    } finally {
        tensor.dispose();
        for (const t of Object.values(answers)) t.dispose();
    }
});
