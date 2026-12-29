import { $, localize, say, t } from './language.mjs';
import { diagrams, floorGuide } from './diagrams.mjs';

const messages = {
    simdRequired: ['這張照片需要自動去背。請使用支援 WebAssembly SIMD 的新版瀏覽器，或選擇黑白剪影或透明背景圖。', 'This photo needs background removal. Use a browser with WebAssembly SIMD or choose a black-and-white silhouette or a transparent cutout.'],
    network: ['公開模型下載中斷。請檢查網路後重試，照片仍留在這台裝置。', 'A public model could not be downloaded. Check your connection and try again. Photos stay on this device.'],
    integrity: ['公開模型檔不完整，請連線重試。', 'The model file is incomplete. Reconnect and try again.'],
    worker: ['瀏覽器無法啟動背景處理。請用最新版 Safari、Chrome、Edge 或 Firefox 重試。', 'A background worker could not start. Try the latest Safari, Chrome, Edge or Firefox.'],
    runtime: ['瀏覽器無法完成運算。請關閉其他分頁後重試，或改用透明背景圖或黑白剪影。', 'Processing failed. Close other tabs and try again or use a transparent image or a black-and-white mask.'],
    decode: ['無法讀取這張照片。請改用 JPEG、PNG，或轉成瀏覽器支援的格式。', 'This image cannot be opened here. Try JPEG, PNG or another format supported by your browser.'],
    size: ['請選擇長寬各至少 48 px、總像素不超過 5,000 萬且小於 50 MiB 的照片。', 'Use an image at least 48 px per side, up to 50 megapixels and 50 MiB.'],
    mask: ['剪影大小異常，請改用一般比例的直式照片。', 'Unusual mask dimensions. Try a portrait photo with a typical aspect ratio.'],
    empty: ['找不到人物。請單人入鏡，移到光線均勻、與衣服顏色不同的背景前。', 'No person found. Stand alone against a contrasting background in even light.'],
    dark: ['畫面太暗，請確認鏡頭沒被擋住，並均勻補光。', 'The frame is too dark. Uncover the lens and light yourself evenly.'],
    bright: ['畫面太亮，請避開直射鏡頭的光源。', 'The frame is too bright. Keep direct light out of the lens.'],
    flat: ['看不清輪廓。請檢查鏡頭，換到與衣服顏色不同的背景前。', 'No clear outline. Check the lens and use a background that contrasts with your clothes.'],
    area: ['人物區域太大或太小。請從頭到腳完整入鏡，約占畫面高度八成。', 'The subject is too large or small. Frame the whole body at about 80% of the image height.'],
    tiny: ['人物太小。請靠近相機，讓全身占畫面高度約八成。', 'Move closer so your whole body fills about 80% of the frame.'],
    missing: ['剪影有大片缺漏。請檢查光線與衣服和背景的對比。', 'Large parts of the silhouette are missing. Check lighting and contrast.'],
    torso: ['找不到完整軀幹。請確認畫面只有一人，頭腳都入鏡。', 'No clear torso found. Include one person from head to toe.'],
    duplicate: ['兩張輪廓相同。請保留一張正面，另一張換成轉滿 90° 的側面照。', 'The silhouettes match. Keep one front view and use a 90° side view for the other.'],
    two_side: ['兩張都像側面。請把第一張換成雙臂微張的正面照。', 'Both look like side views. Replace the first with a front view with arms slightly out.'],
    two_front: ['兩張都像正面。請把第二張換成肩髖一起轉滿 90° 的側面照。', 'Both look like front views. Replace the second with a 90° side view.'],
    swapped: ['正面與側面可能放反了。請先交換兩張照片。', 'The views appear to be reversed. Swap them first.'],
    no_pair: ['請先加入正面與側面全身照。', 'Add a full-length front and side view first.'],
    height: ['請輸入 120–230 cm 的赤腳身高。', 'Enter your barefoot height between 120 and 230 cm.'],
    weight: ['體重可留白，或輸入 20–300 kg。', 'Enter 20–300 kg or leave weight blank.'],
    calibration: ['無法載入校正檔，請確認連線後重新試算。', 'Calibration unavailable. Check your connection and try again.'],
    prediction: ['無法從這組剪影估算身形，請檢查身高和兩張照片。', 'Check your height and both silhouettes before trying again.'],
    section: ['網格無法形成完整量測線，請檢查剪影與身高。', 'A tape could not be closed on the mesh. Check the silhouettes and height.'],
    fit: ['無法完成擬合。請確認身高、體重、兩張照片的方向與入鏡範圍。', 'Fitting failed. Check height, weight, orientation and framing.'],
    small: ['人物偏小，請靠近一點，或選用解析度較高的原圖。', 'Move closer or choose a higher-resolution original.'],
    cropped: ['頭或腳碰到邊緣。請退後半步，上下各留約一成空間。', 'Your head or feet touch the edge. Step back and leave around 10% space above and below.'],
    head: ['剪影可能少了頭頂。請對照原圖補回看得見的部分，原圖也缺漏時請重拍。', 'The crown of your head may be missing. Restore visible parts from the photo or retake it if cropped.'],
    feet: ['剪影可能少了腳底。請對照原圖，確認腳跟和腳尖完整，原圖也缺漏時請重拍。', 'Check the heels and toes against the photo. Restore any missing parts or retake it if cropped.'],
    tilt_high: ['輪廓可能受俯拍影響。若鏡頭從上往下拍，請降低到腰部高度，保持水平重拍。', 'The camera may be pointing down. If so, lower it to waist height and retake with the lens level.'],
    tilt_low: ['輪廓可能受仰拍影響。若鏡頭從下往上拍，請升高到腰部高度，保持水平重拍。', 'The camera may be pointing up. If so, raise it to waist height and retake with the lens level.'],
    edges: ['輪廓碰到畫面側邊。請在兩側留白，讓雙手和指尖完整入鏡。', 'Your outline reaches the side of the frame. Leave space on both sides so your hands and fingertips are visible.'],
    multiple: ['偵測到另一個大區塊，請確認只有一人，剪影沒連到背景。', 'Another large region was found. Check that only one person is in frame and the background is clear.'],
    arms: ['腰側和手臂可能重疊。請將雙臂向外張開 25–35°，讓腰側露出空隙。', 'Arms may cover your waist. Hold them 25–35° away so there is space on each side.'],
    raised: ['雙手可能舉得太高，請放低至腰線以下，雙臂稍微離開身體。', 'Lower your hands below your waist, keeping the arms slightly out.'],
    stance: ['小腿之間看不到空隙。請讓雙腳分開約髖寬。', 'No clear gap between the legs. Stand with feet hip-width apart.'],
    side_pose: ['側面輪廓較寬，請確認肩膀和髖部一起轉滿 90°。', 'The side outline looks broad. Check that shoulders and hips turned 90° together.'],
    side_gap: ['側面出現多重輪廓，請對齊雙腳、手臂自然垂下。', 'Multiple outlines in the side view. Align feet and relax your arms.'],
    order: ['請核對正面和側面有沒有放反。', 'Check whether the front and side views are reversed.'],
    alignment: ['側面小腿輪廓較寬，請檢查雙腳有沒有前後錯開，或未轉滿 90°。', 'The lower legs look wide from the side. Check that feet align and the turn is a full 90°.'],
    shape: ['輪廓和訓練資料差異較大，請檢查衣物、角度及剪影。', 'This outline differs from the training data. Check clothing, angle and masks.'],
    unstable: ['校正模型的估計差距較大，建議核對剪影或重拍。', 'The calibration models disagree. Check the silhouettes or retake the photos.'],
    residual: ['模型與照片的軀幹輪廓差距較大，請核對身高、姿勢與剪影。', 'The model differs from the torso outlines. Check height, posture and masks.'],
    limit: ['接近模型可表達的範圍，請用皮尺複核。', 'The shape is near the model limits. Verify with a tape.'],
    heightWarning: ['這個身高在訓練資料中較少，請確認輸入值。', 'This height is uncommon in the training data. Check the value.'],
    weightWarning: ['這組身高和體重較少見，請核對數值和單位。', 'This height and weight combination is uncommon. Check values and units.'],
    conflict: ['部分圍度和照片預測有落差，建議重新拍攝。', 'Some girths differ from the photo estimates. Consider retaking the photos.'],
    frontOnly: ['這張看起來像側面，請面向鏡頭。', 'This looks like a side view. Face the camera.'],
    sideOnly: ['這張看起來像正面，請原地轉向左或右。', 'This looks like a front view. Turn to either side.'],
};
export function message(code, warning = false) {
    const part = /^(front|side)_(head|feet|dark|bright|flat)$/.exec(code);
    if (part) return t(part[1]) + ' · ' + message(part[2]);
    if (warning && (code === 'height' || code === 'weight')) code += 'Warning';
    return say(...(messages[code] ?? messages.runtime));
}

