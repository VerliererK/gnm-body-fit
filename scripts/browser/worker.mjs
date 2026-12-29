export { asset, issue } from './resources.mjs';

export function serve(handle) {
    // Process one job at a time. The GNM instance holds one front/side pair.
    let ready = Promise.resolve();
    self.onmessage = event => {
        const { id, command, data } = event.data;
        const progress = (step, bytes, total) => self.postMessage({ id, progress: { step, bytes, total } });
        ready = ready.then(async () => {
            try {
                const [result, buffers = []] = await handle(command, data, progress);
                self.postMessage({ id, result }, buffers);
            } catch (err) {
                const code = typeof err.code === 'string' ? err.code : 'runtime';
                self.postMessage({ id, error: code });
            }
        });
    };
}
