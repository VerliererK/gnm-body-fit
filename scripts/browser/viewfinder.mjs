import { $, say, t } from './language.mjs';
import { panel, message } from './guide.mjs';
import { limbCues } from './pose.mjs';

export function cue(code, side) {
    const words = {
        framing: ['人物偏小，正在調整中央取景。請保持站位。','Adjusting the crop. Stay on your mark.'],
        centreHeight: ['請把手機固定在腰部高度，保持水平，讓頭頂和腳底的留白接近。','Set the camera level at waist height. Leave similar space above your head and below your feet.'],
        returnNear: ['比正面照小，請靠近一點，回到原來的站位。','You look smaller. Move closer to your original spot.'],
        returnFar: ['比正面照大，請退後一點，回到原來的站位。','You look larger. Step back towards your original spot.'],
        returnLeft: ['往畫面左邊移動，回到正面照的站位。','Move left on screen to your original spot.'],
        returnRight: ['往畫面右邊移動，回到正面照的站位。','Move right on screen to your original spot.'],
        turnFront: ['肩膀和髖部都轉向正前方。','Square your shoulders and hips to the camera.'],
        square: ['雙腳別一前一後，讓肩膀和髖部正對鏡頭。','Stand with feet even. Square your shoulders and hips to the camera.'],
        turnSide: ['肩膀和髖部一起轉滿 90°。','Turn shoulders and hips together to a full side view.'],
        openArms: ['雙臂再張開一些，讓腰側露出空隙。','Open your arms a little more so your waist is visible.'],
        evenArms: ['放鬆肩膀，兩手保持同樣高度。','Relax your shoulders and level your hands.'],
        wide: ['雙腳稍微靠近，約與髖同寬。','Bring your feet a little closer, about hip-width apart.'],
        alignment: ['確認原地轉滿 90°，兩腳平行，讓腳跟在畫面上重疊。','Turn a full 90° in place and line up your heels on screen.'],
        step: ['請停下腳步，兩腳平行，腳跟都踩地。','Stand still with feet parallel and both heels down.'],
        lean: ['放鬆肩膀，重心平均放在兩腳。','Relax the shoulders and balance your weight on both feet.'],
        sideArms: ['雙臂自然垂下，手放在大腿旁。','Let your arms hang naturally by your thighs.'],
        far: ['往前一步，讓全身占畫面約八成。', 'Move one step closer to fill about 80% of the frame.'],
        near: ['退後半步，頭頂和腳底都要留白。', 'Step back. Leave space above your head and below your feet.'],
        headroom: ['頭頂太靠上，退後半步，讓頭頂上方留白。', 'Step back to leave space above your head.'],
        footroom: ['腳底太靠下，退後半步，讓腳底下方留白。', 'Step back to leave space below your feet.'],
        sideRoom: ['兩側空間不足。確認身後有空間，再退半步讓指尖也入鏡。', 'Leave room on both sides. If safe, step back a little to include your fingertips.'],
        moveLeft: ['往畫面左邊移動，站在中央。','Move towards the left of the screen to centre yourself.'],
        moveRight: ['往畫面右邊移動，站在中央。','Move towards the right of the screen to centre yourself.'],
        uncertain: side ? ['請側身站穩，肩膀和髖部一起轉滿 90°。','Turn shoulders and hips 90° and hold still.']
            : ['請面向鏡頭，讓手臂和腰側之間留空。','Face the camera and leave a gap on each side of your waist.'],
        hold: side ? ['腳跟對齊，視線朝前，保持自然呼吸。','Align heels, look ahead and breathe normally.']
            : ['肩膀和髖部正對鏡頭，保持自然呼吸。','Face the camera squarely and breathe normally.'],
        ready: ['全身已入鏡，請確認姿勢。','Full body in view. Check your posture.'],
        steady: side ? ['保持側身，視線朝前。','Stay sideways and look ahead.']
            : ['肩膀和髖部正對鏡頭。','Square shoulders and hips to the camera.'],
    };
    return words[code] ? say(...words[code]) : message(code);
}

// A short cue stays legible at the suggested camera distance. The longer
// description is also kept in the live region for someone helping with the shot.
const prompts = {
    dark: ['請補光','Add light'],
    bright: ['避開強光','Avoid glare'],
    flat: ['檢查鏡頭','Check lens'],
    framing: ['原地站穩','Stay in place'],
    centreHeight: ['上下置中','Centre vertically'],
    raised: ['手臂降低','Lower arms'],
    turnFront: ['面向鏡頭','Face camera'],
    square: ['身體轉正','Face squarely'],
    turnSide: ['轉滿 90°','Turn 90°'],
    openArms: ['雙臂張開','Arms out'],
    evenArms: ['雙手等高','Level hands'],
    wide: ['雙腳靠近','Feet closer'],
    alignment: ['轉正，腳跟對齊','Turn · Align heels'],
    step: ['雙腳踩穩','Heels down'],
    lean: ['站直放鬆','Stand tall'],
    sideArms: ['手臂放下','Arms down'],
    far: ['靠近一點','Move closer'],
    near: ['退後半步','Step back'],
    moveLeft: ['往畫面左邊','Move left'],
    moveRight: ['往畫面右邊','Move right'],
    hold: ['保持不動','Hold still'],
    ready: ['已入鏡','In frame'],
    steady: ['保持姿勢','Hold still'],
    multiple: ['只留一人','One person'],
    stance: ['雙腳分開','Feet apart'],
    side_gap: ['雙腳對齊','Align feet'],
    enter: ['請走進畫面','Step in frame'],
};
const samePrompt = {
    returnNear:'far', returnFar:'near', returnLeft:'moveLeft', returnRight:'moveRight',
    frontOnly:'turnFront', sideOnly:'turnSide', side_pose:'turnSide',
    arms:'openArms', headroom:'near', footroom:'near', sideRoom:'near', cropped:'near', tiny:'far',
};
export function promptFor(status,view) {
    const key = status==='uncertain' ? (view==='front' ? 'turnFront' : 'turnSide') : samePrompt[status] || status;
    return say(...(prompts[key] || prompts.enter));
}

