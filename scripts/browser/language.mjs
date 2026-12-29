// Only the language is reflected in the URL. Never store measurements or photos.
export const $ = id => document.getElementById(id);
export let english = new URL(location.href).searchParams.get('lang') === 'en';
export const say = (zh, en) => english ? en : zh;
export const t = k => words[k] ? say(...words[k]) : k;

const words = {
    skip: ['跳到主要內容', 'Skip to main content'],
    private: ['裝置內處理', 'On this device'],
    clear: ['清除', 'Clear'],
    updateNote: ['有新版本。請先下載要保留的結果，關閉所有 GNM Body Fit 分頁後再開啟。', 'An update is ready. Download results you want to keep, then close all GNM Body Fit tabs and reopen.'],
    unsupported: ['請使用支援 WebAssembly、Web Worker 和 Web Crypto 的新版瀏覽器，並透過 HTTPS 或 localhost 開啟。', 'Please open this page over HTTPS or localhost with a browser that supports WebAssembly, Web Workers and Web Crypto.'],
    maskOnly: ['此瀏覽器可用黑白剪影或透明背景圖建立 3D 身形，也可試用 BodyM 範例。拍照和自動去背需要支援 WebAssembly SIMD 的新版瀏覽器。', 'Use black-and-white silhouettes, transparent cutouts or the BodyM example here. Camera capture and background removal require a browser with WebAssembly SIMD.'],
    maskSize: ['首次使用剪影約下載 56 MB。請使用本人或經同意的成人影像。','First use downloads about 56 MB for silhouettes. Use only images of yourself or consenting adults.'],
    noCamera: ['此瀏覽器無法開啟相機。可先用相機 App 拍好正面和側面，再分別按「選照片」。','The camera is unavailable here. Take the two views with your camera app, then use Choose for each photo.'],
    heading: ['用兩張照片建立 3D 身形', 'Your 3D shape from two photos'],
    intro: ['輸入身高，準備正面和側面全身照，即可估算 19 項尺寸。照片不會上傳。', 'Add your height and two full-length views to estimate 19 measurements. Photos stay on this device.'],
    sample: ['試用範例', 'Try a sample'],
    moreExamples: ['選擇範例', 'Choose an example'],
    sampleNote: ['目前使用公開範例。換成自己的照片時，會一起移除其餘範例資料。', 'Using a public sample. Choosing your own photo clears the remaining sample data.'],
    own: ['改用自己的照片', 'Start with my photos'],
    mobileSetup: ['距離 3–4 m，鏡頭齊腰、水平，頭腳留白。', 'Stand 3–4 m away. Keep the lens level at waist height. Leave head and foot room.'],
    basics: ['基本資料', 'Your details'],
    stature: ['赤腳身高', 'Height, barefoot'],
    mass: ['體重', 'Weight'],
    optional: ['選填', 'optional'],
    inputHint: ['知道近期體重的話，一併填入有助於估算三圍。', 'Adding a recent weight can improve the chest, waist and hip estimates.'],
    meter: ['水平儀','Level'],
    before: ['拍攝準備', 'Before you start'],
    guide: ['圖解教學', 'See guide'],
    level: ['手機固定在腰部高度，保持水平，使用 1× 鏡頭。', 'Keep the phone level at waist height. Use the 1× lens.'],
    frame: ['單人入鏡，頭頂和腳底各留約一成空間。', 'Stand alone. Leave about 10% space above your head and below your feet.'],
    clothing: ['穿合身衣褲、赤腳，收好頭髮。讓光線均勻照在身上，衣服和背景顏色要有差別。', 'Wear fitted clothes, go barefoot and tie back long hair. Use even light and a contrasting backdrop.'],
    photoPair: ['全身照', 'Full-length photos'],
    selfie: ['正側面連拍', 'Take both'],
    poseCheck: ['姿勢對照', 'Check pose'],
    poseGuide: ['姿勢指引', 'Pose guide'],
    swap: ['交換正側面', 'Swap photos'],
    front: ['正面', 'Front'],
    side: ['側面', 'Side'],
    rear: ['背面', 'Back'],
    frontTitle: ['正面照', 'Front view'],
    sideTitle: ['90° 側面照', '90° side view'],
    frontTip: ['手臂張開 25–35°，雙腳與髖同寬。', 'Arms 25–35° out, feet hip-width apart.'],
    sideTip: ['肩髖一起轉 90°，雙腳對齊，手臂放鬆。', 'Turn shoulders and hips together. Align feet, relax arms.'],
    faceCue: ['請面向鏡頭，雙臂微張。','Face the camera, arms slightly out.'],
    turnCue: ['原地轉九十度，手臂放鬆，向前看。','Turn to the side. Relax your arms and look ahead.'],
    audioUnavailable: ['聲音無法使用','Audio unavailable'],
    camera: ['拍照', 'Camera'],
    album: ['選照片', 'Choose'],
    edit: ['檢查剪影', 'Review mask'],
    remove: ['移除', 'Remove'],
    build: ['建立 3D 身形', 'Build 3D model'],
    sizeHint: ['首次使用照片約下載 106 MB，黑白剪影約 56 MB。請使用本人或經同意的成人照片。', 'First use downloads about 106 MB for photos or 56 MB for masks. Use only your own or consenting adults’ photos.'],
    yourResult: ['你的 3D 身形', 'Your 3D shape'],
    sampleResult: ['範例的 3D 身形', 'Sample 3D shape'],
    back: ['調整輸入', 'Edit inputs'],
    model: ['3D 模型', '3D model'],
    compare: ['輪廓對照', 'Outlines'],
    overlayDescription: ['綠線顯示模型軀幹，橘線標出皮尺位置。輪廓落差大時，請核對剪影、站姿與鏡頭高度。', 'Green lines show the fitted torso. Orange marks the tape. If the outlines differ, check the masks, posture and camera height.'],
    zoomLess: ['縮小', 'Zoom out'],
    zoomMore: ['放大', 'Zoom in'],
    resetView: ['重設視角', 'Reset view'],
    viewer: ['3D 身形，可拖曳旋轉。方向鍵左右旋轉、上下縮放，Home 回正面。', '3D model. Drag or use left and right arrows to rotate, up and down to zoom. Home resets to the front.'],
    renderer: ['這個瀏覽器無法顯示模型，仍可查看尺寸或下載 GLB。', 'The model cannot be displayed here. You can still read the measurements or download the GLB.'],
    rotate: ['拖曳旋轉', 'Drag to rotate'],
    three: ['三圍', 'All three'],
    showLine: ['量測位置','Show on model'],
    ruler: ['水平皮尺', 'Move the tape'],
    perimeter: ['圍度', 'Girth'],
    width: ['寬度', 'Width'],
    depth: ['厚度', 'Depth'],
    floor: ['離地高度', 'Height above floor'],
    go: ['前往', 'Set'],
    estimates: ['尺寸估計', 'Estimated sizes'],
    all: ['其餘 16 項尺寸', '16 more measurements'],
    measurementHint: ['參考腰圍通常低於最細腰的位置。圍度沿著衣物外輪廓估算，請在相同高度用皮尺複核。', 'The reference waist usually sits lower than the narrowest waist. Estimates follow clothing. Check important sizes with a tape at the same height.'],
    sensitive: ['下載檔含個人身形資料，請妥善保存。', 'Downloads contain personal body data. Keep them private.'],
    license: ['僅供非商業研究 · 估計值請用皮尺複核', 'Non-commercial research only · Verify with a tape'],
    offline: ['離線使用', 'Offline access'],
    sources: ['資料與授權', 'Credits & licences'],
    close: ['關閉', 'Close'],
    backToPair: ['回到確認', 'Back to review'],
    busyHint: ['照片只在此裝置處理，請保持本頁開啟。', 'Processing on this device. Keep this page open.'],
    cancel: ['取消', 'Cancel'],
    next: ['下一步', 'Continue'],
    confirm: ['確認', 'Confirm'],
    height: ['身高', 'Height'], chest: ['胸圍', 'Chest'], waist: ['參考腰圍', 'Waist'], hip: ['臀圍', 'Hips'],
    natural_waist: ['最細腰圍', 'Narrowest waist'], neck: ['頸圍', 'Neck'],
    thigh: ['大腿圍', 'Thigh'], calf: ['小腿圍', 'Calf'], bicep: ['上臂圍', 'Upper arm'],
    forearm: ['前臂圍', 'Forearm'], ankle: ['腳踝圍', 'Ankle'], wrist: ['手腕圍', 'Wrist'],
    upper_arm_length: ['上臂長', 'Upper arm length'], forearm_length: ['前臂長', 'Forearm length'],
    thigh_length: ['大腿長', 'Thigh length'], shin_length: ['小腿長', 'Shin length'],
    arm_length: ['手臂長', 'Arm length'], shoulder_width: ['肩關節寬', 'Shoulder joint width'],
    crotch_height: ['胯高', 'Crotch height'],
};

