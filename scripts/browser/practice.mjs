// A timed walk-through. This module never accesses a camera, photo or worker.
import { $, say, t } from './language.mjs';
import { panel } from './guide.mjs';
import { turnDiagram } from './diagrams.mjs';
import { Signals } from './signals.mjs';

export function practice(sound,voice,back,{timed=false,fromGuide=false,setupPair=null}={}) {
    const phases=[
        {
            label:t('front'),
            title:say('正對鏡頭，微張雙臂','Face the camera, arms out'),
            cue:say('雙腳與髖同寬。手臂張開約 25–35°，腰側要看得到空隙。','Feet hip-width apart. Open arms 25–35° so you can see a gap by each side of your waist.'),
        },
        {
            label:say('轉身','Turn'),
            title:say('原地轉 90°','Turn 90° in place'),
            cue:say('肩膀、髖部和腳尖一起轉。左右都可以，轉好後別回頭看手機。','Turn your shoulders, hips and toes together in either direction. Keep looking ahead.'),
        },
        {
            label:t('side'),
            title:say('腳跟對齊，手臂放鬆','Align heels and relax arms'),
            cue:say('兩腳平行，從鏡頭看腳跟要重疊。手放在大腿旁，保持自然呼吸。','Keep feet parallel with heels lined up on screen. Hands beside thighs. Breathe normally.'),
        },
        {
            label:say('完成','Done'),
            title:say('示範結束','Practice complete'),
            cue:fromGuide
                ? say('實拍時固定手機，兩張都在同一處拍。確認頭、手、腳完整入鏡。','Keep the phone still. Take both photos from the same spot, with head, hands and feet visible.')
                : timed
                ? say('定時實拍時，10 秒拍正面，轉身後再拍側面。兩張相隔 8 秒，不檢查姿勢。',
                    'The real timer takes the front at 10 s and the side 8 s later, without pose checks.')
                : say('實拍時，每張都會等站穩再倒數。拍完可以只重拍其中一張。','During capture, each countdown waits for a steady pose. You can retake either photo.'),
        },
    ];
    const body=panel(say('連拍示範 · 相機關閉','Practice · Camera off'),`
      <div id="practice">
        <ol>${phases.map(phase=>`<li>${phase.label}</li>`).join('')}</ol>
        <div class="practice-grid">
          <div class="practice-art">
            <img src="front.svg" alt=""><img src="side.svg" alt="" hidden>
            <output id="practice-count" hidden></output>
          </div>
          <div class="practice-text">
            <figure>${turnDiagram()}<figcaption>${say('俯視圖 · 鏡頭在下方','Top view · Camera below')}</figcaption></figure>
            <div role="status" aria-atomic="true"><h3></h3><p></p><span id="practice-tone"></span></div>
          </div>
        </div>
      </div>
      <div class="modal-actions">
        <button id="practice-audio" class="subtle" aria-label="${say('聲音','Sound')}">
            <i data-icon="speaker"></i><span>${say('聲音','Sound')}</span>
        </button>
        <button id="practice-pause" class="outline">${say('暫停','Pause')}</button>
        <button id="practice-again" class="outline" hidden><i data-icon="reset"></i>${say('再看一次','Replay')}</button>
        <button id="practice-back" class="primary">${fromGuide ? say('返回圖解','Back to guide') : say('返回連拍設定','Back to setup')}</button>
        ${setupPair ? `<button id="practice-pair" class="primary" hidden>${say('連拍設定','Set up pair')}<i data-icon="arrow"></i></button>` : ''}
      </div>`,'selfie practice');
    const box=$('practice'), countdown=$('practice-count'), again=$('practice-again');
    const button=$('practice-audio'), tone=$('practice-tone'), pause=$('practice-pause');
    const pair=$('practice-pair'), returnButton=$('practice-back');
    // The standalone guide starts silently. Preserve an explicit sound choice
    // but leave the usual two-beep cue enabled for a first real capture.
    const signals=new Signals(button,sound ?? false,voice);
    const modal=$('modal');
    let timer, stopped=false, paused=false, secondNow=0;
    const tones=[say('倒數 · 每秒一聲','Countdown · 1 beep/s'),
        say('轉身 · 快速兩聲','Turn · 2 quick beeps'),
        say('倒數 · 每秒一聲','Countdown · 1 beep/s'),
        say('完成 · 一聲長音','Done · 1 long beep')];
    const describe=()=>{
        tone.textContent=paused ? say('已暫停','Paused') : button.disabled ? t('audioUnavailable')
            : signals.enabled ? tones[box.dataset.phase] : say('聲音已關閉','Sound off');
    };
    signals.onchange=enabled=>{ sound=enabled; describe(); };
    function show(index) {
        const phase=phases[index];
        box.dataset.phase=String(index);
        if (pair) {
            const done=index===3;
            button.hidden=done;
            pair.hidden=!done;
            returnButton.className=done?'outline':'primary';
        }
        box.querySelectorAll('li').forEach((step,i)=>{
            if (i===index) step.setAttribute('aria-current','step');
            else step.removeAttribute('aria-current');
        });
        const photos=box.querySelectorAll('.practice-art img');
        photos[0].hidden=index!==0;
        photos[1].hidden=index===0;
        box.querySelector('h3').textContent=phase.title;
        box.querySelector('[role=status] p').textContent=phase.cue;
        describe();
    }
    function tick(second) {
        if (stopped || paused || !modal.open || box!==$('practice')) return;
        secondNow=second;
        const count=second>=2 && second<5 ? 5-second : second>=9 && second<12 ? 12-second : 0;
        countdown.hidden=!count;
        countdown.textContent=count || '';
        if (count) signals.play();
        if (second===0) {
            show(0);
            pause.hidden=false;
            again.hidden=true;
            signals.start();
            if (signals.enabled) signals.guide.announce(t('faceCue'));
        } else if (second===5) {
            show(1);
            signals.play('turn');
            if (signals.enabled) signals.guide.announce(t('turnCue'));
        } else if (second===8) {
            show(2);
        } else if (second===12) {
            const focusReplay=document.activeElement===pause || (pair && document.activeElement===button);
            show(3);
            signals.guide.stop();
            signals.play('done');
            again.hidden=false;
            if (focusReplay) again.focus({preventScroll:true});
            pause.hidden=true;
            return;
        }
        timer=setTimeout(()=>tick(second+1),1000);
    }
    function stop() {
        if (stopped) return;
        stopped=true;
        clearTimeout(timer);
        signals.close();
        modal.removeEventListener('close',stop);
        document.removeEventListener('visibilitychange',hidden);
    }
    function leave() {
        stop();
        if (modal.open) back(sound);
    }
    function hidden() { if (document.hidden) leave(); }
    modal.addEventListener('close',stop);
    document.addEventListener('visibilitychange',hidden);
    pause.onclick=()=>{
        paused=!paused;
        pause.textContent=paused ? say('繼續','Resume') : say('暫停','Pause');
        describe();
        // Keep the footprints and the spoken countdown at the same step.
        const feet=box.querySelector('.turn-feet');
        for (const motion of feet.getAnimations?.() || []) {
            if (paused) motion.pause();
            else motion.play();
        }
        if (paused) {
            clearTimeout(timer);
            signals.guide.stop();
        } else timer=setTimeout(()=>tick(secondNow+1),1000);
    };
    again.onclick=()=>{ returnButton.focus({preventScroll:true}); tick(0); };
    if (pair) pair.onclick=()=>{ stop(); setupPair(sound); };
    returnButton.onclick=leave;
    returnButton.focus({preventScroll:true});
    body.scrollTop=0;
    tick(0);
}
