import { asset, issue, serve } from './worker.mjs';
import { directMask, lightingIssue, modelInput, matteMask, solidColour } from './pixels.mjs';
import { poseInput, readPose } from './pose.mjs';
import { simd } from './support.mjs';

let runtime, session;
// Each instance is dedicated to either low-latency pose tracking or a
// high-resolution photo. Termination releases the entire WASM heap.
async function createSession(name,progress) {
    if (!simd) throw issue('simdRequired');
    if (session) return;
    if (!runtime) {
        const ort = await import('./ort.wasm.min.mjs');
        ort.env.wasm.numThreads = 1;
        ort.env.wasm.proxy = false;
        ort.env.wasm.wasmPaths = { mjs: new URL('./ort-wasm-simd-threaded.mjs', import.meta.url).href };
        ort.env.wasm.wasmBinary = (await asset('ort', progress)).buffer;
        runtime = ort;
    }
    const model = await asset(name, progress);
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

serve(async (command, { image, mode, width }, progress) => {
    if (command === 'prepare') {
        await createSession('pose',progress);
        return [true];
    }
    const quick = command === 'preview';
    if (!quick) {
        const direct = directMask(image, mode);
        if (direct) {
            // A real 0/1 mask may look black. Only check empty opaque inputs.
            if (direct.source==='mask' && !direct.mask.includes(1))
                throw issue(lightingIssue(image) || 'empty');
            return [direct, [direct.mask.buffer]];
        }
    }
    const lighting = lightingIssue(image,quick ? width : image.width);
    if (lighting && (quick || solidColour(image))) throw issue(lighting);
    await createSession(quick ? 'pose' : 'matte', progress);
    progress('segmenting');
    const { input, dims } = quick ? poseInput(image) : modelInput(image);
    const tensor = new runtime.Tensor('float32', input, dims);
    let answers;
    try {
        answers = await session.run({ [session.inputNames[0]]: tensor }, quick
            ? ['Identity','Identity_1','Identity_2','Identity_4'] : session.outputNames);
        const output = answers[session.outputNames[0]];
        const result = quick ? readPose(answers,width) : matteMask(image, output.data, output.dims);
        // Keep manual photos usable. A warning never changes the output mask.
        if (lighting) result.lighting = lighting;
        return [result, [result.mask.buffer]];
    } finally {
        tensor.dispose();
        for (const t of Object.values(answers || {})) t.dispose();
    }
});
