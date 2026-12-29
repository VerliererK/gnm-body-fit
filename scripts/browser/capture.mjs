import { $, say, t } from './language.mjs';
import { frame, previewJobs } from './jobs.mjs';
import { cue, drawPose, promptFor, showView, viewfinder } from './viewfinder.mjs';
import { Signals } from './signals.mjs';
import { LevelMeter } from './level.mjs';
import { CaptureScreen } from './screen.mjs';
import { DistanceCrop, framing, PreviewClock, SteadyShot, station } from './framing.mjs';

let active;
export function stopCamera() { active?.(); }

function failure(reason) {
    if (['NotAllowedError','SecurityError'].includes(reason))
        return say('相機權限未開啟。可在瀏覽器的網站設定允許相機，或直接選照片。', 'Allow camera access in site settings or choose an existing photo.');
    if (reason === 'Hidden' || reason === 'Ended')
        return say('相機已停止，按「重新開啟相機」可繼續拍照。','Camera stopped. Select Retry camera to continue.');
    if (reason === 'NotReadableError')
        return say('其他應用程式可能正在使用相機。請先關閉後再試。', 'Close other apps that might be using your camera and try again.');
    return say('無法啟用相機。可以用手機相機拍好，再按「選照片」。','Camera unavailable. Take photos with your camera app and choose them here.');
}

