'use strict';
// Local, read-only inspection of the fitted tapes. No photo pixels go into
// an export or the optional retake reference.
class PhotoProjection {
  constructor({getFit,getPhoto,getSlice,decode,onSelect}) {
    this.getFit=getFit;
    this.getPhoto=getPhoto;
    this.getSlice=getSlice;
    this.decode=decode;
    this.stage=document.querySelector('#overlay .project-stage');
    this.canvas=document.getElementById('project-view');
    this.staticImage=this.stage.querySelector('img');
    this.error=document.getElementById('project-error');
    this.photo=document.getElementById('photo-layer');
    this.trunk=document.getElementById('trunk-layer');
    this.reading=document.getElementById('project-measurement');
    this.buttons=Array.from(document.querySelectorAll('#overlay [data-location]'));
    this.ticket=0;
    for(const button of this.buttons)button.onclick=()=>{
      this.site=this.site===button.dataset.location?null:button.dataset.location;
      this.draw();
    };
    this.trunk.onclick=()=>{this.zoom=!this.zoom;this.draw();};
    this.photo.onclick=()=>{this.original=!this.original;this.draw();};
    document.getElementById('project-model').onclick=()=>{if(this.site)onSelect(this.site);};
    this.clear();
  }

  clear() {
    ++this.ticket;
    this.original=this.zoom=false;
    this.site=null;
    this.slice=null;
    this.resetBitmap();
    this.controls();
  }

  resetBitmap() {
    this.canvas.width=this.canvas.height=1;
    this.canvas.hidden=true;
    this.staticImage.hidden=false;
    this.error.textContent='';
    this.error.hidden=true;
  }

  open(active) {
    this.clear();
    const fit=this.getFit();
    if(!fit)return;
    this.slice=this.getSlice();
    const sources=['front','side'].map(key=>this.getPhoto(key));
    this.photo.hidden=!sources.some(item=>item.hasImage);
    if(this.buttons.some(button=>button.dataset.location===active))this.site=active;
    this.draw();
  }

  // Project a custom mesh section with exactly the two camera transforms
  // returned for this fit. No additional image uploads or model requests.
  projectSlice(row,camera){
    const {axis,scale,centre,distance,height}=camera;
    const points=[],depth=[],xs=[];
    for(const [x,z] of row.path_xz_m){
      const d=axis===0?z:x, m=1/(1-d/distance);
      depth.push(d);
      let u=centre[0]+scale[0]*m*(axis===0?x:z);
      let v=centre[1]+scale[1]*m*(row.height_cm/100-height);
      // Choose the two surface tangencies before transforming the pixels,
      // as in gnm_projection.tape_arcs. A warp can move the extrema.
      xs.push(u);
      // Same mapping as gnm_perspective.Warp.panel, for a user-selected level.
      if(camera.warp){
        const w=camera.warp,q=w.gradient,h=1-(v-w.top)/w.stature;
        const den=1-q*(h-.5);
        u=w.centre+(u-w.centre)*(1-.25*q*q)/(w.cosine*den);
        v=w.top+w.stature*(1-h*(1-.5*q)/den);
      }
      points.push([u,v]);
    }
    const left=xs.indexOf(Math.min(...xs)),right=xs.indexOf(Math.max(...xs));
    const a=Math.min(left,right),b=Math.max(left,right);
    const first=points.slice(a,b+1),second=points.slice(b).concat(points.slice(0,a+1));
    const mean=values=>values.reduce((sum,v)=>sum+v,0)/values.length;
    return mean(depth.slice(a,b+1))>=mean(depth.slice(b).concat(depth.slice(0,a+1)))?
      {near:first,far:second}:{near:second,far:first};
  }

  controls() {
    const fit=this.getFit();
    this.photo.setAttribute('aria-pressed',this.original);
    this.photo.textContent=this.original?'返回剪影':'對照原圖';
    this.trunk.setAttribute('aria-pressed',this.zoom);
    this.trunk.textContent=this.zoom?'顯示全身':'放大軀幹';
    this.reading.parentNode.hidden=!this.site;
    this.reading.textContent='';
    for(const button of this.buttons){
      const active=button.dataset.location===this.site;
      if(button.dataset.location==='slice')button.hidden=!this.slice;
      button.setAttribute('aria-pressed',active);
      if(active && fit){
        const cm=this.site==='slice'?this.slice.girth_cm:fit.data.measurements_cm[this.site];
        const level=this.site==='slice'?this.slice.height_cm:fit.data.section_heights_cm[this.site];
        this.reading.textContent=language.source(button)+' '+cm.toFixed(1)+' cm　離地 '+level.toFixed(1)+' cm';
      }
    }
  }

