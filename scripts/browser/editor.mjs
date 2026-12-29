import { $, say, t } from './language.mjs';
import { message, panel } from './guide.mjs';
import { profile } from './jobs.mjs';
import { MaskHistory, identical } from './mask.mjs';
import { paintView } from './paint-view.mjs';

function renderRegion(layer,pixel,{left=0,top=0,width=layer.width,height=layer.height}={}) {
    const ctx=layer.getContext('2d');
    const image=ctx.createImageData(width,height);
    for (let y=0,offset=0;y<height;y++) {
        const row=(top+y)*layer.width+left;
        for (let x=0;x<width;x++) {
            image.data[offset++]=15;
            image.data[offset++]=99;
            image.data[offset++]=81;
            image.data[offset++]=pixel(row+x) ? 255 : 0;
        }
    }
    ctx.putImageData(image,left,top);
}

function matteLayer(data,width,height) {
    const layer=document.createElement('canvas');
    layer.width=width;
    layer.height=height;
    renderRegion(layer,i=>data[i]);
    return layer;
}

export function thumbnail(target, entry) {
    const { canvas, profile: p, source } = entry;
    const w = canvas.width, h = canvas.height;
    // Match the area of the person in both cards without modifying either mask.
    const scale = p.height_px / 288;
    const sx = p.left - 128 * scale, sy = p.top - 32 * scale;
    target.width = 512;
    target.height = 704;
    const ctx = target.getContext('2d');
    ctx.scale(2 / scale, 2 / scale);
    if (source === 'ppmattingv2' || source === 'alpha') {
        ctx.globalAlpha = 0.94;
        ctx.drawImage(canvas, -sx, -sy);
        ctx.globalAlpha = 0.26;
    }
    const layer = matteLayer(p.mask,w,h);
    ctx.drawImage(layer,-sx,-sy);
    layer.width = layer.height = 1;
}