export function camera(view, options) {
    stopCamera();
    const { sequence, accept, choose, back, sound } = options;
    const body = viewfinder(view, options);
    const video = body.querySelector('video');
    const frameBox = body.querySelector('.camera-frame');
    const area = body.querySelector('.camera-window');
    const reticle = body.querySelector('.reticle');
    const feedback = $('camera-feedback'), count = $('countdown'), error = $('camera-error');
    const shoot = $('shoot'), live = $('live'), audio = $('audio');
    const landmarks = $('landmarks');
    const box = $('live-rect'), direction = $('live-cue'), timer = $('timer');
    const signals = new Signals(audio,sound,options.voice);
    signals.onchange = enabled => {
        if (audio.disabled) audio.textContent = t('audioUnavailable');
        options.onSound?.(enabled);
    };
    const meter = new LevelMeter($('level-toggle'),$('level-display'),{
        waiting: say('固定手機，等待感測器…','Hold the phone still…'),
        unavailable: say('感測器無法使用。請對照門框把手機立直。','Sensor unavailable. Align the phone with a door frame.'),
        pitch: say('前後傾，請把手機立直','Tilted · Stand the phone upright'),
        roll: say('左右歪，請調平手機','Leaning · Level left to right'),
        level: say('已接近水平，確認鏡頭與腰同高','Nearly level · Check waist height'),
    });
    const screen = new CaptureScreen();
    const crop = sequence && options.autoCrop ? new DistanceCrop() : null;
    let zoom = 1;
    function setZoom(scale) {
        zoom = scale;
        video.style.setProperty('--crop',String(zoom));
        $('camera-zoom').hidden = zoom===1;
        $('camera-zoom').textContent = say('中央取景','Crop') + ' ' + zoom + '×';
        landmarks.hidden = box.hidden = direction.hidden = count.hidden = true;
        crop?.reset();
        auto?.reset();
    }
    let auto, preview, autoLimit, front;
    let reference = options.framing?.reference;
    let orientation = 0;
    if (sequence || options.steady) timer.value = 'auto';
    const selected = () => timer.value === 'auto';
    function timerText() {
        if (sequence) {
            $('live-note').textContent = say('站穩後自動倒數。正面拍好後，請原地轉 90°。',
                'Hold still for the countdown. After the front photo, turn 90° in place.');
            shoot.querySelector('span').textContent = say('開始連拍','Start pair');
            return;
        }
        $('live-note').textContent = selected()
            ? say('站穩拍會開啟即時提醒（首次約 21 MB）。姿勢穩定後倒數 3 秒。','Steady uses live tips (about 21 MB on first use). Hold still for a 3-second countdown.')
            : say('外框只供參考，無需貼合體型。','Use the drawing for posture. Your shape can differ.');
        shoot.querySelector('span').textContent = selected() ? say('開始','Start') : t('camera');
    }
    timer.onchange = timerText;
    let facing = options.framing?.facing || 'user', stream, generation = 0, streamId = 0;
    let counter, frozen, playing = false, scanning = false, disposed = false;
    let guide = true;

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
    const clock = new PreviewClock(video, () => {
        if (disposed || !scanning) return;
        crop?.reset();
        auto?.reset();
        landmarks.hidden = box.hidden = direction.hidden = count.hidden = true;
        feedback.classList.remove('ready');
        feedback.textContent = say('相機畫面暫停，等待新畫面後再偵測。','Camera paused. Waiting for new frames.');
    });
    const observer = new ResizeObserver(fitFrame);
    observer.observe(area);
    video.onresize = () => {
        orientation++;
        crop?.reset();
        fitFrame();
        if (auto) {
            auto.reset();
            count.hidden = true;
        }
    };
    function stopStream() {
        screen.release();
        meter.available(false);
        playing = false;
        streamId++;
        if (stream) for (const track of stream.getTracks()) track.stop();
        stream = video.srcObject = null;
    }
    function setLive(enabled) {
        scanning = enabled;
        generation++;
        clock.cancel();
        preview?.stop();
        preview = enabled ? previewJobs() : null;
        live.setAttribute('aria-pressed',String(enabled));
        landmarks.hidden = box.hidden = direction.hidden = true;
        reticle.classList.toggle('tracking',enabled);
        feedback.classList.remove('ready');
        feedback.textContent = enabled
            ? say('準備即時提醒，首次需下載約 21 MB…','Preparing live tips. First download is about 21 MB…')
            : sequence ? say('固定手機，按「開始連拍」後再退到畫面中央。','Secure the phone. Press Start pair and step into the centre.')
            : say('頭頂、腳底靠近兩條橫線。可選「站穩拍」自拍。', 'Frame head and feet near the lines. Choose Steady for hands-free capture.');
        if (enabled) clock.schedule(0,()=>inspect(generation));
    }
    function showAdvice(sample,problem) {
        const code = problem || sample?.issue || (!sample?.direction && 'uncertain');
        const good = !code;
        feedback.classList.toggle('ready',good);
        const status = good ? auto ? auto.deadline === null ? 'hold' : 'steady' : 'ready' : code;
        const words = cue(status,view === 'side');
        const heading = auto ? promptFor(status,view) : '';
        if (feedback.textContent !== heading + words) {
            feedback.textContent = words;
            if (heading) {
                const title = document.createElement('strong');
                title.textContent = heading;
                feedback.prepend(title);
            }
        }
        const symbol = {moveLeft:'←',moveRight:'→',returnLeft:'←',returnRight:'→',ready:'✓',hold:'✓'}[status];
        direction.textContent = symbol || '';
        direction.hidden = !symbol || !count.hidden;
        direction.classList.toggle('ready',good);
        box.hidden = !sample;
        if (auto && signals.enabled) {
            const move = ['moveLeft','moveRight'].includes(status);
            const text = ['returnLeft','returnRight'].includes(status)
                ? say('請回到正面照的站位','Return to your original spot')
                : move && (view === 'side' || facing !== 'user')
                ? say('請移到畫面中央','Move to the centre') : heading;
            signals.guide.update(good ? null : text);
        }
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
        if (sequence) { endPair(text); return; }
        timer.value = '10';
        stopCountdown();
        setLive(false);
        feedback.textContent = text;
    }
    async function inspect(ticket) {
        if (!playing || disposed || !scanning || frozen || ticket !== generation) return;
        const time = performance.now();
        const armed = auto, originalOrientation = orientation;
        try {
            // Keep the exact full-resolution shutter frame until its own
            // outline has passed. Never save a later, unchecked video frame.
            const candidate = armed?.due(time) ? frame(video,1800,zoom) : null;
            const canvas = candidate ? frame(candidate,640) : frame(video,640,zoom);
            const {p,pose,width,height} = await preview.analyze(view,canvas,({step,bytes,total})=>{
                if (ticket !== generation || !total || !['ort','pose'].includes(step)) return;
                feedback.textContent = say('準備即時提醒','Preparing live tips') + ' · ' +
                    (step === 'ort' ? '1/2' : '2/2') + ' · ' + Math.floor(100*bytes/total) + '%';
            });
            if (ticket !== generation || disposed) return;
            // A rotation may have completed while the worker was busy.
            if (orientation !== originalOrientation) {
                clock.schedule(85,()=>inspect(ticket));
                return;
            }
            const sample = framing(view,p,width,height,facing==='user',pose);
            if (crop && zoom===1 && !front && armed && armed===auto) {
                const adjustment = crop.update(sample,pose.confidence,video.videoHeight,time);
                if (adjustment?.scale) {
                    // A fresh series of frames at this framing must pass
                    // all pose checks before either shutter can fire.
                    setZoom(adjustment.scale);
                    showAdvice(null,'framing');
                    clock.schedule(85,()=>inspect(ticket));
                    return;
                }
                if (adjustment) sample.issue = adjustment.issue;
            }
            if (view === 'side' && reference?.facing === facing) {
                sample.issue = station(reference,sample) || sample.issue;
                // The user may turn to either side. Match the displayed
                // direction only after the tracker recognises the side pose.
                if (sample.direction==='side' && !sample.issue)
                    reticle.querySelector('img').classList.toggle('mirror',(p.facing>0)===(facing==='user'));
            }
            drawPose(landmarks,guide,facing,pose,width,height,sample.issue);
            if (armed && armed === auto) {
                const remaining = armed.update(sample,time);
                if (remaining === 0 && candidate) { photograph(candidate,sample); return; }
                if (remaining !== null) {
                    if (count.hidden || count.textContent !== String(remaining)) signals.play();
                    count.hidden = false;
                    count.textContent = remaining;
                } else count.hidden = true;
            }
            showAdvice(sample);
        } catch (err) {
            if (ticket !== generation || disposed) return;
            crop?.reset();
            if (auto) {
                auto.reset();
                count.hidden = true;
            }
            if (['runtime','network','integrity','worker','simdRequired'].includes(err.code)) {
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
        if (scanning && ticket === generation) clock.schedule(auto ? 85 : 135,()=>inspect(ticket));
    }
    function stopCountdown() {
        screen.release();
        clearInterval(counter);
        clearTimeout(autoLimit);
        counter = auto = null;
        if (crop) setZoom(1);
        meter.available(playing);
        signals.guide.stop();
        body.classList.remove('hands-free');
        count.hidden = true;
        $('flip').disabled = live.disabled = !playing;
        timer.disabled = false;
        timerText();
    }
    function showFailure(reason) {
        if (front) { endPair(failure(reason)); return; }
        stopCountdown();
        setLive(false);
        stopStream();
        error.textContent = failure(reason);
        error.hidden = false;
        $('pick-front').hidden = !sequence || !choose;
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
        error.hidden = $('pick-front').hidden = $('reconnect').hidden = true;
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
            setZoom(options.framing?.zoom || 1);
            video.classList.toggle('mirror',facing==='user');
            video.srcObject = stream;
            await video.play();
            if (id !== streamId || disposed) return;
            playing = true;
            meter.available(true);
            track.onended = () => { if (id === streamId && !disposed) showFailure('Ended'); };
            fitFrame();
            shoot.disabled = $('flip').disabled = live.disabled = false;
            setLive(false);
        } catch (err) {
            if (id === streamId && !disposed) showFailure(err.name);
        }
    }
    function arm() {
        screen.hold();
        meter.available(false);
        clearTimeout(autoLimit);
        auto = new SteadyShot();
        autoLimit = setTimeout(()=>normalTimer(sequence
            ? say('未能確認姿勢，可再試一次或改用一般倒數。','Could not confirm the pose. Try again or use the regular timer.')
            : say('這次未能確認姿勢，已切回 10 秒倒數。按拍照再試。',
                'Could not confirm the pose. Switched back to a 10-second timer. Press Camera to try again.')
        ),90000);
        body.classList.add('hands-free');
        $('flip').disabled = timer.disabled = live.disabled = true;
        shoot.querySelector('span').textContent = t('cancel');
        if (!scanning) setLive(true);
    }
    function endPair(reason, side) {
        const photos = { front, side };
        dispose(!!side);
        if ($('modal').open) sequence(photos,reason,{zoom,facing,reference});
    }
    function nextView(candidate) {
        if (view === 'side') {
            signals.play('done');
            endPair(null,candidate);
            return;
        }
        // Reuse the camera and the loaded pose model. A fresh stability gate
        // rejects any front view and movement during the turn.
        front = candidate;
        view = 'side';
        showView(view,true);
        signals.play('turn');
        if (signals.enabled) signals.guide.announce(t('turnCue'));
        arm();
        landmarks.hidden = box.hidden = direction.hidden = count.hidden = true;
        feedback.classList.add('ready');
        feedback.innerHTML = say('<strong>原地轉 90°</strong>正面已拍好。肩髖一起轉，雙手放鬆。',
            '<strong>Turn 90°</strong>Front done. Turn shoulders and hips together. Relax your arms.');
        const ticket = ++generation;
        clock.schedule(3200,()=>inspect(ticket));
    }
    function photograph(candidate,sample) {
        if (!playing || disposed || document.hidden || !$('modal').open) return;
        if (video.paused || video.readyState < 2 || stream.getVideoTracks()[0]?.muted) {
            showFailure('Ended');
            return;
        }
        // Reuse the mark for a side retake on the same camera. A manual
        // front retake has no checked frame and invalidates the old mark.
        if (view === 'front') reference = sample && {
            cx:sample.cx, h:sample.h, aspect:sample.aspect, lower:sample.lower, facing,
        };
        if (sequence) { nextView(candidate); return; }
        stopCountdown();
        setLive(false);
        try {
            frozen = candidate || frame(video,1800,zoom);
        } catch { showFailure('Empty'); return; }
        if (timer.value==='0') signals.start('done');
        else signals.play('done');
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
            if (front) { endPair(); return; }
            stopCountdown();
            setLive(false);
            return;
        }
        if (counter) { stopCountdown(); return; }
        if (selected()) {
            signals.start();
            if (signals.enabled) signals.guide.announce(view === 'front'
                ? t('faceCue')
                : say('請側身站好，雙腳對齊。','Stand sideways with your feet aligned.'));
            arm();
            return;
        }
        meter.available(false);
        const seconds = Number(timer.value);
        if (!seconds) { photograph(); return; }
        screen.hold();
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
                if (remaining === seconds) signals.start();
                else if (remaining <= 3) signals.play();
                last = remaining;
            }
        }
        tick();
        counter = setInterval(tick,80);
    };
    live.onclick = () => setLive(!scanning);
    $('outline').onclick = () => {
        guide = !guide;
        reticle.hidden = !guide;
        if (!guide) landmarks.hidden=true;
        $('outline').setAttribute('aria-pressed',String(guide));
    };
    $('turn').onclick = () => reticle.querySelector('img').classList.toggle('mirror');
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
        if (!back) $('modal').close();
        accept(canvas,{zoom,facing,reference});
    };
    $('file-instead').onclick = () => {
        dispose();
        if (back) back();
        else { $('modal').close(); choose(); }
    };
    $('pick-front').onclick = () => {
        dispose();
        choose();
    };
    $('reconnect').onclick = connect;
    function dispose(finish = false) {
        if (disposed) return;
        disposed = true;
        body.classList.remove('hands-free');
        generation++;
        clearInterval(counter);
        clearTimeout(autoLimit);
        clock.cancel();
        preview?.stop();
        stopStream();
        meter.dispose();
        observer.disconnect();
        front = null;
        signals.close(finish === true);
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