export function photoAdvice({profile,lighting}) {
    return [...(lighting ? [lighting] : []), ...(profile.review?.coverage || [])];
}

export function viewIssues(view, entry) {
    const p = entry.profile;
    if (p.direction && p.direction !== view) {
        return [...(entry.lighting ? [entry.lighting] : []),
            ...p.flags.filter(k => ['small','cropped','edges','multiple'].includes(k)), view + 'Only'];
    }
    return [...photoAdvice(entry), ...p.flags];
}

export function panel(title, html, kind = '') {
    const modal = $('modal');
    $('modal-title').textContent = title;
    modal.className = kind;
    const body = $('modal-body');
    // Only static app markup and formatted numbers enter this function.
    body.innerHTML = html;
    localize(body);
    const mark = body.querySelector('.floor-guide');
    if (mark) mark.ontoggle = () => {
        if (mark.open) mark.scrollIntoView({block:'nearest'});
    };
    if (!modal.open) modal.showModal();
    modal.scrollTop = 0;
    body.scrollTop = 0;
    return body;
}

// While inspecting or retaking, the header and Escape return to the pair.
// Only the review panel itself should offer to discard accepted shots.
export function backToPair(back) {
    const modal = $('modal');
    const header = modal.querySelector('.modal-head');
    const button = header.querySelector('.close');
    const icon = button.querySelector('[data-icon]');
    function navigate(event) {
        event.preventDefault();
        event.stopPropagation();
        back();
    }
    button.dataset.label = 'backToPair';
    icon.dataset.icon = 'back';
    localize(header);
    button.addEventListener('click',navigate);
    modal.addEventListener('cancel',navigate);
    return () => {
        button.removeEventListener('click',navigate);
        modal.removeEventListener('cancel',navigate);
        button.dataset.label = icon.dataset.icon = 'close';
        localize(header);
    };
}

