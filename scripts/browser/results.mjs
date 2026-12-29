import { $, say, t } from './language.mjs';
import { glb, save, limits, level, order } from './export.mjs';
import { adviceLinks, message } from './guide.mjs';
import { Overlay, sites } from './overlay.mjs';

let current, viewer, buffer, overlay, active;
let comparing = false;
const urls = new Set();
const primary = ['chest', 'waist', 'hip'];
const cm = m => (m * 100).toFixed(1);
const lengthNotes = {
    height:['腳底到頭頂的垂直高度。','Vertical distance from the soles to the crown.'],
    crotch_height:['地面到胯下的垂直高度。','Vertical distance from the floor to the crotch.'],
    shoulder_width:['左右肩關節中心的直線距離，從正面看最清楚。','Between shoulder joint centres. Best seen from the front.'],
    arm_length:['左肩經手肘到手腕，取上臂與前臂長度之和。','Left shoulder to elbow to wrist. The two segments are added.'],
    upper_arm_length:['左肩到左手肘的關節中心距離。','Between the left shoulder and elbow joint centres.'],
    forearm_length:['左手肘到左手腕的關節中心距離。','Between the left elbow and wrist joint centres.'],
    thigh_length:['左髖到左膝的關節中心距離。','Between the left hip and knee joint centres.'],
    shin_length:['左膝到左腳踝的關節中心距離。','Between the left knee and ankle joint centres.'],
};

// The table may be well below the model on a phone. Keep all dimensions
// available beside it too, without requiring another trip down the page.
function lineOptions() {
    const picker=$('measure-line');
    picker.replaceChildren(new Option(t('three'),'main'));
    for (const [name,keys] of [[say('長度與高度','Lengths and heights'),current.lengths],
                                [say('圍度','Circumferences'),current.paths]]) {
        const group=document.createElement('optgroup');
        group.label=name;
        for (const key of order) if (keys[key]) group.append(new Option(t(key),key));
        picker.append(group);
    }
    const custom=new Option(t('ruler'),'slice');
    custom.disabled=custom.hidden=true;
    picker.append(custom);
}

function encodedEdges(array) {
    const bytes = new Uint8Array(array.buffer,array.byteOffset,array.byteLength);
    let data = '';
    for (let i=0;i<bytes.length;i+=8192) data += String.fromCharCode(...bytes.subarray(i,i+8192));
    return btoa(data);
}

// Keep the standalone viewer identical to the copy in published Python
// studies. The browser app handles language changes for its own controls.
function rulerText() {
    if (!viewer?.limits) return;
    const {slider, target, message, hint, slice} = viewer;
    hint.textContent = slider.min+'–'+slider.max+say(' cm，每格 ',' cm · ')+slider.step+say(' cm',' cm steps');
    if (target.hasAttribute('aria-invalid')) {
        message.textContent = say('請輸入 '+slider.min+' 到 '+slider.max+' cm 之間的高度，間隔 '+slider.step+' cm。',
            'Enter '+slider.min+'–'+slider.max+' cm in '+slider.step+' cm steps.');
    } else if (message.textContent) {
        message.textContent = say('這個高度無法取得完整截面，請改選附近的位置。','No closed section here. Try a nearby height.');
    }
    if (slice) slider.setAttribute('aria-valuetext',say(
        '離地 '+slice.height_cm+' 公分，圍度 '+slice.girth_cm.toFixed(1)+' 公分',
        slice.height_cm+' cm above floor, circumference '+slice.girth_cm.toFixed(1)+' cm'));
}
for (const type of ['click','keydown','input']) $('ruler').addEventListener(type,rulerText);

// The native details "toggle" task can run after a user has already
// started typing. Synchronize with the open attribute before the next
// input event, keeping native summary keyboard behaviour.
const ruler = $('ruler');
new MutationObserver(() => {
    if (!current || !viewer?.torso?.length) return;
    if (ruler.open) viewer.slider.oninput();
    else if (viewer.active === 'slice') select(comparing ? 'waist' : 'main');
}).observe(ruler,{attributes:true,attributeFilter:['open']});

function showMode(value) {
    comparing = !!(value && overlay);
    $('mesh-mode').setAttribute('aria-pressed',String(!comparing));
    $('outline-mode').setAttribute('aria-pressed',String(comparing));
    $('outline-mode').hidden = !overlay;
    $('mesh-mode').disabled = !viewer;
    $('line-picker').hidden = comparing || !viewer;
    document.querySelector('.stage').hidden = comparing;
    for (const element of document.querySelectorAll('.view-tools,.views,.rotate'))
        element.hidden = comparing || !viewer;
    if (!comparing) {
        overlay?.close();
        viewer?.request();
    }
}