export function showView(view, pair) {
    const title = (pair ? (view==='front' ? '1 / 2 · ' : '2 / 2 · ') : '') + t(view+'Title');
    $('modal-title').textContent = title;
    const body = $('modal-body');
    body.querySelector('.pose-note').textContent = t(view+'Tip');
    body.querySelector('.reticle img').src = view+'.svg';
    $('turn').hidden = view==='front';
}

export function viewfinder(view, {sequence,back,voice,timed}) {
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
          <span id="camera-zoom" hidden></span>
          <output id="countdown" hidden></output>
        </div>
        <p id="level-display" hidden><span role="status"></span><b aria-hidden="true"></b></p>
        <p id="camera-error" hidden></p>
      </div>
      <div id="camera-feedback" role="status"></div>
      <div id="live-controls">
        <div class="toolbar">
          <button class="subtle" id="outline" aria-pressed="true"><i data-icon="frame"></i>${say('疊框','Guide')}</button>
          <button class="subtle" id="turn" hidden><i data-icon="swap"></i>${say('轉向','Turn')}</button>
          <button class="subtle" id="flip"><i data-icon="flip"></i>${say('換鏡頭','Flip')}</button>
          <button class="subtle" id="live" aria-pressed="false" ${timed?'hidden':''}><i data-icon="scan"></i>${say('即時提醒','Live tips')}</button>
        </div>
        <div class="shutter-row">
          <label ${sequence?'hidden':''}>${say('倒數','Timer')} <select id="timer">
            <option value="auto">${say('站穩拍','Steady')}</option>
            <option value="0">${say('立即','Off')}</option>
            <option value="3">3 s</option><option value="5">5 s</option>
            <option value="10" selected>10 s</option><option value="15">15 s</option>
          </select></label>
          <button class="primary" id="shoot" aria-describedby="camera-feedback" disabled><i data-icon="camera"></i><span>${t('camera')}</span></button>
          <button class="text" id="audio" aria-pressed="false"><i data-icon="speaker"></i>${voice?say('聲音','Sound'):say('提示音','Beep')}</button>
        </div>
      </div>
      <div id="review-controls" class="modal-actions" hidden>
        <button id="retake" class="outline">${say('重拍','Retake')}</button>
        <button id="accept" class="primary" aria-describedby="camera-feedback">${say('使用照片','Use photo')}</button>
      </div>
      <div class="camera-fallback">
        <button id="file-instead" class="link">${back
            ? '<i data-icon="back"></i>'+say('返回','Back')
            : '<i data-icon="photo"></i>'+t('album')}</button>
        <button id="pick-front" class="link" hidden><i data-icon="photo"></i>${say('選正面照','Choose front')}</button>
        <button id="reconnect" class="link" hidden>${say('重新開啟相機','Retry camera')}</button>
        <small class="hint" id="live-note">${say('外框只供參考，無需貼合體型。','Use the drawing for posture. Your shape can differ.')}</small>
      </div>`, 'camera-dialog');
    showView(view,sequence);
    return body;
}

export function drawPose(landmarks,guide,facing,pose,width,height,issue,view) {
    landmarks.hidden = !guide || pose.confidence < 0.7;
    if (landmarks.hidden) return;
    landmarks.width = width*3;
    landmarks.height = height*3;
    const ctx = landmarks.getContext('2d');
    ctx.scale(3,3);
    const points = pose.points;
    const x = p => facing === 'user' ? width-p.x : p.x;
    const arm = ['raised','arms','openArms','evenArms','sideArms'];
    const leg = ['step','wide','stance','alignment','square'];
    const torso = ['turnFront','turnSide','lean','side_pose','frontOnly','sideOnly','square'];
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
    if (view!=='front') return;
    for (const {x,y,dx,dy} of limbCues(pose,issue,facing==='user',width,height)) {
        const length = Math.hypot(dx,dy);
        ctx.save();
        ctx.translate(x,y);
        ctx.rotate(Math.atan2(dy,dx));
        ctx.beginPath();
        ctx.moveTo(0,-2);
        ctx.lineTo(length-8,-2);
        ctx.lineTo(length-8,-6);
        ctx.lineTo(length,0);
        ctx.lineTo(length-8,6);
        ctx.lineTo(length-8,2);
        ctx.lineTo(0,2);
        ctx.closePath();
        ctx.lineJoin = 'round';
        ctx.strokeStyle = '#493011';
        ctx.lineWidth = 2;
        ctx.stroke();
        ctx.fillStyle = '#ffdb77';
        ctx.fill();
        ctx.restore();
    }
}
