import { $, say, t } from './language.mjs';
import { backToPair, panel } from './guide.mjs';
import { paintView } from './paint-view.mjs';

// Show the captured pixels at the original aspect ratio. Region shortcuts
// move the viewport only. A manual shot may have no position estimate.
export function reviewShot(view,photo,mark,back,retake) {
    const side=view==='side';
    const regions={
        all:[say('全身','Full'),say('檢查輪廓是否清晰。點選部位放大，也可雙指縮放、拖曳移動。',
            'Check that the outline is sharp. Pick an area, pinch to zoom or drag to move.')],
        head:[say('頭頂','Head'),say('頭頂要留白，頭髮收好，視線朝身體前方。',
            'Leave space above your head. Tie back hair and look straight ahead.'),.055,.26,.25],
        torso:side
            ? [say('肩髖','Torso'),say('肩膀與髖部一起轉滿 90°，手臂放鬆垂在大腿旁。',
                'Turn both shoulders and hips 90°. Rest arms by your thighs.'),.36,.35,.52]
            : [say('手臂與腰','Arms'),say('手掌低於腰線，兩邊手臂和腰之間都能看見背景。',
                'Keep hands below the waist, with a visible gap on each side.'),.39,.62,.49],
        feet:[say('雙腳','Feet'),side
            ? say('兩腳平行、腳跟重疊。確認腳趾和腳底完整入鏡。',
                'Keep feet parallel with heels overlapping. Include toes and soles.')
            : say('雙腳約與髖同寬，腳尖向前。確認兩腳踩地、腳底留白。',
                'Stand hip-width apart, toes forward. Check both heels and space below the feet.'),
            .91,side ? .29 : .40,.31],
    };
    const title=t(view+'Title')+' · '+say('放大檢查','Inspect photo');
    const body=panel(title,`
      <div class="edit-preview" id="shot-preview" tabindex="0" role="group" aria-label="${title}" aria-describedby="shot-tip"></div>
      <div class="shot-controls">
        <div class="toolbar shot-parts">
          ${Object.entries(regions).map(([key,[label]])=>
            `<button class="subtle" data-area="${key}">${label}</button>`).join('')}
        </div>
        <p id="shot-tip" role="status"></p>
        <div class="toolbar shot-zoom">
          <small>${photo.width} × ${photo.height} px</small>
          <button id="shot-out" class="text" data-label="zoomLess"><i data-icon="minus"></i></button>
          <button id="shot-reset" class="text" aria-label="${say('顯示全圖','Fit image')}">1×</button>
          <button id="shot-in" class="text" data-label="zoomMore"><i data-icon="plus"></i></button>
        </div>
        <div class="modal-actions">
          <button id="shot-repeat" class="outline"><i data-icon="camera"></i>${say('重拍這張','Retake')}</button>
          <button id="shot-back" class="primary">${t('backToPair')}</button>
        </div>
      </div>`,'editing shot-review');
    const modal=$('modal'),restoreClose=backToPair(leave);
    $('shot-preview').append(photo);
    const viewport=paintView(photo,{
        zoomIn:$('shot-in'), zoomOut:$('shot-out'), reset:$('shot-reset'),
    });
    const buttons=body.querySelectorAll('[data-area]');
    function show(key) {
        if (viewport.active) return;
        const [,tip,level,width,height]=regions[key];
        const {cx,y,h}=mark || {cx:.5,y:.10,h:.80};
        if (key==='all') viewport.focus(.5,.5,1,1);
        else viewport.focus(cx,y+level*h,h*width*photo.height/photo.width,h*height);
        for (const button of buttons)
            button.setAttribute('aria-pressed',String(button.dataset.area===key));
        $('shot-tip').textContent=tip;
    }
    for (const button of buttons) button.onclick=()=>show(button.dataset.area);
    $('shot-reset').onclick=()=>show('all');
    function dispose(event) {
        // A previous dialog can dispatch its queued close event after
        // the next panel has opened on the shared element.
        if (event && modal.open) return;
        viewport.dispose();
        photo.removeAttribute('style');
        restoreClose();
        modal.removeEventListener('close',dispose);
    }
    function leave() {
        dispose();
        back();
    }
    modal.addEventListener('close',dispose);
    $('shot-back').onclick=leave;
    $('shot-repeat').onclick=()=>{ dispose(); retake(); };
    show('all');
    $('shot-preview').focus({preventScroll:true});
}
