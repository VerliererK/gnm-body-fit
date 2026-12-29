import { $, say, t } from './language.mjs';
import { message, panel, viewIssues } from './guide.mjs';

function focusFor(issue) {
    if (['arms','raised','side_gap','side_pose'].includes(issue)) return 'torso';
    if (['feet','alignment','stance'].includes(issue)) return 'feet';
    return 'all';
}

function details(view) {
    const side=view==='side';
    return {
        all:{
            label:say('全身','Full body'),
            cue:side
                ? say('肩膀和髖部一起轉滿 90°，看向身體前方。','Turn shoulders and hips 90° together. Look straight ahead.')
                : say('面向鏡頭，肩膀放鬆，左右平均站穩。','Face the camera. Relax the shoulders and balance your weight.'),
            check:say('核對原圖，頭頂和腳底都要留白。','Check the original for space above your head and below your feet.'),
            from:-.06,to:1.06,width:.77,
        },
        torso:side ? {
            label:say('肩髖','Torso'),
            cue:say('肩膀和髖部朝同個方向，手自然垂在大腿旁。','Keep shoulders and hips facing the same way. Rest hands by the thighs.'),
            check:say('臉跟著身體轉，別回頭看鏡頭。','Turn your head with your body. Avoid looking back at the camera.'),
            from:.02,to:.63,width:.32,
        } : {
            label:say('手臂與腰','Arms & waist'),
            cue:say('手臂和腰之間應能看見背景。','Look for a gap on each side between your arms and waist.'),
            check:say('雙臂向外約 25–35°，兩手等高，手掌低於腰線。','Hold both arms 25–35° out, hands level and below your waist.'),
            from:.115,to:.625,width:.72,
        },
        feet:side ? {
            label:say('雙腳','Feet'),
            cue:say('腳尖朝同一方向，兩個腳跟在畫面上重疊。','Point both feet the same way. Heels should overlap on screen.'),
            check:say('停下腳步，兩腳踩穩。需要重拍時請原地轉身。','Stand still with both heels down. Turn in place for a retake.'),
            from:.69,to:1.04,width:.27,
        } : {
            label:say('雙腳','Feet'),
            cue:say('雙腳約髖寬，小腿之間留出空隙。','Stand hip-width apart with space between your lower legs.'),
            check:say('腳尖朝前，雙腳都踩地，膝蓋自然放鬆。','Face toes forward, keep both heels down and relax the knees.'),
            from:.64,to:1.04,width:.36,
        },
    };
}

// Both panels use a common scale per unit of visible height. Widen the
// crop when necessary so a raised arm or a staggered foot never disappears.
// Sample only the cleaned mask used for fitting, without drawing the photo.
function comparison(entry,view,region,reference,target,example) {
    const {width,height}=entry.canvas, p=entry.profile;
    const {from,to}=region;
    const top=Math.max(0,Math.floor(p.top+from*p.height_px));
    const bottom=Math.min(height,Math.ceil(p.top+to*p.height_px));
    let left=width, right=0;
    for (let y=top;y<bottom;y++) {
        const row=y*width;
        for (let x=0;x<left;x++) if (p.mask[row+x]) { left=x; break; }
        for (let x=width-1;x>=right;x--) if (p.mask[row+x]) { right=x+1; break; }
    }
    const span=Math.max(region.width,2*Math.max(p.left-left,right-p.left)/p.height_px+.075);
    const size=440, scale=Math.min(size/span,size/(to-from));
    const centre=(from+to)/2;
    const ctx=target.getContext('2d');
    const image=ctx.createImageData(size,size);
    for (let y=0;y<size;y++) {
        const f=centre+(y+.5-size/2)/scale;
        if (f<from || f>to) continue;
        const row=Math.floor(p.top+f*p.height_px);
        if (row<0 || row>=height) continue;
        for (let x=0;x<size;x++) {
            const col=Math.floor(p.left+(x+.5-size/2)*p.height_px/scale);
            if (col<0 || col>=width || !p.mask[row*width+col]) continue;
            const j=4*(y*size+x);
            image.data[j]=25;
            image.data[j+1]=92;
            image.data[j+2]=81;
            image.data[j+3]=255;
        }
    }
    ctx.putImageData(image,0,0);
    const demo=example.getContext('2d');
    demo.clearRect(0,0,size,size);
    demo.save();
    demo.translate(size/2,size/2);
    demo.beginPath();
    demo.rect(-size/2,-(to-from)*scale/2,size,(to-from)*scale);
    demo.clip();
    // The standing artwork spans y=27…324 in its 256 × 352 viewBox.
    const factor=scale/297;
    demo.scale(view==='side' && p.facing<0 ? -factor : factor,factor);
    demo.drawImage(reference,-128,-27-centre*297,256,352);
    demo.restore();
}

