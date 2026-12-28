import { $, say, t } from './language.mjs';
import { frame, profile, segment } from './jobs.mjs';
import { panel, message, viewIssues } from './guide.mjs';

let active;
export function stopCamera() { active?.(); }

export function advice(view, p, width, height) {
    const issues = viewIssues(view,p);
    const framing = issues.find(k => ['multiple','cropped','edges'].includes(k));
    if (framing) return message(framing);
    const fill = p.height_px / height;
    if (fill < 0.58) return say('人像偏小，向鏡頭靠近一步。','Too far away. Take one step closer.');
    if (fill > 0.94) return say('上下留白不足，往後退半步。','Step back to leave space above and below.');
    if (p.top / height < 0.035) return say('頭部太靠上，請在頭頂上方留白。','Leave some space above your head.');
    if ((height - p.height_px - p.top) / height < 0.035)
        return say('雙腳太靠下，請在腳底下方留白。','Leave some space below your feet.');
    if (Math.abs(p.left / width - 0.5) > 0.15)
        return say('請站到畫面中央。','Move to the middle of the frame.');
    const issue = issues.find(k => k !== 'small');
    if (issue) return message(issue);
    return null;
}

function failure(reason) {
    if (['NotAllowedError','SecurityError'].includes(reason))
        return say('相機權限未開啟。可在瀏覽器的網站設定允許相機，或直接選照片。', 'Allow camera access in site settings or choose an existing photo.');
    if (reason === 'NotReadableError')
        return say('其他應用程式可能正在使用相機。請先關閉後再試。', 'Close other apps that might be using your camera and try again.');
    return say('無法啟用相機。可以用手機相機拍好，再按「選照片」。','Camera unavailable. Take photos with your camera app and choose them here.');
}