  async draw() {
    const fit=this.getFit(),ticket=++this.ticket;
    this.resetBitmap();this.controls();
    if(!fit || !(this.site||this.original||this.zoom))return;
    const {width,height,views}=fit.projection;
    const sources=['front','side'].map(key=>this.getPhoto(key));
    let images;
    if(this.original){
      try{
        images=await Promise.all(sources.map(item=>item.hasImage?this.decode(item.src):null));
      }catch{
        if(ticket!==this.ticket)return;
        this.original=false;this.controls();
        this.error.textContent='瀏覽器無法讀取原圖，已改用剪影。';
        this.error.hidden=false;
      }
    }
    if(ticket!==this.ticket || fit!==this.getFit())return;
    // Always draw on a fresh bitmap. A new tab or a clear operation invalidates
    // even an in-progress decode of a large phone image.
    const ctx=this.canvas.getContext('2d');
    const ratio=2, panel=width/2;
    this.canvas.width=ratio*width;this.canvas.height=ratio*height;
    ctx.scale(ratio,ratio);
    ctx.fillStyle='#f3f6f6';ctx.fillRect(0,0,width,height);
    const lines=views.map(view=>this.site==='slice'?
      {...view.lines,slice:this.projectSlice(this.slice,view.camera)}:view.lines);
    const bounds=lines.flatMap((items,i)=>Object.values(items).flatMap(line=>
      line.near.concat(line.far).map(([x,y])=>[Math.abs(x-(i+.5)*panel),y])));
    const extent=Math.max(...bounds.map(v=>v[0]));
    const ys=bounds.map(v=>v[1]),low=Math.min(...ys),high=Math.max(...ys);
    const zoom=this.zoom?Math.max(1,Math.min(2.65,panel*.42/extent,(height-150)/(high-low))):1;
    const middle=this.zoom?(low+high)/2:height/2;
    const line=(points,colour,size,dashed=false)=>{
      ctx.strokeStyle=colour;
      ctx.lineWidth=size/zoom;
      ctx.setLineDash(dashed?[7/zoom,6/zoom]:[]);
      ctx.beginPath();
      for(const [x,y] of points)ctx.lineTo(x,y);
      ctx.stroke();
    };
    ctx.lineJoin=ctx.lineCap='round';
    views.forEach((view,i)=>{
      const centre=(i+.5)*panel;
      ctx.save();
      ctx.beginPath();ctx.rect(i*panel+2,0,panel-4,height);ctx.clip();
      ctx.translate(centre,height/2);ctx.scale(zoom,zoom);ctx.translate(-centre,-middle);
      // A mask is white foreground on black. Use the same neutral colours as
      // overlay.png, without ever persisting a copy of a user's photograph.
      if(images?.[i]){
        ctx.drawImage(images[i],...view.image_rect);
      }else{
        ctx.fillStyle='#b4c5cd';ctx.fillRect(...view.image_rect);
        const mask=sources[i].mask;
        const preview=document.createElement('canvas');
        preview.width=mask.width;preview.height=mask.height;
        const target=preview.getContext('2d');
        target.drawImage(mask,0,0);
        const pixels=target.getImageData(0,0,mask.width,mask.height);
        for(let j=0;j<pixels.data.length;j+=4){
          pixels.data[j+3]=255-pixels.data[j];
          pixels.data[j]=243;pixels.data[j+1]=246;pixels.data[j+2]=246;
        }
        target.putImageData(pixels,0,0);ctx.drawImage(preview,...view.image_rect);
        preview.width=preview.height=1;
      }
      for(const points of view.boundary){
        line(points,'#ffffffd9',6);
        line(points,'#007567',3.5);
      }
      if(this.site){
        const tape=lines[i][this.site];
        line(tape.far,'#ffefdb',5,true);line(tape.far,'#b64909',3,true);
        line(tape.near,'#fff8ea',8);line(tape.near,'#c24d08',5);
      }
      ctx.restore();
      ctx.fillStyle='#fffe';ctx.beginPath();
      ctx.roundRect(i*panel+11,11,70,34,10);ctx.fill();
      ctx.fillStyle='#1e424f';ctx.font='600 19px sans-serif';
      ctx.fillText(language.text(i?'側面':'正面'),i*panel+26,35);
    });
    this.staticImage.hidden=true;this.canvas.hidden=false;
  }
}