export function showGuide(first = 'setup', take, rehearse) {
    const tabs = ['setup', 'front', 'side'];
    const data = [
        {
            heading: say('先固定手機，再站到標記處', 'Fix the phone and mark your spot'),
            tips: [t('level'), t('frame'), t('clothing')],
            avoid: say('不要手持自拍、對鏡子拍、用超廣角或從地面往上拍。兩張照片都用同一個機位。', 'Avoid handheld selfies, mirrors, ultrawide lenses and upward tilt. Keep the same camera position for both views.'),
        },
        {
            heading: say('面向鏡頭，手臂稍微打開', 'Face the camera with arms slightly out'),
            tips: [
                say('肩髖正對鏡頭，兩腳約髖寬，腳尖朝前。', 'Square shoulders and hips. Feet hip-width apart, toes forward.'),
                say('雙臂離開身體約 25–35°，手掌低於腰線。', 'Arms 25–35° out. Hands below the waist.'),
                say('確認手臂和腰之間能看見背景。保持自然呼吸。', 'Leave a gap by each arm. Breathe normally.'),
            ],
            avoid: say('不要叉腰、夾臂、平舉雙手，或刻意收腹。', 'Avoid hands on hips, arms against the torso, raised hands or pulling your stomach in.'),
        },
        {
            heading: say('肩和髖一起轉四分之一圈', 'Turn shoulders and hips a quarter turn'),
            tips: [
                say('不移動手機。向左或向右轉 90°，視線跟著身體向前。', 'Turn 90° either way. Look straight ahead.'),
                say('雙腳平行，腳尖朝同一方向。從鏡頭看，兩腳的腳跟應重疊。', 'Feet parallel. Both heels should overlap on screen.'),
                say('肩膀放鬆，手自然垂在大腿旁。', 'Relax the shoulders, hands by your thighs.'),
            ],
            avoid: say('不要只轉頭、回頭看鏡頭、跨步，或把手往前伸。', 'Avoid twisting your neck, looking back, taking a step or reaching forward.'),
        },
    ];
    let i = tabs.indexOf(first);
    const draw = () => {
        const item = data[i], view = tabs[i];
        const graphic = i ? `<div class="guide-art ${view}">
            <img src="./${view}.svg" alt="${t(view+'Tip')}">
            <svg viewBox="0 0 256 352" fill="none" aria-hidden="true">
                <path d="M20 27H236M20 324H236" stroke-dasharray="3 4"/>
                ${i === 1 ? '<path d="M91 94V180M91 94L45 179" stroke-dasharray="4 4"/><path d="M91 143A49 49 0 0 1 68 137M101 312H155M106 309L101 312L106 315M150 309L155 312L150 315"/>' : '<path d="M93 164H166M93 84H166M124 36V319" stroke-dasharray="4 4"/><path d="M167 48H212M205 41L212 48L205 55M110 328H154"/>'}
            </svg><strong>${i===1?'25–35°':'90°'}</strong>
        </div>` : document.querySelector('.setup-drawing').outerHTML;
        const content = panel(t('guide'), `
            <div class="guide-tabs">${tabs.map((k, j) => `<button class="subtle" data-tab="${j}" aria-pressed="${i===j}">${j===0?say('拍攝準備','Setup'):t(k)}</button>`).join('')}</div>
            <div class="guide-page">
            <div class="guide-body ${view}">${graphic}
                <div><h3>${item.heading}</h3>
                <ul class="checks">${item.tips.map(line=>`<li><i data-icon="check"></i>${line}</li>`).join('')}</ul></div>
            </div>
            ${diagrams(view)}
            ${view==='front' ? '' : floorGuide()}
            <div class="notice">${item.avoid}</div>
            <p class="hint">${say('圖示只幫助對齊姿勢，不必讓體型和外框一致。', 'Match the pose. Your body shape can differ.')}</p>
            </div>
            <div class="modal-actions">
              ${i===0 ? `<button class="outline" id="guide-practice"><i data-icon="play"></i>${say('12 秒示範','12 s demo')}</button>` : ''}
              ${i && take ? `<button class="outline" id="demo-shot"><i data-icon="camera"></i>${say('拍'+t(view)+'照','Take '+t(view).toLowerCase()+' photo')}</button>` : ''}
              <button class="primary" id="guide-next">${i===2?say('知道了','Got it'):t(tabs[i+1]+'Title')}<i data-icon="arrow"></i></button>
            </div>`, 'guide');
        content.querySelectorAll('[data-tab]').forEach(button => button.onclick = () => {
            i = Number(button.dataset.tab);
            draw();
            $('modal-body').querySelector('[aria-pressed="true"]').focus();
        });
        $('guide-next').onclick = () => {
            if (i === 2) $('modal').close();
            else {
                i++;
                draw();
                $('guide-next').focus({preventScroll:true});
            }
        };
        if ($('demo-shot')) $('demo-shot').onclick = () => take(view);
        if ($('guide-practice')) $('guide-practice').onclick = () => rehearse(()=>{
            draw();
            $('guide-practice').focus({preventScroll:true});
        });
    };
    draw();
}

// Offer the relevant view without changing a model or starting a camera.
export function adviceLinks(container,flags) {
    const links = [
        ['setup',['tilt_low','tilt_high','small','cropped','edges','multiple',
            'front_dark','front_bright','front_flat','side_dark','side_bright','side_flat'],say('相機擺法','Camera setup')],
        ['front',['arms','raised','stance','front_head','front_feet','two_side'],say('對照正面','Check front')],
        ['side',['side_pose','side_gap','alignment','side_head','side_feet','two_front'],say('對照側面','Check side')],
    ];
    for (const [name,codes,title] of links) {
        if (!codes.some(code=>flags.includes(code))) continue;
        const button=document.createElement('button');
        button.className='link';
        button.dataset.advice=name;
        button.setAttribute('aria-haspopup','dialog');
        button.textContent=title;
        container.append(button);
    }
}