function select(key) {
    if (!current) return;
    if (comparing && !sites.includes(key) && key!=='slice') showMode(false);
    active=key;
    viewer?.select(key);
    if (comparing) overlay.show(key,viewer?.slice);
    if (key === 'slice') rulerText();
    $('measure-line').value=key;
    const length=current.lengths[key];
    $('length-note').hidden=!length;
    $('length-note').textContent=length
        ? t(key)+' '+cm(current.values[key])+' cm · '+say(...lengthNotes[key]) : '';
    for (const el of $('results').querySelectorAll('[data-select]'))
        el.setAttribute('aria-pressed', String(el.dataset.select === key));
    for (const el of $('overlay').querySelectorAll('[data-tape]'))
        el.setAttribute('aria-pressed', String(el.dataset.tape===key));
    const path = current.paths[key];
    $('tape-info').textContent = path
        ? say(`${t(key)}量測線平均離地 ${level(path).toFixed(1)} cm。`, `${t(key)} tape height averages ${level(path).toFixed(1)} cm above the floor.`)
        : length ? say('虛線連到量測點。讀數依 3D 模型計算，旋轉不影響數值。',
            'Dashed lines connect to the landmarks. The 3D reading stays the same as you rotate.')
        : say('點選尺寸可在模型上查看量測位置。', 'Select a measurement to see it on the model.');
}

export function resultText() {
    if (!current) return;
    const { sample, values, paths, inputs } = current;
    const flags = [...current.flags, ...current.advice];
    $('results-title').textContent = t(sample ? 'sampleResult' : 'yourResult');
    $('result-about').textContent = [sample === 'bodym' ? 'BodyM' : sample === 'comfi' ? 'COMFI' : '',
        inputs.height_cm + ' cm', inputs.weight_kg ? inputs.weight_kg + ' kg' : say('僅身高', 'Height only'),
        say('標準 A 姿勢', 'Standard A-pose'),
        ...current.editedViews.map(view=>say(t(view)+'剪影已修正',t(view)+' mask edited'))].filter(Boolean).join(' · ');
    const row = key => {
        const label = `<span>${t(key)}</span><strong>${cm(values[key])}</strong>`;
        return (paths[key] && (viewer || overlay && sites.includes(key))) || (viewer && current.lengths[key])
            ? `<button data-select="${key}">${label}</button>` : `<div>${label}</div>`;
    };
    $('primary').innerHTML = primary.map(row).join('');
    $('other-values').innerHTML = order.filter(k => !primary.includes(k)).map(row).join('');
    if (viewer) lineOptions();
    $('warnings').hidden = !flags.length;
    $('warnings').innerHTML = flags.map(key => `<p>${message(key, true)}</p>`).join('');
    if (!current.calibrated) {
        $('warnings').hidden = false;
        $('warnings').append(say('這次依可見輪廓進行純幾何擬合，沒有套用 BodyM 校正。', 'This fit uses visible geometry without BodyM calibration.'));
    }
    adviceLinks($('warnings'),flags);
    rulerText();
    select(active || 'main');
    if (!viewer) $('tape-info').textContent = '';
}

export function display(fit,inputs) {
    clearResult();
    current = fit;
    buffer = glb(fit);
    $('start').hidden = true;
    $('results').hidden = false;
    try {
        viewer ??= new window.DimensionViewer($('model'));
        if (!viewer.ruler) {
            viewer.bindRuler(ruler, select);
            ruler.ontoggle = null;
        }
        viewer.onRender=()=>{
            $('zoom-more').disabled=viewer.zoom>=viewer.maxZoom-.001;
            $('zoom-less').disabled=viewer.zoom<=.671;
        };
        viewer.load(buffer, fit.paths, fit.torso, encodedEdges(fit.edges), limits(fit), fit.lengths);
        $('render-error').hidden = true;
    } catch {
        viewer?.clear();
        viewer = null;
        $('render-error').hidden = false;
    }
    $('model').hidden = !viewer;
    if (fit.projection) overlay = new Overlay(fit,inputs);
    active = viewer || !overlay ? 'main' : 'waist';
    showMode(!viewer);
    resultText();
    $('results-title').focus({ preventScroll: true });
    window.scrollTo(0, 0);
}

export function clearResult() {
    overlay?.dispose();
    overlay = active = null;
    comparing = false;
    viewer?.clear();
    for (const url of urls) URL.revokeObjectURL(url);
    urls.clear();
    current = buffer = null;
    for (const id of ['result-about','primary','other-values','measure-line','length-note','tape-info','warnings'])
        $(id).replaceChildren();
    $('more').open = false;
    $('results').hidden = true;
    $('start').hidden = false;
}

$('results').addEventListener('click', event => {
    if (!current) return;
    const button = event.target.closest('button');
    if (!button) return;
    const { view, select: key, save: format, tape } = button.dataset;
    if (button.id==='mesh-mode') {
        showMode(false);
        select(active);
    }
    if (button.id==='outline-mode' && overlay) {
        showMode(true);
        select(sites.includes(active) || active==='slice' ? active : 'waist');
    }
    if (tape) select(tape);
    if (key) {
        select(key);
        if (button.closest('#other-values') && viewer && !comparing) {
            const model=document.querySelector('.model');
            const target=model.clientHeight<=innerHeight ? model : model.querySelector('.stage');
            target.scrollIntoView({block:'nearest'});
        }
    }
    if (view) viewer?.view(view);
    if (format) urls.add(save(format, current, buffer));
});
$('measure-line').onchange=event=>select(event.target.value);
$('zoom-less').onclick = () => viewer?.zoomBy(1 / 1.22);
$('zoom-more').onclick = () => viewer?.zoomBy(1.22);
$('reset-view').onclick = () => viewer?.view('angle');