const icons = {
    shield: 'M12 3l8 3v6q-1 6-8 9-7-3-8-9V6zM8.7 12l2.2 2.2 4.6-4.7',
    undo: 'M9 5 3 11l6 6M3 11h11c4 0 6 2 6 7',
    redo: 'M15 5l6 6-6 6m6-6H10c-4 0-6 2-6 7',
    reset: 'M3 5v6h6M3.8 10a8.5 8.5 0 1 1 1.5 7.2',
    play: 'M7 4l12 8-12 8z',
    down: 'M6 9l6 6 6-6',
    right: 'M9 6l6 6-6 6',
    arrow: 'M3 12h17M14 5l7 7-7 7',
    back: 'M20 12H4m6-7l-7 7 7 7',
    camera: 'M4 7h3l2-3h6l2 3h3q2 0 2 2v9q0 2-2 2H4q-2 0-2-2V9q0-2 2-2ZM16 13a4 4 0 1 1-8 0 4 4 0 1 1 8 0Z',
    meter: 'M2 8h20v8H2zM7 8v8M17 8v8M14 12a2 2 0 1 1-4 0 2 2 0 1 1 4 0',
    frame: 'M3 8V4h5M16 4h5v4M21 16v4h-5M8 20H3v-4M14 9a2 2 0 1 0-4 0 2 2 0 0 0 4 0ZM8 17v-1q0-3 4-3t4 3v1',
    shirt: 'M8 4q4 6 8 0l6 3-2 5-3-1v10H7V11l-3 1-2-5z',
    swap: 'M3 8h17l-4-4M21 16H4l4 4',
    help: 'M22 12a10 10 0 1 0-20 0 10 10 0 0 0 20 0ZM9 9a3 3 0 1 1 4 3q-1 .4-1 2M12 17v.2',
    photo: 'M5 3h14q2 0 2 2v14q0 2-2 2H5q-2 0-2-2V5q0-2 2-2ZM3 16l6-6 8 10M14 15l3-3 4 4M16 8a1 1 0 1 1-2 0 1 1 0 0 1 2 0Z',
    cube: 'M12 2l9 5v10l-9 5-9-5V7ZM3 7l9 5 9-5M12 12v10M7.5 4.5l9 5',
    expand: 'M14 4h6v6M20 4l-7 7M4 14v6h6M4 20l7-7',
    brush: 'M8 15L18 4q3-3 4 0L12 17M11 16c-4-4-7 0-7 2l-2 3q12 1 9-5Z',
    remove: 'M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7',
    download: 'M12 3v12l-5-5M12 15l5-5M4 15v5h16v-5',
    out: 'M6 18L18 6M6 6h12v12',
    close: 'M6 6l12 12M18 6L6 18',
    minus: 'M5 12h14',
    plus: 'M5 12h14M12 5v14',
    orbit: 'M3 12c0-7 18-7 18 0S3 19 3 12M6 10l-3 3-2-3M12 3v18',
    ruler: 'M3 16l13-13 5 5L8 21ZM7 12l2 2m1-5 2 2m1-5 2 2',
    scan: 'M3 8V4h5M16 4h5v4M21 16v4h-5M8 20H3v-4M2 12h20',
    check: 'M4 12l5 5L20 6',
    flip: 'M3 7h16l-4-4M21 17H5l4 4M3 7v6M21 17v-6',
    speaker: 'M3 9h4l5-5v16l-5-5H3zM16 8q4 4 0 8M19 5q7 7 0 14',
};

export function localize(root = document) {
    for (const el of root.querySelectorAll('[data-t]')) el.textContent = t(el.dataset.t);
    for (const el of root.querySelectorAll('[data-label]')) {
        el.title = t(el.dataset.label);
        el.setAttribute('aria-label', el.title);
    }
    for (const el of root.querySelectorAll('i[data-icon]')) {
        el.setAttribute('aria-hidden', 'true');
        el.innerHTML = `<svg viewBox="0 0 24 24"><path d="${icons[el.dataset.icon]}"/></svg>`;
    }
}
export function language(toggle = false) {
    if (toggle) {
        english = !english;
        const url = new URL(location.href);
        url.searchParams.set('lang', say('zh-TW', 'en'));
        history.replaceState(null, '', url);
    }
    document.documentElement.lang = say('zh-Hant', 'en');
    $('language').lang = say('en', 'zh-Hant');
    $('language').textContent = say('English', '繁中');
    localize();
}