export function edit(view, entry, apply) {
    const { canvas, mask, original }=entry;
    const { width:w, height:h }=canvas;
    const undo=say('復原','Undo'), redo=say('重做','Redo');
    const fit=say('顯示全圖','Fit image');
    const body=panel(t(view+'Title')+' · '+t('edit'),`
      <p class="hint" id="mask-guidance">${say('綠色是保留的部分。雙指縮放，對照原圖檢查頭頂、腰側空隙和腳底。','Green is kept. Pinch to check the head, waist gaps and soles against the photo.')}</p>
      <div class="edit-preview" tabindex="0" role="group" aria-label="${t('edit')}" aria-describedby="mask-guidance">
        <canvas id="painting"></canvas>
        <canvas id="loupe" width="200" height="200" aria-hidden="true" hidden></canvas>
      </div>
      <div class="edit-controls">
        <div class="toolbar view-row">
          <button class="subtle" data-mode="see">${say('對照','Compare')}</button>
          <button class="subtle" data-mode="mask">${say('剪影','Mask')}</button>
          <button class="subtle" data-mode="original">${say('原圖','Original')}</button>
        </div>
        <div class="toolbar zoom-row">
          <button class="text" id="unzoom" data-label="zoomLess"><i data-icon="minus"></i></button>
          <button class="text" id="zoom-fit" aria-label="${fit}" title="${fit}">1×</button>
          <button class="text" id="zoom" data-label="zoomMore"><i data-icon="plus"></i></button>
          <button class="text" id="undo" aria-label="${undo}" title="${undo}" disabled><i data-icon="undo"></i>${undo}</button>
          <button class="text" id="redo" aria-label="${redo}" title="${redo}" disabled><i data-icon="redo"></i>${redo}</button>
        </div>
        <div class="toolbar brush-tools">
          <button class="subtle" data-tool="pan"><i data-icon="expand"></i>${say('移動','Move')}</button>
          <button class="subtle" data-tool="add"><i data-icon="plus"></i>${say('補回','Add')}</button>
          <button class="subtle" data-tool="erase"><i data-icon="minus"></i>${say('擦除','Erase')}</button>
        </div>
        <label class="brush-row">${say('筆刷大小','Brush size')}<input type="range" id="brush" min="1" max="80" value="18"><output for="brush" id="brush-size"></output></label>
        <p id="edit-error" class="error" role="alert"></p>
        <div class="modal-actions">
          <button class="outline" id="original-mask">${say('還原剪影','Restore mask')}</button>
          <button class="primary" id="done-mask">${say('套用剪影','Use this mask')}</button>
        </div>
      </div>`,'editing');
    const history=new MaskHistory(mask,w,h);
    const layer=matteLayer(mask,w,h);
    const target=$('painting'), done=$('done-mask');
    target.width=w;
    target.height=h;
    const ctx=target.getContext('2d');
    let mode='see', tool='pan', busy=false;
    function redraw(area) {
        ctx.save();
        if (area) {
            ctx.beginPath();
            ctx.rect(area.left,area.top,area.width,area.height);
            ctx.clip();
        }
        ctx.fillStyle='#f4f6ef';
        ctx.fillRect(0,0,w,h);
        if (mode!=='mask') ctx.drawImage(canvas,0,0);
        if (mode!=='original') {
            if (mode==='see') ctx.globalAlpha=0.55;
            ctx.drawImage(layer,0,0);
        }
        ctx.restore();
    }
    const choose = (newMode,newTool) => {
        if (busy || viewport.active) return;
        mode=newMode;
        tool=newTool;
        for (const el of body.querySelectorAll('[data-mode],[data-tool]'))
            el.setAttribute('aria-pressed',String(el.dataset.mode===mode || el.dataset.tool===tool));
        target.parentElement.classList.toggle('paint',tool!=='pan');
        redraw();
    };
    const refresh = () => {
        $('undo').disabled=!history.canUndo;
        $('redo').disabled=!history.canRedo;
        $('edit-error').textContent='';
    };
    const diameter=()=>Math.max(1,Math.round($('brush').valueAsNumber*Math.max(w,h)/1000));
    $('brush').oninput=()=>{
        const text=diameter()+' px';
        $('brush-size').textContent=text;
        $('brush').setAttribute('aria-valuetext',text);
    };
    $('brush').oninput();
    const pixel=i=>history.pixel(i);
    const viewport=paintView(target,{
        zoomIn:$('zoom'), zoomOut:$('unzoom'), reset:$('zoom-fit'), loupe:$('loupe'),
        locked:()=>busy, canPaint:()=>tool!=='pan',
        draw(from,to) {
            const size=diameter();
            const area=history.draw(from,to,size,tool==='add');
            if (area) {
                renderRegion(layer,pixel,area);
                redraw(area);
            }
            return size;
        },
        finish(commit) {
            history.finish(commit);
            if (!commit) {
                renderRegion(layer,pixel);
                redraw();
            }
            refresh();
        },
    });
    for (const el of body.querySelectorAll('[data-mode]'))
        el.onclick=()=>choose(el.dataset.mode,el.dataset.mode==='original' ? 'pan' : tool);
    for (const el of body.querySelectorAll('[data-tool]'))
        el.onclick=()=>choose(mode==='original' && el.dataset.tool!=='pan' ? 'see' : mode,el.dataset.tool);
    const change=action=>{
        if (busy || viewport.active) return;
        action();
        renderRegion(layer,pixel);
        choose(mode==='original'?'see':mode,tool);
        refresh();
    };
    $('undo').onclick=()=>change(()=>history.undo());
    $('redo').onclick=()=>change(()=>history.redo());
    $('original-mask').onclick=()=>change(()=>history.replace(original));
    function keyboard(event) {
        if (!modal.open || $('painting')!==target || (!event.ctrlKey && !event.metaKey)) return;
        const key=event.key.toLowerCase();
        if (key!=='z' && key!=='y') return;
        event.preventDefault();
        $(key==='y' || event.shiftKey ? 'redo' : 'undo').click();
    }
    document.addEventListener('keydown',keyboard);
    const modal=$('modal');
    modal.addEventListener('close',()=>{
        document.removeEventListener('keydown',keyboard);
        viewport.dispose();
        layer.width=layer.height=target.width=target.height=1;
    },{once:true});
    done.onclick=async()=>{
        if (busy || viewport.active) return;
        const pixels=history.pixels();
        if (identical(mask,pixels) && entry.profile) {
            modal.close();
            return;
        }
        busy=done.disabled=true;
        try {
            const edited=!identical(original,pixels);
            const updated={...entry,mask:edited?pixels:original,edited};
            updated.profile=await profile(view,updated);
            if (!modal.open || $('painting')!==target) return;
            modal.close();
            await apply(updated);
        } catch (error) {
            if ($('painting')===target) {
                $('edit-error').textContent=message(error.code);
                done.disabled=false;
            }
        } finally { busy=false; }
    };
    choose('see','pan');
}
