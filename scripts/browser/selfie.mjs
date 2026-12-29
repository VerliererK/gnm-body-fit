// A pair stays inside this dialog until the user confirms it. A retake can
// replace one frame without committing the other or opening the camera twice.
import { $, say, t } from './language.mjs';
import { panel } from './guide.mjs';
import { camera } from './capture.mjs';

const slots = ['front','side'];

export function selfie(confirm, takeOne) {
    let sound = true;
    function prepare(reason = '') {
        const body = panel(t('selfie'), `
          <p class="notice" id="pair-reason" hidden></p>
          <div class="pair-content">
          <p>${say('手機固定在腰部高度，鏡頭保持水平。站在約 3–4 m 外，兩張都在同一處拍。','Secure the phone level at waist height. Stand about 3–4 m away for both photos.')}</p>
          <div class="pair-previews">
            ${slots.map((view,i)=>`<div>
              <img src="${view}.svg" alt="">
              <h3>${i+1} · ${t(view+'Title')}</h3>
              <p>${t(view+'Tip')}</p>
            </div>`).join('')}
          </div>
          <p>${say('開啟相機後，按「開始連拍」再入鏡。站穩後每張倒數 3 秒。側身時目視前方，保持自然呼吸。','Press Start pair, then step into view. Hold each pose for the countdown. Look ahead and breathe normally.')}</p>
          <label class="signals"><input type="checkbox" id="pair-audio" ${sound?'checked':''}>
            <span>${say('提示音 · 快速兩聲再轉身，長聲結束','Sound · Two quick beeps to turn, one long beep to finish')}</span>
          </label>
          <p class="hint">${say('連拍會在裝置上檢查姿勢，首次約 21 MB。可取消或單獨重拍，確認後才使用。','On-device pose checks use about 21 MB on first use. Retake either before confirming.')}</p>
          </div>
          <div class="modal-actions">
            <button id="pair-single" class="outline">${say('改拍單張','Single photo')}</button>
            <button id="pair-start" class="primary"><i data-icon="camera"></i>${say('開啟相機','Open camera')}</button>
          </div>`,'selfie');
        if (reason) {
            $('pair-reason').hidden = false;
            $('pair-reason').textContent = reason;
        }
        $('pair-audio').onchange = () => { sound = $('pair-audio').checked; };
        $('pair-single').onclick = takeOne;
        $('pair-start').onclick = () => camera('front',{
            sequence: review, sound, back: () => prepare(),
        });
        body.scrollTop = 0;
    }
    function review(photos, reason) {
        if (!photos.front) { prepare(reason); return; }
        const both = !!photos.side;
        const title = both ? say('確認兩張照片','Check both photos') : say('已拍好正面','Front captured');
        const body = panel(title, `
          <p id="pair-reason" class="notice" hidden></p>
          <div class="pair-content">
          <p>${say('檢查頭頂、指尖和腳底是否清楚入鏡。正面要看得到腰側空隙，側面要轉滿 90°、雙腳對齊。','Check that head, hands and feet are clear. Look for gaps beside your waist in front and aligned feet at 90° from the side.')}</p>
          <div class="pair-previews review-pair">
            ${slots.map(view=>`<div>
              <div class="pair-shot" id="shot-${view}"></div>
              <h3>${t(view+'Title')}</h3>
              <button class="subtle" data-repeat="${view}"><i data-icon="camera"></i>${photos[view]?say('重拍','Retake'):say('補拍','Take photo')}</button>
            </div>`).join('')}
          </div>
          <p class="hint">${say('確認後會在裝置上去背並檢查剪影。關閉視窗會捨棄這次拍攝。','Confirm to process the photos on this device. Closing this dialog discards these shots.')}</p>
          </div>
          <div class="modal-actions">
            <button class="outline" data-close>${say('捨棄','Discard')}</button>
            <button class="primary" id="pair-confirm">${both?say('使用兩張照片','Use both photos'):say('先使用正面','Use front only')}</button>
          </div>`,'selfie');
        if (reason) {
            $('pair-reason').hidden = false;
            $('pair-reason').textContent = reason;
        }
        for (const view of slots) {
            const photo = photos[view];
            const slot = $('shot-'+view);
            if (photo) slot.append(photo);
            else slot.innerHTML = '<img src="side.svg" alt="">';
            const button = body.querySelector('[data-repeat="'+view+'"]');
            button.setAttribute('aria-label',button.textContent+' · '+t(view+'Title'));
            button.onclick = () => camera(view,{
                accept: canvas => review({...photos,[view]:canvas}),
                back: () => review(photos),
                sound, steady: !reason,
            });
        }
        $('pair-confirm').onclick = () => {
            $('modal').close();
            confirm(both ? photos : {front:photos.front});
        };
        $('pair-confirm').focus({preventScroll:true});
    }
    prepare();
}