export function camera(view, onPhoto, onFile) {
    stopCamera();
    const side = view === 'side';
    const body = panel(t(view + 'Title'), `
      <p class="pose-note">${t(view + 'Tip')}</p>
      <div class="camera-window">
        <div class="camera-frame">
          <video muted playsinline autoplay></video>
          <div class="reticle" aria-hidden="true">
            <img src="${view}.svg" alt=""><div class="target-line upper"></div><div class="target-line lower"></div>
            <span class="eye-line"></span>
          </div>
          <div id="live-rect" hidden></div>
          <output id="countdown" hidden></output>
        </div>
        <p id="camera-error" hidden></p>
      </div>
      <div id="camera-feedback" role="status"></div>
      <div id="live-controls">
        <div class="toolbar">
          <button class="subtle" id="outline" aria-pressed="true"><i data-icon="frame"></i>${say('疊框','Guide')}</button>
          ${side?`<button class="subtle" id="turn"><i data-icon="swap"></i>${say('轉向','Turn')}</button>`:''}
          <button class="subtle" id="flip"><i data-icon="flip"></i>${say('換鏡頭','Flip')}</button>
          <button class="subtle" id="live" aria-pressed="false"><i data-icon="scan"></i>${say('即時提醒','Live tips')}</button>
        </div>
        <div class="shutter-row">
          <label>${say('倒數','Timer')} <select id="timer">
            <option value="0">${say('立即','Off')}</option>
            <option value="3">3 s</option><option value="5">5 s</option>
            <option value="10" selected>10 s</option><option value="15">15 s</option>
          </select></label>
          <button class="primary" id="shoot" disabled><i data-icon="camera"></i><span>${t('camera')}</span></button>
          <button class="text" id="audio" aria-pressed="false"><i data-icon="speaker"></i>${say('提示音','Beep')}</button>
        </div>
      </div>
      <div id="review-controls" class="modal-actions" hidden>
        <button id="retake" class="outline">${say('重拍','Retake')}</button>
        <button id="accept" class="primary">${say('使用照片','Use photo')}</button>
      </div>
      <div class="camera-fallback">
        <button id="file-instead" class="link"><i data-icon="photo"></i>${t('album')}</button>
        <button id="reconnect" class="link" hidden>${say('重新開啟相機','Retry camera')}</button>
        <small class="hint" id="live-note">${say('外框只供參考，無需貼合體型。','Follow the pose, not the body shape.')}</small>
      </div>`, 'camera-dialog');
    const video = body.querySelector('video');
    const frameBox = body.querySelector('.camera-frame');
    const area = body.querySelector('.camera-window');
    const reticle = body.querySelector('.reticle');
    const feedback = $('camera-feedback'), count = $('countdown'), error = $('camera-error');
    const shoot = $('shoot'), live = $('live'), audio = $('audio');
    const box = $('live-rect');
    let facing = 'user', stream, generation = 0, streamId = 0;
    let counter, next, frozen, playing = false, scanning = false, sounds, disposed = false;
    let guide = true, sound = false;

    function fitFrame() {
        if (!video.videoWidth || !video.videoHeight) return;
        const scale = Math.min(area.clientWidth / video.videoWidth, area.clientHeight / video.videoHeight);
        frameBox.style.width = Math.floor(video.videoWidth * scale) + 'px';
        frameBox.style.height = Math.floor(video.videoHeight * scale) + 'px';
    }
    const observer = new ResizeObserver(fitFrame);
    observer.observe(area);
    video.onresize = fitFrame;
    function stopStream() {
        playing = false;
        streamId++;
        if (stream) for (const track of stream.getTracks()) track.stop();
        stream = video.srcObject = null;
    }
    function setLive(enabled) {
        scanning = enabled;
        generation++;
        clearTimeout(next);
        live.setAttribute('aria-pressed',String(enabled));
        box.hidden = true;
        feedback.classList.remove('ready');
        feedback.textContent = enabled
            ? say('準備即時提醒，首次需下載約 51 MB…','Preparing live tips. First download is about 51 MB…')
            : say('頭頂、腳底對齊兩條橫線，站在畫面中央。', 'Stand in the centre with head and feet near the two lines.');
        if (enabled) inspect(generation);
    }
    async function inspect(ticket) {
        if (!playing || disposed || !scanning || frozen || ticket !== generation) return;
        try {
            const canvas = frame(video, 420);
            const { mask } = await segment(canvas, ({ step, bytes, total }) => {
                if (ticket !== generation || !total) return;
                feedback.textContent = say('準備即時提醒','Preparing live tips') + ' · ' + (step === 'ort' ? '1/2' : '2/2') + ' · ' + Math.floor(100*bytes/total) + '%';
            },true);
            if (ticket !== generation) return;
            const p = await profile(view,{canvas,mask},undefined,true);
            if (ticket !== generation) return;
            const issue = advice(view,p,canvas.width,canvas.height);
            feedback.textContent = issue || say('全身已入鏡，保持自然站姿。','Full body in frame. Hold a relaxed pose.');
            feedback.classList.toggle('ready',!issue);
            const span = Math.max(...p.span)*p.height_px;
            const x = (facing==='user' ? canvas.width-p.left : p.left)-span/2;
            box.style.left = 100*Math.max(0,x)/canvas.width + '%';
            box.style.top = 100*p.top/canvas.height + '%';
            box.style.width = 100*span/canvas.width + '%';
            box.style.height = 100*p.height_px/canvas.height + '%';
            box.classList.toggle('ready',!issue);
            box.hidden = false;
        } catch (err) {
            if (ticket !== generation) return;
            box.hidden = true;
            feedback.classList.remove('ready');
            if (['runtime','network','integrity','worker'].includes(err.code)) {
                setLive(false);
                feedback.textContent = say('即時提醒暫時無法使用，仍可拍照。','Live tips unavailable. You can still take photos.');
                return;
            }
            feedback.textContent = message(err.code ?? 'empty');
        }
        if (scanning && ticket === generation) next = setTimeout(()=>inspect(ticket),300);
    }
    function stopCountdown() {
        clearInterval(counter);
        counter = null;
        count.hidden = true;
        shoot.querySelector('span').textContent = t('camera');
        $('flip').disabled = !playing;
        $('timer').disabled = false;
    }
    function showFailure(reason) {
        stopCountdown();
        setLive(false);
        stopStream();
        error.textContent = failure(reason);
        error.hidden = false;
        $('reconnect').hidden = false;
        frameBox.hidden = true;
        $('live-controls').hidden = true;
        feedback.textContent = t(view + 'Tip');
    }
    const hidden = () => {
        if (document.hidden && !frozen && !disposed) showFailure('Hidden');
    };
    async function connect() {
        stopStream();
        setLive(false);
        const id = streamId;
        error.hidden = $('reconnect').hidden = true;
        $('live-controls').hidden = frameBox.hidden = false;
        reticle.hidden = !guide;
        shoot.disabled = $('flip').disabled = live.disabled = true;
        feedback.textContent = say('等待相機權限…','Waiting for camera access…');
        try {
            const candidate = await navigator.mediaDevices.getUserMedia({
                audio:false,
                video:{facingMode:{ideal:facing},width:{ideal:1920},height:{ideal:1080}},
            });
            if (id !== streamId || disposed || document.hidden) {
                candidate.getTracks().forEach(track => track.stop());
                return;
            }
            stream = candidate;
            const track = stream.getVideoTracks()[0];
            facing = track.getSettings?.().facingMode || facing;
            video.classList.toggle('mirror',facing==='user');
            video.srcObject = stream;
            await video.play();
            if (id !== streamId || disposed) return;
            playing = true;
            track.onended = () => { if (id === streamId && !disposed) showFailure('Ended'); };
            fitFrame();
            shoot.disabled = $('flip').disabled = live.disabled = false;
            setLive(false);
        } catch (err) {
            if (id === streamId && !disposed) showFailure(err.name);
        }
    }
    function beep(long = false) {
        if (!sound || !sounds) return;
        const tone = sounds.createOscillator(), gain = sounds.createGain();
        const t0 = sounds.currentTime;
        const duration = long ? 0.34 : 0.12;
        tone.frequency.value = long ? 1040 : 760;
        gain.gain.setValueAtTime(0.15,t0);
        gain.gain.exponentialRampToValueAtTime(0.001,t0+duration);
        tone.connect(gain).connect(sounds.destination);
        tone.start(t0);
        tone.stop(t0+duration);
    }
    function photograph() {
        if (!playing || disposed) return;
        stopCountdown();
        setLive(false);
        try {
            frozen = frame(video);
        } catch { showFailure('Empty'); return; }
        beep(true);
        frozen.className = video.className;
        frameBox.append(frozen);
        video.hidden = reticle.hidden = true;
        stopStream();
        $('live-controls').hidden = true;
        $('review-controls').hidden = false;
        feedback.textContent = say('檢查頭、手、腳是否都入鏡，畫面有沒有模糊。', 'Check that your head, hands and feet are visible and sharp.');
        $('accept').focus({preventScroll:true});
    }
    shoot.onclick = () => {
        if (counter) { stopCountdown(); return; }
        const seconds = Number($('timer').value);
        if (!seconds) { photograph(); return; }
        $('flip').disabled = $('timer').disabled = true;
        shoot.querySelector('span').textContent = t('cancel');
        count.hidden = false;
        let last;
        const end = performance.now() + 1000*seconds;
        function tick() {
            const remaining = Math.ceil((end-performance.now())/1000);
            if (remaining <= 0) { photograph(); return; }
            if (remaining !== last) {
                count.textContent = remaining;
                if (remaining <= 3 || remaining === seconds) beep();
                last = remaining;
            }
        }
        tick();
        counter = setInterval(tick,80);
    };
    audio.onclick = async () => {
        try {
            sounds ??= new (window.AudioContext || window.webkitAudioContext)();
            await sounds.resume();
            sound = !sound;
            audio.setAttribute('aria-pressed',String(sound));
            beep();
        } catch { audio.disabled = true; }
    };
    live.onclick = () => setLive(!scanning);
    $('outline').onclick = () => {
        guide = !guide;
        reticle.hidden = !guide;
        $('outline').setAttribute('aria-pressed',String(guide));
    };
    if (side) $('turn').onclick = () => reticle.querySelector('img').classList.toggle('mirror');
    $('flip').onclick = () => {
        facing = facing === 'user' ? 'environment' : 'user';
        connect();
    };
    $('retake').onclick = () => {
        frozen.remove();
        frozen = null;
        video.hidden = false;
        $('review-controls').hidden = true;
        connect();
    };
    $('accept').onclick = () => {
        const canvas = frozen;
        if (!canvas) return;
        canvas.remove();
        canvas.className = '';
        dispose();
        $('modal').close();
        onPhoto(canvas);
    };
    $('file-instead').onclick = () => {
        dispose();
        $('modal').close();
        onFile();
    };
    $('reconnect').onclick = connect;
    function dispose() {
        if (disposed) return;
        disposed = true;
        generation++;
        clearInterval(counter);
        clearTimeout(next);
        stopStream();
        observer.disconnect();
        sounds?.close().catch(()=>{});
        document.removeEventListener('visibilitychange',hidden);
        $('modal').removeEventListener('close',dispose);
        frozen?.remove();
        active = null;
    }
    active = dispose;
    document.addEventListener('visibilitychange',hidden);
    $('modal').addEventListener('close',dispose);
    connect();
}
