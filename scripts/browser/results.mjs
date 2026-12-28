import { $, say, t } from './language.mjs';
import { glb, save, limits, level, order } from './export.mjs';
import { message } from './guide.mjs';

let current, viewer, buffer;
const urls = new Set();
const primary = ['chest', 'waist', 'hip'];
const cm = m => (m * 100).toFixed(1);

function select(key) {
    if (!current) return;
    viewer?.select(key);
    for (const el of $('results').querySelectorAll('[data-select]'))
        el.setAttribute('aria-pressed', String(el.dataset.select === key));
    const path = current.paths[key];
    $('tape-info').textContent = path
        ? say(`${t(key)}量測線平均離地 ${level(path).toFixed(1)} cm。`, `${t(key)} tape height averages ${level(path).toFixed(1)} cm above the floor.`)
        : say('點選圍度可在模型上查看量測位置。', 'Select a girth to locate its tape on the model.');
}

export function resultText() {
    if (!current) return;
    const { sample, values, paths, inputs, flags } = current;
    $('results-title').textContent = t(sample ? 'sampleResult' : 'yourResult');
    $('result-about').textContent = [sample === 'bodym' ? 'BodyM' : sample === 'comfi' ? 'COMFI' : '',
        inputs.height_cm + ' cm', inputs.weight_kg ? inputs.weight_kg + ' kg' : say('僅身高', 'Height only'),
        say('標準 A 姿勢', 'Standard A-pose')].filter(Boolean).join(' · ');
    const row = key => {
        const label = `<span>${t(key)}</span><strong>${cm(values[key])}</strong>`;
        return paths[key] && viewer
            ? `<button data-select="${key}">${label}</button>` : `<div>${label}</div>`;
    };
    $('primary').innerHTML = primary.map(row).join('');
    $('other-values').innerHTML = order.filter(k => !primary.includes(k)).map(row).join('');
    $('warnings').hidden = !flags.length;
    $('warnings').innerHTML = flags.map(key => `<p>${message(key, true)}</p>`).join('');
    if (!current.calibrated) {
        $('warnings').hidden = false;
        $('warnings').append(say('這次依可見輪廓進行純幾何擬合，沒有套用 BodyM 校正。', 'This fit uses visible geometry without BodyM calibration.'));
    }
    viewer?.updateRulerHint();
    if ($('ruler').open && viewer) viewer.slider.oninput();
    else select(viewer?.active || 'main');
    if (!viewer) $('tape-info').textContent = '';
}

export function display(fit) {
    clearResult();
    current = fit;
    buffer = glb(fit);
    $('start').hidden = true;
    $('results').hidden = false;
    try {
        viewer ??= new window.BodyViewer($('model'), say);
        if (!viewer.ruler) viewer.bindRuler($('ruler'), select);
        viewer.load(buffer, fit.paths, null, fit.edges, limits(fit));
        $('render-error').hidden = true;
    } catch {
        viewer?.clear();
        viewer = null;
        $('render-error').hidden = false;
    }
    $('model').hidden = !viewer;
    document.querySelectorAll('.view-tools, .views, .rotate').forEach(el => el.hidden = !viewer);
    resultText();
    $('results-title').focus({ preventScroll: true });
    window.scrollTo(0, 0);
}

export function clearResult() {
    viewer?.clear();
    for (const url of urls) URL.revokeObjectURL(url);
    urls.clear();
    current = buffer = null;
    for (const id of ['result-about', 'primary', 'other-values', 'tape-info', 'warnings']) $(id).replaceChildren();
    $('more').open = false;
    $('results').hidden = true;
    $('start').hidden = false;
}

$('results').addEventListener('click', event => {
    if (!current) return;
    const button = event.target.closest('button');
    if (!button) return;
    const { view, select: key, save: format } = button.dataset;
    if (key) select(key);
    if (view) viewer?.view(view);
    if (format) urls.add(save(format, current, buffer));
});
$('zoom-less').onclick = () => viewer?.zoomBy(1 / 1.22);
$('zoom-more').onclick = () => viewer?.zoomBy(1.22);
$('reset-view').onclick = () => viewer?.view('angle');
