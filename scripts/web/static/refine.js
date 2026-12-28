
'use strict';

// The original and trial contain mesh exports only. Never retain a photo object here.
class SideRefinement {
  constructor(){
    this.panel=document.getElementById('side-refine');
    this.button=document.getElementById('refine-action');
    this.summary=document.getElementById('refine-summary');
    this.badge=document.getElementById('refine-badge');
    this.version=document.getElementById('download-version');
    this.pair=document.getElementById('refine-pair');
    this.rows=this.panel.querySelectorAll('.refine-row');
    this.clear();
  }
  clear(){
    this.original=this.refined=null;
    this.panel.hidden=this.pair.hidden=true;
    this.summary.textContent='';
    this.button.textContent='試算側面細修';
    this.button.hidden=false;
    this.badge.textContent='研究試算';
    for(const row of this.rows){
      row.querySelector('output').textContent='';
      row.querySelector('b').style.removeProperty('width');
      row.classList.remove('active');
    }
  }
  offer(out){
    this.clear();
    if(out.can_refine)this.original=out;
  }
  accept(out){
    const study=out.data.diagnostics.side_refinement;
    if(!this.original || !study?.applied){
      this.button.hidden=true;
      this.summary.textContent=study?.message||'細修未通過檢查，已保留原模型。';
      return false;
    }
    this.refined=out;
    return true;
  }
  other(out){
    return this.refined && (out===this.refined?this.original:this.refined);
  }
  display(out){
    if(!this.original)return;
    const active=out===this.refined;
    this.panel.hidden=false;
    if(!this.refined){
      this.summary.textContent='依側面剪影微調腹背曲線，保留 19 項尺寸。固定高度的周長與深度可能改變。近拍時建議先退到 3–4 m 重拍。';
      return;
    }
    this.button.textContent=active?'切回原模型':'查看細修版';
    this.badge.textContent=active?'細修版':'原模型';
    this.version.textContent=active?' · 側面細修版':' · 原模型';
    const study=this.refined.data.diagnostics.side_refinement;
    const diff=study.midpoint_residual_mm;
    this.rows.forEach((row,i)=>{
      row.classList.toggle('active',i===Number(active));
      row.querySelector('output').textContent=diff[i].toFixed(2)+' mm';
      row.querySelector('b').style.width=100*diff[i]/Math.max(.01,...diff)+'%';
    });
    this.pair.hidden=false;
    this.summary.textContent='下載使用目前的'+language.source(this.badge)+'。兩版在 '+study.ruler_levels+
      ' 個相同高度的周長最多相差 '+study.max_ruler_change_mm.toFixed(1)+' mm。曲線較貼合，實際深度和周長仍可能偏差更大。';
  }
  // Preserve the comparison view when switching meshes. A custom ruler
  // can only be reused if the identical ground height is still in range.
  snapshot(view){
    return {site:view.site,zoom:view.zoom,original:view.original,height:view.slice?.height_cm};
  }
  restore(state,view,viewer){
    let {site,zoom,original,height}=state;
    if(site==='slice'){
      if(Number.isFinite(height) && height>=Number(viewer.slider.min) && height<=Number(viewer.slider.max)){
        viewer.slider.value=String(height);
        viewer.slider.oninput();
        view.slice=viewer.slice;
      }else{
        site=null;
        this.summary.textContent+=' 原皮尺高度已超出目前模型可量範圍。';
      }
    }
    Object.assign(view,{site,zoom,original});
    view.draw();
    this.panel.scrollIntoView({block:'nearest'});
  }
}
