import { $, language, localize, say, t } from './language.mjs';
import { adviceLinks, message, panel, photoAdvice, showGuide as guideDialog, viewIssues } from './guide.mjs';
import { checkPair, closeJobs, decode, profile, segment, solve } from './jobs.mjs';
import { checkPose } from './pose-check.mjs';
import { edit, thumbnail } from './editor.mjs';
import { camera, stopCamera } from './capture.mjs';
import { selfie } from './selfie.mjs';
import { practice } from './practice.mjs';
import { display, clearResult, resultText } from './results.mjs';
import { samples, review } from './assets.mjs';
import { tiltWarning } from './review.mjs';
import './info.mjs';
import { register } from './offline.mjs';
import { simd } from './support.mjs';

const slots = ['front','side'];
const cards = {};
const manual = new Set();
let views = {}, example = null, pair = {}, version = 0, operation;
const unsupported = !window.isSecureContext || !window.WebAssembly || !window.Worker || !crypto.subtle;
const takePhoto = !unsupported && simd && typeof navigator.mediaDevices?.getUserMedia==='function'
    ? activate : null;

function validation() {
    const height = $('height').valueAsNumber;
    const weight = $('weight').value ? $('weight').valueAsNumber : null;
    if (!Number.isFinite(height) || height < 120 || height > 230) return 'height';
    if ($('weight').validity.badInput || (weight !== null && (!Number.isFinite(weight) || weight < 20 || weight > 300))) return 'weight';
    return null;
}
function checkInputs(force = false) {
    const key = validation();
    const show = key && (force || $(key).value || $(key).validity.badInput);
    $('inputs-error').hidden = !show;
    $('inputs-error').textContent = show ? message(key) : '';
    for (const field of ['height','weight']) {
        if (show && field === key) $(field).setAttribute('aria-invalid','true');
        else $(field).removeAttribute('aria-invalid');
    }
    if (key && force) $(key).focus();
    return key;
}
function ready() {
    const missing = slots.filter(k => !views[k]);
    const needs = [];
    const invalid = validation();
    if (invalid) needs.push(t(invalid === 'height' ? 'stature' : 'mass'));
    needs.push(...missing.map(k => t(k + 'Title')));
    $('remaining').textContent = needs.length
        ? say('還需要', 'Needed') + ' · ' + needs.join(say('、', ', '))
        : pair.error ? say('請先檢查兩張照片。','Check both photos first.')
        : say('已備妥兩張照片。','Both photos are ready.');
    $('build').disabled = !!(missing.length || pair.error || pair.pending || unsupported);
    const fix = $('build').disabled ? null : invalid;
    $('build').querySelector('span').textContent = fix==='height' ? say('填寫身高','Enter height')
        : fix==='weight' ? say('確認體重','Check weight') : t('build');
    $('build').querySelector('[data-icon="cube"]').hidden = !!fix;
    $('swap').hidden = !!missing.length;
    $('pair-camera').hidden = !takePhoto || missing.length !== 2;
    $('pose-link').hidden = missing.length !== 1;
    $('pose-link').querySelector('span').textContent = missing.length===1
        ? say(t(missing[0])+'姿勢',t(missing[0])+' pose') : t('poseGuide');
    $('clear').hidden = !($('height').value || $('weight').value || Object.keys(views).length);
    $('sample-banner').hidden = !example;
    $('feedback').hidden = true;
    $('feedback').textContent = '';
}
function cardText(view) {
    const card = cards[view];
    const item = views[view];
    const title = t(view+'Title');
    const pose = card.querySelector('.pose');
    pose.querySelector('canvas').hidden = !item;
    pose.querySelector('.figure').hidden = !!item;
    pose.querySelector('.brackets').toggleAttribute('hidden', !!item);
    pose.classList.toggle('filled',!!item);
    pose.setAttribute('aria-label', title + ' · ' + (item ? t('edit') : t('poseGuide')));
    card.querySelector('.badge').textContent = title;
    card.querySelector('.photo-copy h3').textContent = title;
    card.querySelector('.photo-copy p').textContent = item ?
        (item.edited ? say('已手動修正','Edited mask') :
            item.source === 'ppmattingv2' ? say('已在裝置上去背','Background removed') :
            item.source === 'alpha' ? say('已使用透明背景','Transparent cutout') : say('已使用黑白剪影','Black-and-white mask'))
        : t(view+'Tip');
    card.querySelector('.review').hidden = !item;
    for (const [key,label] of [['camera','camera'],['file','album'],['remove','remove'],['edit','edit'],['compare','poseCheck']])
        card.querySelector('[data-action="'+key+'"]').setAttribute('aria-label',title+' · '+t(label));
    const report = card.querySelector('.assessment');
    report.hidden = !item;
    const summary=report.querySelector('[role="status"]');
    if (item) {
        const issues = viewIssues(view,item);
        report.classList.toggle('warn',!!issues.length);
        summary.innerHTML = issues.length ? issues.map(key=>`<p>${message(key)}</p>`).join('') :
            `<i data-icon="check"></i>${say('已擷取剪影，請確認頭腳','Check head and feet in mask')}`;
        localize(summary);
    } else summary.replaceChildren();
}
function renderPair() {
    const notice = $('pair-notice');
    const list = pair.error ? [pair.error] : (pair.flags || []).filter(k =>
        !slots.some(view => views[view]?.profile.flags.includes(k)));
    if (pair.tilt) list.push('tilt_' + pair.tilt);
    notice.innerHTML = list.map(k=>`<p>${message(k)}</p>`).join('');
    adviceLinks(notice,list);
    notice.hidden = !list.length;
    notice.classList.toggle('danger',!!pair.error);
    ready();
}
function redraw() {
    for (const view of slots) {
        cardText(view);
        const canvas = cards[view].querySelector('canvas');
        if (views[view]) thumbnail(canvas,views[view]);
        else canvas.width = canvas.height = 1;
    }
    renderPair();
}
async function update(next, source = null) {
    const ticket = ++version;
    views = next;
    example = source;
    pair = { pending: !!(views.front && views.side) };
    redraw();
    if (!pair.pending) return;
    try {
        const result = await checkPair(views);
        if (ticket === version) {
            pair = result;
            pair.tilt = tiltWarning(views.front.profile.review?.tilt,
                views.side.profile.review?.tilt, review.tilt);
        }
    } catch (error) {
        if (ticket === version) pair = { error: error.code || 'runtime' };
    }
    if (ticket === version) renderPair();
}
function notice(code) {
    $('feedback').textContent = message(code);
    $('feedback').hidden = false;
    $('feedback').focus();
}
function stop() {
    if (!operation) return;
    operation.abort();
    operation = null;
    closeJobs();
    $('busy').close();
}
async function run(title, action, recover) {
    if (operation) return;
    const controller = new AbortController();
    const { signal } = controller;
    operation = controller;
    $('operation').textContent = title;
    $('progress').removeAttribute('value');
    $('status').textContent = say('準備中…','Preparing…');
    $('feedback').hidden = true;
    $('busy').showModal();
    const progress = ({step,bytes,total}) => {
        if (signal.aborted) return;
        const item = {
            ort:'ONNX Runtime', matte:'PP-MattingV2', simd:'GNM WASM', scalar:'GNM WASM',
            body:'GNM Body V4', calibration:'BodyM', review:say('檢查入鏡範圍','Framing checks'),
        }[step];
        if (total && item) {
            $('progress').value = bytes * 100 / total;
            $('status').textContent = `${item} · ${(bytes/1e6).toFixed(1)} / ${(total/1e6).toFixed(1)} MB`;
        } else {
            $('progress').removeAttribute('value');
            $('status').textContent = {
                loading:say('載入去背模型…','Starting the photo model…'),
                segmenting:say('分離人物與背景…','Separating person and background…'),
                fitting:say('擬合網格並量取 19 項尺寸…','Fitting the mesh and measuring 19 dimensions…'),
            }[step] || say('檢查輪廓…','Checking outline…');
        }
    };
    const check = () => { if (signal.aborted) throw Object.assign(Error('cancelled'),{code:'cancelled'}); };
    try {
        const finish = await action({progress,signal,check});
        check();
        $('busy').close();
        operation = null;
        await finish?.();
    } catch (error) {
        if (signal.aborted) return;
        if (operation === controller) {
            operation = null;
            $('busy').close();
        }
        if (error.code !== 'cancelled' && !recover?.(error.code)) notice(error.code);
    }
}
async function inspect(view,canvas,job) {
    job.check();
    const {mask,source,lighting} = await segment(canvas,job.progress);
    job.check();
    const entry = {canvas,mask,original:mask,source,lighting};
    try {
        entry.profile = await profile(view,entry,job.progress);
    } catch (error) {
        if (lighting && ['empty','area','tiny','torso','missing'].includes(error.code))
            throw Object.assign(Error(lighting),{code:lighting});
        throw error;
    }
    job.check();
    return entry;
}
function addPhotos(sources) {
    const keys = Object.keys(sources);
    const first = keys[0], both = keys.length === 2;
    const additions = {};
    let current = first;
    const process = () => run(both ? t('photoPair') : t(first+'Title'), async job => {
        for (const [i,view] of keys.entries()) {
            if (additions[view]) continue;
            current = view;
            if (both) $('operation').textContent = (i+1)+' / 2 · '+t(view+'Title');
            const source = sources[view];
            const canvas = source instanceof HTMLCanvasElement ? source : await decode(source);
            additions[view] = await inspect(view,canvas,job);
        }
        current = null;
        return async () => {
            // Never pair a person's photo or stature with a demonstration.
            if (example) {
                for (const field of ['height','weight']) if (!manual.has(field)) $(field).value = '';
            }
            await update(example ? additions : {...views,...additions});
            if (pair.error) $('swap').focus();
            else cards[first].querySelector('[data-action="edit"]').focus({preventScroll:true});
        };
    }, code => {
        // Keep a confirmed shot in memory through a failed model download.
        // The retry buttons own these references only while this dialog is open.
        const temporary = ['network','integrity','runtime','worker'].includes(code);
        if (!current || (!temporary && !both)) return false;
        const other = current === 'front' ? 'side' : 'front';
        panel(t(current+'Title')+' · '+say('處理中斷','Processing stopped'), `
            <p class="notice">${message(code)}</p>
            <p>${say('這次加入的照片暫留在分頁中。關閉視窗會捨棄新照片，保留原本的內容。',
                'The new photos are still in this tab. Closing this dialog discards them and keeps your earlier inputs.')}</p>
            <div class="modal-actions">
                <button class="outline" data-close>${say('捨棄','Discard')}</button>
                ${both?`<button class="outline" id="keep-other">${say('只用'+t(other)+'照','Keep '+t(other).toLowerCase()+' only')}</button>`:''}
                ${temporary?`<button class="primary" id="retry-photo">${say('重新處理','Retry')}</button>`:''}
            </div>`, 'info');
        if (temporary) $('retry-photo').onclick = () => {
            $('modal').close();
            process();
        };
        if (both) $('keep-other').onclick = () => {
            $('modal').close();
            add(other,sources[other]);
        };
        return true;
    });
    process();
}
function add(view,source) { addPhotos({[view]:source}); }
function choosePhoto(view) {
    if ($('modal').open) $('modal').close();
    cards[view].querySelector('input').click();
}
function activate(view) {
    camera(view,{
        accept: canvas => add(view,canvas),
        choose: () => choosePhoto(view),
    });
}
function preparePair(sound) {
    selfie(addPhotos,() => activate('front'),() => choosePhoto('front'),sound);
    $('pair-steady').focus({preventScroll:true});
}
function showGuide(first,take) {
    // The diagrams and rehearsal also work for people taking their photos
    // outside the app. No camera, speech service or inference is needed.
    let sound;
    const setupPair = take && !views.front && !views.side ? preparePair : null;
    guideDialog(first,take,back=>practice(sound,null,enabled=>{
        sound = enabled;
        back();
    },{fromGuide:true,setupPair}));
}
function editView(view) {
    const current = views[view];
    if (current) edit(view,current,entry => update({...views,[view]:entry},example));
    else showGuide(view,takePhoto);
}
function poseCheck(view,fromResult=false) {
    if (!views[view]) return;
    checkPose(view,views[view],{
        pair, reference:cards[view].querySelector('.figure'),
        edit:editView, retake:takePhoto, choose:choosePhoto,
        guide:slot=>showGuide(slot,fromResult ? null : takePhoto),
        back:fromResult ? () => {
            $('modal').close();
            $('back').click();
            cards[view].querySelector('[data-action="edit"]').focus();
        } : null,
    });
}
for (const box of [$('warnings'),$('pair-notice')]) {
    box.onclick=event=>{
        const view=event.target.closest('button')?.dataset.advice;
        const result=box===$('warnings');
        if (view==='setup') showGuide('setup',result ? null : takePhoto);
        else if (view) poseCheck(view,result);
    };
}
function makeCard(view) {
    const card = $('card').content.firstElementChild.cloneNode(true);
    cards[view] = card;
    card.id = 'card-'+view;
    if (!takePhoto) {
        card.querySelector('[data-action="camera"]').hidden = true;
        card.querySelector('.choose').classList.add('file-only');
    }
    card.querySelector('.figure').src = './'+view+'.svg';
    const input = card.querySelector('input');
    input.id = 'file-'+view;
    input.onchange = () => {
        const file = input.files?.[0];
        input.value = '';
        if (file) add(view,file);
    };
    card.onclick = event => {
        const action = event.target.closest('button')?.dataset.action;
        if (action === 'compare') poseCheck(view);
        if (action === 'camera') takePhoto?.(view);
        if (action === 'file') input.click();
        if (action === 'edit' || action === 'details') editView(view);
        if (action === 'remove') {
            const next = {...views};
            delete next[view];
            update(next,example);
            card.querySelector('[data-action="file"]').focus();
        }
    };
    card.ondragover = e => { e.preventDefault(); card.classList.add('over'); };
    card.ondragleave = () => card.classList.remove('over');
    card.ondrop = e => {
        e.preventDefault();
        card.classList.remove('over');
        const file = e.dataTransfer.files[0];
        if (file && !unsupported && !operation && !$('modal').open) add(view,file);
    };
    $('cards').append(card);
}
function build() {
    if (checkInputs(true) || !views.front || !views.side || pair.error) return;
    const height = $('height').valueAsNumber;
    const weight = $('weight').value ? $('weight').valueAsNumber : null;
    run(t('build'), async ({progress}) => {
        const result = await solve(views,height,weight,progress);
        result.inputs = {height_cm:height,weight_kg:weight,front:views.front.source,side:views.side.source};
        result.editedViews = slots.filter(view=>views[view].edited);
        result.advice = slots.flatMap(view => photoAdvice(views[view]).map(part => view+'_'+part));
        if (pair.tilt) result.advice.push('tilt_' + pair.tilt);
        result.sample = example;
        return () => display(result,views);
    });
}
function sample(key) {
    const settings = samples[key];
    const next = {};
    run(key === 'bodym' ? 'BodyM' : 'COMFI', async job => {
        for (const view of slots) {
            const response = await fetch(settings[view],{signal:job.signal,credentials:'omit'});
            if (!response.ok) throw Object.assign(Error('network'), {code:'network'});
            const canvas = await decode(await response.blob());
            next[view] = await inspect(view,canvas,job);
        }
        return async () => {
            manual.clear();
            $('height').value = settings.height_cm;
            $('weight').value = settings.weight_kg;
            checkInputs();
            await update(next,key);
            if (!pair.error) build();
        };
    });
}
function examples() {
    const confirm = !example && ($('height').value || $('weight').value || Object.keys(views).length);
    const body = panel(t('moreExamples'), `
        ${confirm ? `<p class="notice">${say('選擇範例會取代目前的身高、體重和照片。','Choosing an example replaces your current height, weight and photos.')}</p>` : ''}
        <button class="sample-choice" data-example="bodym">
          <img alt="" src="bodym-front.png"><span><b>BodyM · ${say('真人剪影','Silhouettes')}</b>
          <small>${say('直接擬合正側面剪影，約 56 MB。','Fit two public masks directly, about 56 MB.')}</small></span><i data-icon="right"></i>
        </button>
        <button class="sample-choice" data-example="comfi" ${simd ? '' : 'hidden disabled'}>
          <img alt="" src="comfi-front.png"><span><b>COMFI · ${say('實拍去背','Real photos')}</b>
          <small>${say('先去背再擬合，約 106 MB。側面取自行走片段，可觀察姿勢提醒。','Remove the background and fit, about 106 MB. The walking side frame demonstrates pose feedback.')}</small></span><i data-icon="right"></i>
        </button>`, 'info');
    body.querySelectorAll('[data-example]').forEach(button => button.onclick = () => {
        $('modal').close();
        sample(button.dataset.example);
    });
}

