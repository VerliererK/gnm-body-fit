import { $, say, t } from './language.mjs';
import { message, panel } from './guide.mjs';
import { profile } from './jobs.mjs';

function matteLayer(data, width, height) {
    const layer = document.createElement('canvas');
    layer.width = width;
    layer.height = height;
    const ctx = layer.getContext('2d', { willReadFrequently: true });
    const image = ctx.createImageData(width, height);
    for (let i = 0; i < data.length; i++) {
        image.data[4*i] = 15;
        image.data[4*i+1] = 99;
        image.data[4*i+2] = 81;
        image.data[4*i+3] = data[i] ? 255 : 0;
    }
    ctx.putImageData(image, 0, 0);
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
    ctx.drawImage(matteLayer(p.mask, w, h), -sx, -sy);
}

export function edit(view, entry, apply) {
    const { canvas, mask } = entry;
    const { width: w, height: h } = canvas;
    const body = panel(t(view+'Title') + ' · ' + t('edit'), `
      <p class="hint">${say('綠色是要保留的部分。對照頭髮、手臂與腰間的空隙、兩腳和腳底。', 'Green is kept. Check hair, spaces around the waist, legs and soles against the photo.')}</p>
      <div class="edit-preview"><canvas id="painting" aria-label="${t('edit')}"></canvas></div>
      <div class="toolbar">
        <button class="subtle" data-mode="see">${say('對照','Compare')}</button>
        <button class="subtle" data-mode="mask">${say('剪影','Mask')}</button>
        <button class="subtle" data-mode="original">${say('原圖','Original')}</button>
        <button class="text" id="zoom" aria-pressed="false" aria-label="${t('zoomMore')}"><i data-icon="expand"></i>2×</button>
      </div>
      <div class="toolbar">
        <button class="subtle" data-tool="pan">${say('移動','Move')}</button>
        <button class="subtle" data-tool="add"><i data-icon="plus"></i>${say('補回','Add')}</button>
        <button class="subtle" data-tool="erase"><i data-icon="minus"></i>${say('擦除','Erase')}</button>
        <button class="text" id="undo" disabled><i data-icon="reset"></i>${say('復原','Undo')}</button>
      </div>
      <label class="brush-row">${say('筆刷大小','Brush size')}<input type="range" id="brush" min="1" max="80" value="18"></label>
      <p id="edit-error" class="error" role="alert"></p>
      <div class="modal-actions">
        <button class="outline" id="original-mask">${say('還原剪影','Restore mask')}</button>
        <button class="primary" id="done-mask">${say('套用剪影','Use this mask')}</button>
      </div>`, 'editing');
    const layer = matteLayer(mask,w,h);
    const brush = layer.getContext('2d');
    const target = $('painting');
    const viewport = target.parentElement;
    target.width = w;
    target.height = h;
    const ctx = target.getContext('2d');
    const history = [];
    let mode = 'see', tool = 'pan', start, zoom = 1, busy = false, dirty = false;
    const redraw = () => {
        ctx.globalAlpha = 1;
        ctx.fillStyle = '#f4f6ef';
        ctx.fillRect(0,0,w,h);
        if (mode !== 'mask') ctx.drawImage(canvas,0,0);
        if (mode !== 'original') {
            if (mode === 'see') ctx.globalAlpha = 0.55;
            ctx.drawImage(layer,0,0);
        }
    };
    const choose = (newMode, newTool) => {
        mode = newMode;
        tool = newTool;
        for (const el of body.querySelectorAll('[data-mode],[data-tool]'))
            el.setAttribute('aria-pressed', String(el.dataset.mode === mode || el.dataset.tool === tool));
        target.classList.toggle('paint', tool !== 'pan');
        redraw();
    };
    const resize = () => {
        const scale = zoom * Math.min(viewport.clientWidth / w, viewport.clientHeight / h);
        target.style.width = Math.round(w * scale) + 'px';
        target.style.height = Math.round(h * scale) + 'px';
    };
    const observer = new ResizeObserver(resize);
    observer.observe(viewport);
    $('modal').addEventListener('close', () => observer.disconnect(), {once:true});
    for (const el of body.querySelectorAll('[data-mode]'))
        el.onclick = () => choose(el.dataset.mode,'pan');
    for (const el of body.querySelectorAll('[data-tool]'))
        el.onclick = () => choose(mode === 'original' ? 'see' : mode,el.dataset.tool);
    $('zoom').onclick = () => {
        zoom = zoom === 1 ? 2 : 1;
        resize();
        viewport.scrollLeft = Math.max(0,(viewport.scrollWidth-viewport.clientWidth)/2);
        viewport.scrollTop = Math.max(0,(viewport.scrollHeight-viewport.clientHeight)/2);
        $('zoom').setAttribute('aria-pressed',String(zoom !== 1));
    };
    const pixels = () => {
        const rgba = brush.getImageData(0,0,w,h).data;
        const out = new Uint8Array(w*h);
        for (let i = 0; i < out.length; i++) out[i] = Number(rgba[4*i+3] >= 128);
        return out;
    };
    const snapshot = () => {
        if (history.length >= 12) history.shift();
        history.push(pixels());
        $('undo').disabled = false;
    };
    const restore = data => {
        brush.globalCompositeOperation = 'source-over';
        brush.clearRect(0,0,w,h);
        brush.drawImage(matteLayer(data,w,h),0,0);
        choose('see', tool);
    };
    $('undo').onclick = () => {
        if (history.length) restore(history.pop());
        $('undo').disabled = history.length === 0;
        dirty = true;
    };
    $('original-mask').onclick = () => {
        snapshot();
        restore(entry.original);
        dirty = !!entry.edited;
    };
    const coords = event => {
        const rect = target.getBoundingClientRect();
        return [(event.clientX - rect.left)*w/rect.width,(event.clientY - rect.top)*h/rect.height];
    };
    function draw(event) {
        if (!start || event.pointerId !== start.id || busy) return;
        if (tool === 'pan') {
            viewport.scrollLeft = start.left + start.x - event.clientX;
            viewport.scrollTop = start.top + start.y - event.clientY;
            return;
        }
        const [x,y] = coords(event);
        brush.globalCompositeOperation = tool === 'erase' ? 'destination-out' : 'source-over';
        brush.lineWidth = Math.max(1, $('brush').valueAsNumber * Math.max(w,h) / 1000);
        brush.strokeStyle = '#0f6351';
        brush.lineCap = 'round';
        brush.beginPath();
        brush.moveTo(start.x,start.y);
        brush.lineTo(x,y);
        brush.stroke();
        start.x = x;
        start.y = y;
        dirty = true;
        redraw();
    }
    target.onpointerdown = event => {
        if (!event.isPrimary || busy) return;
        target.setPointerCapture(event.pointerId);
        if (tool !== 'pan') snapshot();
        const [x,y] = tool === 'pan' ? [event.clientX,event.clientY] : coords(event);
        start = { id:event.pointerId,x,y,left:viewport.scrollLeft,top:viewport.scrollTop };
        draw(event);
    };
    target.onpointermove = draw;
    target.onlostpointercapture = () => { start = null; };
    $('done-mask').onclick = async () => {
        if (busy) return;
        if (!dirty && entry.profile) {
            $('modal').close();
            return;
        }
        busy = true;
        $('done-mask').disabled = true;
        try {
            const updated = { ...entry, mask:pixels(), edited:true };
            updated.profile = await profile(view,updated);
            if (!$('modal').open || $('painting') !== target) return;
            $('modal').close();
            await apply(updated);
        } catch (err) {
            if ($('painting') === target) {
                $('edit-error').textContent = message(err.code);
                $('done-mask').disabled = false;
            }
        } finally { busy = false; }
    };
    resize();
    choose('see', 'pan');
}
