// Read-only comparison of the fitted torso against each confirmed mask.
// The optional original uses the decoded in-memory image. Nothing is exported.
import { $, say, t } from './language.mjs';
import { level } from './export.mjs';
import { projectTape } from './mesh.mjs';

export const sites = ['chest','waist','natural_waist','hip'];
const hasPhoto = v => v.source==='ppmattingv2' || v.source==='alpha';

function silhouette(entry) {
    const {width,height} = entry.canvas;
    const layer = document.createElement('canvas');
    layer.width=width;
    layer.height=height;
    const ctx = layer.getContext('2d');
    const pixels = ctx.createImageData(width,height);
    const mask = entry.profile.mask;
    // Use the same largest component as the fit, including edits.
    for (let i=0;i<mask.length;i++) {
        if (!mask[i]) continue;
        const j=4*i;
        pixels.data[j]=170;
        pixels.data[j+1]=193;
        pixels.data[j+2]=193;
        pixels.data[j+3]=255;
    }
    ctx.putImageData(pixels,0,0);
    return layer;
}

function line(ctx,points,colour,width,dashed,zoom) {
    ctx.strokeStyle=colour;
    ctx.lineWidth=width/zoom;
    ctx.setLineDash(dashed ? [8/zoom,7/zoom] : []);
    ctx.beginPath();
    for (const [x,y] of points) ctx.lineTo(x,y);
    ctx.stroke();
}

export class Overlay {
    constructor(fit,inputs) {
        this.fit=fit;
        this.sources=[inputs.front,inputs.side];
        this.masks=[];
        this.original=false;
        this.zoom=false;
        $('overlay-photo').hidden=!this.sources.some(hasPhoto);
        $('overlay-photo').onclick=()=>{
            this.original=!this.original;
            this.draw();
        };
        $('overlay-zoom').onclick=()=>{
            this.zoom=!this.zoom;
            this.draw();
        };
    }
    close() {
        this.original=false;
        $('overlay').hidden=true;
        $('comparison').width=$('comparison').height=1;
        $('overlay-reading').textContent='';
        for (const mask of this.masks) if (mask) mask.width=mask.height=1;
        this.masks=[];
    }
    dispose() {
        this.close();
        $('overlay-zoom').onclick=$('overlay-photo').onclick=null;
        this.fit=this.sources=this.slice=null;
    }
    show(key,slice) {
        this.key=key;
        this.slice=slice;
        $('overlay').hidden=false;
        this.draw();
    }
    draw() {
        const {fit,key,slice}=this;
        const {views,width,height}=fit.projection;
        const panel=width/2;
        const canvas=$('comparison');
        const ratio=2;
        if (canvas.width!==ratio*width || canvas.height!==ratio*height) {
            canvas.width=ratio*width;
            canvas.height=ratio*height;
        }
        const ctx=canvas.getContext('2d',{alpha:false});
        ctx.setTransform(ratio,0,0,ratio,0,0);
        ctx.fillStyle='#f0f5f1';
        ctx.fillRect(0,0,width,height);
        ctx.lineJoin=ctx.lineCap='round';
        const custom=key==='slice' && slice;
        const tapes=views.map(view=>custom
            ? projectTape(slice.path_xz_m.map(([x,z])=>[x,slice.height_cm/100,z]),view.camera)
            : view.lines[key]);
        const points=tapes.flatMap((tape,i)=>tape.near.concat(tape.far)
            .map(([x,y])=>[Math.abs(x-(i+0.5)*panel), y]));
        const extent=Math.max(...points.map(p=>p[0]));
        const zoom=this.zoom ? Math.max(1,Math.min(2.35,panel*.41/extent)) : 1;
        const ys=points.map(p=>p[1]);
        const mid=this.zoom ? (Math.min(...ys)+Math.max(...ys))*.5 : height*.5;

        views.forEach((view,i)=>{
            const centre=(i+.5)*panel;
            const source=this.sources[i];
            const image=this.original && hasPhoto(source) ? source.canvas :
                (this.masks[i] ??= silhouette(source));
            ctx.save();
            ctx.beginPath();
            ctx.rect(i*panel+2,0,panel-4,height);
            ctx.clip();
            ctx.translate(centre,height/2);
            ctx.scale(zoom,zoom);
            ctx.translate(-centre,-mid);
            ctx.drawImage(image,...view.image_rect);
            for (const edge of view.boundary) {
                line(ctx,edge,'#fffffff0',8,false,zoom);
                line(ctx,edge,'#007862',4.5,false,zoom);
            }
            const tape=tapes[i];
            line(ctx,tape.far,'#fff4db',6,true,zoom);
            line(ctx,tape.far,'#b04c12',3,true,zoom);
            line(ctx,tape.near,'#fff6e5',10,false,zoom);
            line(ctx,tape.near,'#ce570b',6,false,zoom);
            ctx.restore();
        });

        const label=custom ? t('ruler') : t(key);
        const girth=custom ? slice.girth_cm : fit.values[key]*100;
        const elevation=custom ? slice.height_cm : level(fit.paths[key]);
        $('overlay-reading').textContent=label+' '+girth.toFixed(1)+' cm · '+t('floor')+' '+elevation.toFixed(1)+' cm';
        $('overlay-photo').textContent=this.original ? say('改看剪影','Show masks') : say('對照原圖','Show photos');
        $('overlay-zoom').textContent=this.zoom ? say('顯示全身','Full length') : say('放大軀幹','Zoom torso');
        $('overlay-photo').setAttribute('aria-pressed',String(this.original));
        $('overlay-zoom').setAttribute('aria-pressed',String(this.zoom));
    }
}