function clearSession() {
    manual.clear();
    stop();
    stopCamera();
    if ($('modal').open) $('modal').close();
    closeJobs();
    clearResult();
    $('height').value = $('weight').value = '';
    checkInputs();
    update({});
    $('modal-body').replaceChildren();
    $('operation').textContent = $('status').textContent = '';
}

$('language').onclick = () => {
    language(true);
    checkInputs();
    redraw();
    resultText();
};
$('clear').onclick = () => {
    const content = panel(say('清除這次的資料？','Clear this session?'), `
        <p>${say('將移除分頁中的照片、身高、體重、剪影與 3D 模型。已下載的檔案和公開模型快取會保留。','This removes photos, height, weight, masks and the 3D result from the tab. Downloads and public model caches remain.')}</p>
        <div class="modal-actions"><button class="outline" data-close>${t('cancel')}</button>
        <button class="primary" id="confirm-clear">${t('clear')}</button></div>`,'info');
    content.querySelector('#confirm-clear').onclick = () => {
        clearSession();
        $('height').focus({preventScroll:true});
        window.scrollTo(0,0);
    };
};
$('guide').onclick = () => showGuide('setup',takePhoto);
$('own').onclick = () => {
    clearSession();
    $('height').focus();
};
$('pair-camera').onclick = () => preparePair();
$('pose-link').onclick = () => showGuide(views.front ? 'side' : 'front',takePhoto);
$('swap').onclick = () => {
    if (!views.front || !views.side) return;
    run(t('swap'),async job => {
        const next = {front:{...views.side},side:{...views.front}};
        for (const view of slots) {
            next[view].profile = await profile(view,next[view],job.progress);
            job.check();
        }
        return () => update(next,example);
    });
};
$('sample').onclick = () => {
    if ($('height').value || $('weight').value || Object.keys(views).length) examples();
    else sample('bodym');
};
$('sample-more').onclick = examples;
$('build').onclick = build;
$('back').onclick = () => {
    clearResult();
    window.scrollTo(0,0);
    $('height').focus({preventScroll:true});
};
$('modal').addEventListener('click',e => {
    if (e.target.closest('[data-close]')) $('modal').close();
});
$('modal').addEventListener('close',() => {
    if (!$('modal').open) $('modal-body').replaceChildren();
});
$('cancel').onclick = stop;
$('busy').addEventListener('cancel',e => { e.preventDefault(); stop(); });
for (const field of ['height','weight']) {
    $(field).oninput = () => {
        manual.add(field);
        $('inputs-error').hidden = true;
        $(field).removeAttribute('aria-invalid');
        ready();
    };
    $(field).onblur = () => checkInputs();
    $(field).onkeydown = e => {
        if (e.key === 'Enter') {
            if (!$('build').disabled) build();
            else if (field === 'height') $('weight').focus();
            else cards[views.front ? 'side' : 'front'].querySelector('[data-action="file"]').focus();
        }
    };
}
window.addEventListener('pagehide', clearSession);
window.addEventListener('dragover', e => e.preventDefault());
window.addEventListener('drop', e => e.preventDefault());
for (const slot of slots) makeCard(slot);
if (!unsupported && !takePhoto) {
    $('limited').hidden = false;
    $('limited').dataset.t = simd ? 'noCamera' : 'maskOnly';
}
if (!unsupported && !simd) {
    $('instructions').querySelector('span').dataset.t = 'maskSize';
    $('sample-more').hidden = true;
    $('sample').classList.add('single');
}
language();
redraw();
$('unsupported').hidden = !unsupported;
if (unsupported) {
    for (const el of $('start').querySelectorAll('button:not(#guide), input')) el.disabled = true;
    $('offline').hidden = true;
} else register();
function clearGuideHash() {
    if (location.hash==='#guide') history.replaceState(history.state,'',location.pathname+location.search);
}
function openLinkedGuide() {
    if (location.hash!=='#guide') return;
    // A same-tab link must never replace a live camera, edits or a busy dialog.
    if ($('modal').open || $('busy').open) { clearGuideHash(); return; }
    const editing = $('results').hidden;
    if (editing) $('guide').focus({preventScroll:true});
    showGuide('setup',editing ? takePhoto : null);
    $('modal').addEventListener('close',clearGuideHash,{once:true});
}
window.addEventListener('hashchange',openLinkedGuide);
openLinkedGuide();
