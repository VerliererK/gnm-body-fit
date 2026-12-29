// A pair stays inside this dialog until the user confirms it. A retake can
// replace one frame without committing the other or opening the camera twice.
import { $, english, say, t } from './language.mjs';
import { localVoice } from './spoken.mjs';
import { message, panel } from './guide.mjs';
import { floorGuide } from './diagrams.mjs';
import { camera, shotLighting } from './capture.mjs';
import { practice } from './practice.mjs';
import { reviewShot } from './shot-review.mjs';

const slots = ['front','side'];

export function selfie(confirm, takeOne, choose, sound = true) {
    let voice = null, autoCrop = true, timed = false;
    // Focus presets follow their exact shutter frame, including on retakes.
    const marks=new WeakMap();
    function remember(photo,{cx,y,h},facing) {
        marks.set(photo,{cx:facing==='user'?1-cx:cx,y,h});
    }
    const onSound = enabled => { sound = enabled; };
    function prepare(reason = '') {
        const body = panel(t('selfie'), `
          <div class="pair-scroll">
          <p class="notice" id="pair-reason" hidden></p>
          <div class="pair-content">
          <div class="pair-method" role="group" aria-label="${say('拍攝方式','Capture method')}">
            <button class="subtle" id="pair-steady" aria-describedby="pair-how">${say('站穩拍','Steady')}</button>
            <button class="subtle" id="pair-timed" aria-describedby="pair-how">${say('定時拍','Timer')}</button>
          </div>
          <p id="pair-how" role="status"></p>
          <p>${say('手機固定在腰部高度，鏡頭保持水平。站在約 3–4 m 外，兩張都在同一處拍。','Secure the phone level at waist height. Stand about 3–4 m away for both photos.')}</p>
          <div class="pair-previews">
            ${slots.map((view,i)=>`<div>
              <img src="${view}.svg" alt="">
              <h3>${i+1} · ${t(view+'Title')}</h3>
              <p>${t(view+'Tip')}</p>
            </div>`).join('')}
          </div>
          <button id="pair-practice" class="link"><i data-icon="play"></i>${say('先看 12 秒示範，不開相機','Practice for 12 s · Camera off')}</button>
          ${floorGuide()}
          <div class="sound-options">
          <label class="signals"><input type="checkbox" id="pair-crop" ${autoCrop?'checked':''}>
            <span>${say('人物偏小時，自動放大中央取景','Auto-crop the centre if you look small')}</span>
          </label>
          <label class="signals"><input type="checkbox" id="pair-audio" ${sound?'checked':''}>
            <span>${say('提示音 · 快速兩聲再轉身，長聲結束','Sound · Two quick beeps to turn, one long beep to finish')}</span>
          </label>
          <label class="signals" id="voice-option" hidden>
             <input type="checkbox" id="pair-voice">
             <span>${say('加上本機語音指引','Add on-device voice guidance')}</span>
          </label>
          </div>
          <p class="hint">${say('可取消或單獨重拍，確認後才使用。','Cancel or retake either photo before confirming.')}</p>
          </div>
          </div>
          <div class="modal-actions">
            <button id="pair-single" class="outline">${say('改拍單張','Single photo')}</button>
            <button id="pair-start" class="primary"><i data-icon="camera"></i>${say('開啟相機','Open camera')}</button>
          </div>`,'selfie');
        if (reason) {
            $('pair-reason').hidden = false;
            $('pair-reason').textContent = reason;
        }
        const audio = $('pair-audio'), speech = $('pair-voice');
        const select = useTimer => {
            timed = useTimer;
            $('pair-steady').setAttribute('aria-pressed',String(!timed));
            $('pair-timed').setAttribute('aria-pressed',String(timed));
            $('pair-crop').closest('label').hidden = timed;
            $('pair-how').textContent = timed
                ? say('按「開始定時」後，10 秒拍正面，再過 8 秒拍側面。不檢查姿勢，不自動取景。',
                    'Press Start timer for a front photo in 10 s and a side photo 8 s later. No pose checks or auto-crop.')
                : say('按「開始連拍」再入鏡。每張站穩後倒數 3 秒。首次姿勢檢查約 21 MB。',
                    'Press Start pair, then step into view. Hold each pose for a 3-second countdown. First pose check uses about 21 MB.');
        };
        $('pair-steady').onclick = () => select(false);
        $('pair-timed').onclick = () => select(true);
        select(timed);
        const synth = globalThis.speechSynthesis;
        const find = () => {
            const available = globalThis.SpeechSynthesisUtterance && localVoice(english);
            $('voice-option').hidden = !available || !sound;
            voice = voice && sound && available || null;
            speech.checked = !!voice;
        };
        const release = () => {
            synth?.removeEventListener('voiceschanged', find);
            $('modal').removeEventListener('close',release);
        };
        synth?.addEventListener('voiceschanged',find);
        $('modal').addEventListener('close',release);
        find();
        $('pair-crop').onchange = event => { autoCrop = event.currentTarget.checked; };
        audio.onchange = () => { sound = audio.checked; find(); };
        speech.onchange = () => { voice = speech.checked ? localVoice(english) : null; find(); };
        $('pair-practice').onclick = () => {
            release();
            practice(sound,voice,enabled=>{
                sound=enabled;
                prepare(reason);
                $('pair-practice').focus({preventScroll:true});
            },{timed});
        };
        $('pair-single').onclick = () => { release(); takeOne(); };
        $('pair-start').onclick = () => {
            release();
            camera('front',{ sequence: review, remember, timed, autoCrop: autoCrop && !timed,
                sound, onSound, voice, choose, back: () => prepare() });
        };
        body.scrollTop = 0;
    }
    function review(photos, reason, framing) {
        if (!photos.front) { prepare(reason); return; }
        const both = !!photos.side;
        const title = both ? say('確認兩張照片','Check both photos') : say('已拍好正面','Front captured');
        const check = both
            ? say('確認頭、手、腳都入鏡。正面肩髖正對鏡頭，腰側留空。側身轉滿 90°，腳跟對齊。',
                'Check head, hands and feet. Face the camera squarely with gaps by your waist. Turn 90° and align heels for the side.')
            : say('按側面照下方的「補拍」，或先使用正面照，稍後再補側面。',
                'Choose Take photo below the side view, or use the front now and add the side later.');
        const body = panel(title, `
          <div class="pair-scroll">
          <div class="pair-content">
          <div id="pair-reason" class="notice" hidden></div>
          <p>${framing.zoom>1 ? `<strong>${say('中央取景','Centre crop')} ${framing.zoom}×</strong> · ` : ''}${check}</p>
          <div class="pair-previews review-pair">
            ${slots.map(view=>`<div>
              ${photos[view]
                ? `<button class="pair-shot" id="shot-${view}" aria-label="${t(view+'Title')} · ${say('放大檢查','Inspect photo')}">
                     <span><i data-icon="expand"></i>${say('放大','Inspect')}</span>
                   </button>`
                : `<div class="pair-shot" id="shot-${view}"><img src="side.svg" alt=""></div>`}
              <h3>${t(view+'Title')}</h3>
              <button class="subtle" data-repeat="${view}"><i data-icon="camera"></i>${photos[view]?say('重拍','Retake'):say('補拍','Take photo')}</button>
            </div>`).join('')}
          </div>
          <p class="hint">${say('確認後會在裝置上去背並檢查剪影。關閉視窗會捨棄這次拍攝。','Confirm to process the photos on this device. Closing this dialog discards these shots.')}</p>
          </div>
          </div>
          <div class="modal-actions">
            <button class="outline" data-close>${say('捨棄','Discard')}</button>
            <button class="primary" id="pair-confirm">${both?say('使用兩張照片','Use both photos'):say('先使用正面','Use front only')}</button>
          </div>`,'selfie');
        const notice = $('pair-reason');
        function warn(text) {
            const p = document.createElement('p');
            p.textContent = text;
            notice.append(p);
            notice.hidden = false;
        }
        if (reason) warn(reason);
        for (const view of slots) {
            const photo = photos[view];
            const slot = $('shot-'+view);
            const button = body.querySelector('[data-repeat="'+view+'"]');
            button.setAttribute('aria-label',button.textContent+' · '+t(view+'Title'));
            button.onclick = () => camera(view,{
                accept: (canvas,next) => review({...photos,[view]:canvas},null,next),
                back: () => review(photos,reason,framing),
                framing, remember,
                sound, onSound, voice, steady: !timed && !reason,
            });
            if (photo) {
                const lighting = shotLighting(photo);
                if (lighting) {
                    warn(say('建議重拍'+t(view),'Retake '+t(view).toLowerCase())+' · '+message(lighting));
                    button.classList.add('suggested');
                    button.setAttribute('aria-describedby','pair-reason');
                }
                slot.prepend(photo);
                slot.onclick=()=>reviewShot(view,photo,marks.get(photo),()=>{
                    review(photos,reason,framing);
                    $('shot-'+view).focus();
                },button.onclick);
            }
        }
        if (!notice.hidden) $('pair-confirm').setAttribute('aria-describedby','pair-reason');
        $('pair-confirm').onclick = () => {
            $('modal').close();
            confirm(both ? photos : {front:photos.front});
        };
        $('pair-confirm').focus({preventScroll:true});
    }
    prepare();
}
