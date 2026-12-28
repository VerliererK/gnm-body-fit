import { $, say, t } from './language.mjs';
import { frame, previewJobs } from './jobs.mjs';
import { panel, message } from './guide.mjs';
import { framing, SteadyShot } from './framing.mjs';

let active;
export function stopCamera() { active?.(); }

function cue(code, side) {
    const words = {
        turnFront: ['肩膀和髖部都轉向正前方。','Square your shoulders and hips to the camera.'],
        turnSide: ['肩膀和髖部一起轉滿 90°。','Turn shoulders and hips together to a full side view.'],
        openArms: ['雙臂再張開一些，讓腰側露出空隙。','Open your arms a little more so your waist is visible.'],
        evenArms: ['放鬆肩膀，兩手保持同樣高度。','Relax your shoulders and level your hands.'],
        wide: ['雙腳稍微靠近，約與髖同寬。','Bring your feet a little closer, about hip-width apart.'],
        step: ['請停下腳步，兩腳平行，腳跟都踩地。','Stand still with feet parallel and both heels down.'],
        lean: ['放鬆肩膀，重心平均放在兩腳。','Relax the shoulders and balance your weight on both feet.'],
        sideArms: ['雙臂自然垂下，手放在大腿旁。','Let your arms hang naturally by your thighs.'],
        far: ['往前一步，讓全身占畫面約八成。', 'Move one step closer to fill about 80% of the frame.'],
        near: ['退後半步，頭頂和腳底都要留白。', 'Step back. Leave space above your head and below your feet.'],
        headroom: ['頭頂太靠上，退後半步，讓頭頂上方留白。', 'Step back to leave space above your head.'],
        footroom: ['腳底太靠下，退後半步，讓腳底下方留白。', 'Step back to leave space below your feet.'],
        moveLeft: ['往畫面左邊移動，站在中央。','Move towards the left of the screen to centre yourself.'],
        moveRight: ['往畫面右邊移動，站在中央。','Move towards the right of the screen to centre yourself.'],
        uncertain: side ? ['請側身站穩，肩膀和髖部一起轉滿 90°。','Turn shoulders and hips 90° and hold still.']
            : ['請面向鏡頭，讓手臂和腰側之間留空。','Face the camera and leave a gap on each side of your waist.'],
        hold: ['請站穩，保持自然呼吸。','Stand still and breathe normally.'],
        ready: ['全身已入鏡，請確認姿勢。','Full body in view. Check your posture.'],
        steady: ['保持姿勢，倒數後拍照。','Hold your pose for the countdown.'],
    };
    return words[code] ? say(...words[code]) : message(code);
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
          <canvas id="landmarks" aria-hidden="true" hidden></canvas>
          <span id="live-cue" aria-hidden="true" hidden></span>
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
            <option value="auto">${say('站穩拍','Steady')}</option>
            <option value="0">${say('立即','Off')}</option>
            <option value="3">3 s</option><option value="5">5 s</option>
            <option value="10" selected>10 s</option><option value="15">15 s</option>
          </select></label>
          <button class="primary" id="shoot" aria-describedby="camera-feedback" disabled><i data-icon="camera"></i><span>${t('camera')}</span></button>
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
        <small class="hint" id="live-note">${say('外框只供參考，無需貼合體型。','Use the drawing for posture. Your shape can differ.')}</small>
      </div>`, 'camera-dialog');
    const video = body.querySelector('video');
    const frameBox = body.querySelector('.camera-frame');
    const area = body.querySelector('.camera-window');
    const reticle = body.querySelector('.reticle');
    const feedback = $('camera-feedback'), count = $('countdown'), error = $('camera-error');
    const shoot = $('shoot'), live = $('live'), audio = $('audio');
    const landmarks = $('landmarks');
    const box = $('live-rect'), direction = $('live-cue'), timer = $('timer');
    let auto, preview, autoLimit;
    const selected = () => timer.value === 'auto';
    function timerText() {
        $('live-note').textContent = selected()
            ? say('站穩拍會開啟即時提醒（首次約 21 MB）。姿勢穩定後倒數 3 秒。','Steady uses live tips (about 21 MB on first use). Hold still for a 3-second countdown.')
            : say('外框只供參考，無需貼合體型。','Use the drawing for posture. Your shape can differ.');
        shoot.querySelector('span').textContent = selected() ? say('開始','Start') : t('camera');
    }
    timer.onchange = timerText;
    let facing = 'user', stream, generation = 0, streamId = 0;
    let counter, next, frozen, playing = false, scanning = false, sounds, disposed = false;
    let guide = true, sound = false;

    function fitFrame() {
        if (frozen) {
            const scale = Math.min(area.clientWidth / frozen.width, area.clientHeight / frozen.height);
            frameBox.style.width = Math.floor(frozen.width * scale) + 'px';
            frameBox.style.height = Math.floor(frozen.height * scale) + 'px';
            return;
        }
        if (!video.videoWidth || !video.videoHeight) return;
        const scale = Math.min(area.clientWidth / video.videoWidth, area.clientHeight / video.videoHeight);
        frameBox.style.width = Math.floor(video.videoWidth * scale) + 'px';
        frameBox.style.height = Math.floor(video.videoHeight * scale) + 'px';
    }
    const observer = new ResizeObserver(fitFrame);
    observer.observe(area);
    video.onresize = () => {
        fitFrame();
        if (auto) {
            auto.reset();
            count.hidden = true;
        }
    };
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
        preview?.stop();
        preview = enabled ? previewJobs() : null;
        live.setAttribute('aria-pressed',String(enabled));
        landmarks.hidden = box.hidden = direction.hidden = true;
        reticle.classList.toggle('tracking',enabled);
        feedback.classList.remove('ready');
        feedback.textContent = enabled
            ? say('準備即時提醒，首次需下載約 21 MB…','Preparing live tips. First download is about 21 MB…')
            : say('頭頂、腳底靠近兩條橫線。可選「站穩拍」自拍。', 'Frame head and feet near the lines. Choose Steady for hands-free capture.');
        if (enabled) inspect(generation);
    }
    function drawPose(pose,width,height,issue) {
        landmarks.hidden = !guide || pose.confidence < 0.7;
        if (landmarks.hidden) return;
        landmarks.width = width*3;
        landmarks.height = height*3;
        const ctx = landmarks.getContext('2d');
        ctx.scale(3,3);
        const points = pose.points;
        const x = p => facing === 'user' ? width-p.x : p.x;
        const arm = ['raised','arms','openArms','evenArms','sideArms'];
        const leg = ['step','wide','stance'];
        const torso = ['turnFront','turnSide','lean','side_pose','frontOnly','sideOnly'];
        ctx.lineCap = 'round';
        ctx.shadowColor = '#102d28bb';
        ctx.shadowBlur = 4;
        for (const [indices,issues] of [[[11,13,15],arm],[[12,14,16],arm],[[11,12,24,23,11],torso],
                [[23,25,27],leg],[[24,26,28],leg]]) {
            const accent = issues.includes(issue);
            ctx.strokeStyle = ctx.fillStyle = accent ? '#ffd28a' : issue ? '#ffffffcf' : '#9ff6cb';
            ctx.lineWidth = accent ? 2 : 1.25;
            let prev = null;
            for (const id of indices) {
                const p = points[id];
                if (p.visible<0.64) { prev=null; continue; }
                if (prev) {
                    ctx.beginPath();
                    ctx.moveTo(x(prev),prev.y);
                    ctx.lineTo(x(p),p.y);
                    ctx.stroke();
                }
                ctx.beginPath();
                ctx.arc(x(p),p.y,accent ? 2.6 : 1.9,0,2*Math.PI);
                ctx.fill();
                prev = p;
            }
        }
    }
    function showAdvice(sample,problem) {
        const code = problem || sample?.issue || (!sample?.direction && 'uncertain');
        const good = !code;
        feedback.classList.toggle('ready',good);
        const status = good ? auto ? auto.deadline === null ? 'hold' : 'steady' : 'ready' : code;
        const words = cue(status,side);
        if (feedback.textContent !== words) feedback.textContent = words;
        const symbol = {moveLeft:'←',moveRight:'→',ready:'✓',hold:'✓'}[status];
        direction.textContent = symbol || '';
        direction.hidden = !symbol || !count.hidden;
        direction.classList.toggle('ready',good);
        box.hidden = !sample;
        if (!sample) landmarks.hidden = true;
        if (sample) {
            box.style.left = 100*sample.x + '%';
            box.style.top = 100*sample.y + '%';
            box.style.width = 100*sample.w + '%';
            box.style.height = 100*sample.h + '%';
            box.classList.toggle('ready',good);
        }
    }
    function normalTimer(text) {
        timer.value = '10';
        stopCountdown();
        setLive(false);
        feedback.textContent = text;
    }
    async function inspect(ticket) {
        if (!playing || disposed || !scanning || frozen || ticket !== generation) return;
        const time = performance.now();
        const armed = auto;
        try {
            // Keep the exact full-resolution shutter frame until its own
            // outline has passed. Never save a later, unchecked video frame.
            const candidate = armed?.due(time) ? frame(video) : null;
            const canvas = frame(candidate || video, 640);
            const {p,pose,width,height} = await preview.analyze(view,canvas,({step,bytes,total})=>{
                if (ticket !== generation || !total || !['ort','pose'].includes(step)) return;
                feedback.textContent = say('準備即時提醒','Preparing live tips') + ' · ' +
                    (step === 'ort' ? '1/2' : '2/2') + ' · ' + Math.floor(100*bytes/total) + '%';
            });
            if (ticket !== generation || disposed) return;
            const sample = framing(view,p,width,height,facing==='user',pose);
            drawPose(pose,width,height,sample.issue);
            if (armed && armed === auto) {
                const remaining = armed.update(sample,time);
                if (remaining === 0 && candidate) { photograph(candidate); return; }
                if (remaining !== null) {
                    if (count.hidden || count.textContent !== String(remaining)) beep();
                    count.hidden = false;
                    count.textContent = remaining;
                } else count.hidden = true;
            }
            showAdvice(sample);
        } catch (err) {
            if (ticket !== generation || disposed) return;
            if (auto) {
                auto.reset();
                count.hidden = true;
            }
            if (['runtime','network','integrity','worker'].includes(err.code)) {
                const text = say('即時提醒暫時無法使用，仍可手動拍照。','Live tips unavailable. You can still take photos manually.');
                if (auto) normalTimer(text);
                else {
                    setLive(false);
                    feedback.textContent = text;
                }
                return;
            }
            showAdvice(null,err.code ?? 'empty');
        }
        if (scanning && ticket === generation) next = setTimeout(()=>inspect(ticket),auto ? 85 : 135);
    }
    function stopCountdown() {
        clearInterval(counter);
        clearTimeout(autoLimit);
        counter = auto = null;
        count.hidden = true;
        $('flip').disabled = live.disabled = !playing;
        timer.disabled = false;
        timerText();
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
        timerText();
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
    function photograph(candidate) {
        if (!playing || disposed || document.hidden || !$('modal').open) return;
        stopCountdown();
        setLive(false);
        try {
            frozen = candidate || frame(video);
        } catch { showFailure('Empty'); return; }
        beep(true);
        frozen.className = video.className;
        frameBox.append(frozen);
        video.hidden = reticle.hidden = true;
        stopStream();
        $('live-controls').hidden = true;
        $('review-controls').hidden = false;
        $('live-note').textContent = say('使用照片後會再檢查剪影。','The outline will be checked after you accept.');
        feedback.textContent = say('檢查頭、手、腳是否都入鏡，畫面有沒有模糊。', 'Check that your head, hands and feet are visible and sharp.');
        $('accept').focus({preventScroll:true});
    }
    shoot.onclick = () => {
        if (auto) {
            stopCountdown();
            setLive(false);
            return;
        }
        if (counter) { stopCountdown(); return; }
        if (selected()) {
            auto = new SteadyShot();
            autoLimit = setTimeout(()=>normalTimer(say(
                '這次未能確認姿勢，已切回 10 秒倒數。按拍照再試。',
                'Could not confirm the pose. Switched back to a 10-second timer. Press Camera to try again.'
            )),90000);
            $('flip').disabled = timer.disabled = live.disabled = true;
            shoot.querySelector('span').textContent = t('cancel');
            if (!scanning) setLive(true);
            return;
        }
        const seconds = Number(timer.value);
        if (!seconds) { photograph(); return; }
        $('flip').disabled = timer.disabled = true;
        direction.hidden = true;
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
        if (!guide) landmarks.hidden=true;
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
        clearTimeout(autoLimit);
        clearTimeout(next);
        preview?.stop();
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