export function checkPose(view,entry,{pair,reference,edit,retake,choose,guide,back}) {
    const choices=details(view);
    const issues=viewIssues(view,entry.profile);
    const extra = view==='side' ? ['alignment'] : ['arms','raised'];
    for (const key of extra) if (pair.flags?.includes(key) && !issues.includes(key)) issues.push(key);
    const focus=focusFor(issues[0]);
    const body=panel(t(view+'Title')+' · '+t('poseCheck'),`
      <div class="pose-parts">
        ${Object.entries(choices).map(([key,item])=>`<button class="subtle" data-part="${key}">${item.label}</button>`).join('')}
      </div>
      <div class="pose-check-grid">
        <figure><canvas id="pose-mask" width="440" height="440"></canvas><figcaption>${say('這張剪影','This silhouette')}</figcaption></figure>
        <figure><canvas id="pose-sample" width="440" height="440"></canvas><figcaption>${say('示範姿勢','Example pose')}</figcaption></figure>
      </div>
      <div class="pose-summary">
        <div role="status">
          <h3 id="pose-action"></h3>
          <p id="pose-detail"></p>
          <p class="notice" id="pose-warning" hidden></p>
        </div>
        <p class="hint">${say('剪影已縮放。請看站姿，體型不必相同。','Scaled for pose comparison. Body shapes can differ.')}</p>
        <button class="link" id="pose-help">${t('guide')}<i data-icon="right"></i></button>
      </div>
      <div class="modal-actions">
        ${back ? `<button id="pose-back" class="outline">${t('back')}</button>
            <button class="primary" data-close>${say('回到結果','Back to results')}</button>`
        : `<button id="pose-edit" class="outline"><i data-icon="brush"></i>${t('edit')}</button>
            <button id="pose-retake" class="primary"><i data-icon="${retake?'camera':'photo'}"></i>${retake
                ? say('重拍'+t(view)+'照','Retake '+t(view).toLowerCase()) : t('album')}</button>`}
      </div>`,'pose-check');
    const mask=$('pose-mask'), demo=$('pose-sample');
    const modal=$('modal');
    const tabs=body.querySelectorAll('[data-part]');
    let selected=focus;
    function render() {
        if ($('pose-mask')!==mask) return;
        const region=choices[selected];
        for (const tab of tabs) tab.setAttribute('aria-pressed',String(tab.dataset.part===selected));
        const issue=issues.find(item=>focusFor(item)===selected);
        $('pose-action').textContent=region.cue;
        $('pose-detail').hidden=!!issue;
        $('pose-detail').textContent=region.check;
        $('pose-warning').hidden=!issue;
        $('pose-warning').textContent=issue ? message(issue) : '';
        mask.setAttribute('aria-label',say('這張剪影','This silhouette')+' · '+region.label);
        demo.setAttribute('aria-label',say('示範姿勢','Example pose')+' · '+region.label);
        if (reference.complete && reference.naturalWidth)
            comparison(entry,view,region,reference,mask,demo);
    }
    function clear() {
        mask.width=mask.height=demo.width=demo.height=1;
        reference.removeEventListener('load',render);
        modal.removeEventListener('close',clear);
    }
    for (const tab of tabs) tab.onclick=()=>{
        selected=tab.dataset.part;
        render();
    };
    for (const [key,action] of Object.entries({edit,retake:retake || choose,help:guide,back})) {
        const button=$('pose-'+key);
        if (button) button.onclick=()=>{ clear(); action(view); };
    }
    modal.addEventListener('close',clear,{once:true});
    reference.addEventListener('load',render,{once:true});
    render();
}
