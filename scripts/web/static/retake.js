'use strict';
// One opt-in in-memory reference. Keep exported results and opaque UI tokens,
// never retain the photo objects, file names, editor histories or preview URLs.
class CaptureComparison {
  constructor() {
    this.panel=document.getElementById('retake');
    this.pair=document.getElementById('retake-pair');
    this.images=this.panel.querySelectorAll('.retake-images>div');
    this.sites=this.panel.querySelectorAll('[data-retake]');
    this.offer=document.getElementById('retake-offer');
    this.status=document.getElementById('retake-status');
    this.explain=document.getElementById('retake-explain');
    this.context=document.getElementById('retake-context');
    this.before=null;
  }
  keep(output, photos) {
    const {zip,overlay,data,capture_score}=output;
    const tokens=['front','side'].map(key=>{
      const {capture,revision}=photos[key];
      return {capture,revision};
    });
    this.before={zip,overlay,data,capture_score,tokens};
  }
  cleanPair() {
    this.pair.hidden=true;
    document.getElementById('retake-details').open=false;
    for(const box of this.images){
      box.querySelector('img').removeAttribute('src');
      box.querySelector('p').textContent='';
    }
    for(const cell of this.pair.querySelectorAll('td'))cell.textContent='';
  }
  clear() {
    this.before=null;
    this.panel.hidden=true;
    this.status.textContent=this.explain.textContent=this.context.textContent='';
    this.cleanPair();
  }
  update(output,photos,sample,busy) {
    if(sample && this.before)this.clear();
    if(output && this.before){
      const {height_cm,weight_kg}=this.before.data.inputs;
      const inputs=output.data.inputs;
      if(inputs.height_cm!==height_cm || inputs.weight_kg!==weight_kg)this.clear();
    }
    this.offer.hidden=!!this.before || !output || sample;
    document.getElementById('keep-result').disabled=busy;
    this.panel.hidden=!this.before;
    if(!this.before)return;
    const {height_cm,weight_kg}=this.before.data.inputs;
    this.context.textContent=height_cm+' cm　'+(weight_kg==null?'未填體重':weight_kg+' kg');
    const keys=['front','side'];
    const first=this.before;
    const changed=keys.map((k,i)=>first.tokens[i].revision!==photos[k]?.revision);
    if(!output || !changed.some(Boolean)){
      this.cleanPair();
      this.status.textContent='已暫存前次結果';
      this.explain.textContent='換上同一人重拍的正面、側面或兩張照片，再按「建立 3D 模型」。前次結果可單獨下載，這次的 ZIP 不會包含前次資料。';
      return;
    }
    this.pair.hidden=false;
    let total=0;
    for(const row of this.sites) {
      const key=row.dataset.retake;
      const a=first.data.measurements_cm[key],b=output.data.measurements_cm[key];
      const [before,after,delta]=row.querySelectorAll('td');
      before.textContent=a.toFixed(2);
      after.textContent=b.toFixed(2);
      const d=b-a;
      delta.textContent=Math.abs(d)<.005?'0.00':(d>0?'+':'')+d.toFixed(2);
      total+=Math.abs(d);
    }
    const fresh=keys.map((k,i)=>changed[i] && !first.tokens.some(t=>t.capture===photos[k].capture));
    const editing=keys.some((k,i)=>changed[i] && !fresh[i]);
    const description=editing?'剪影或順序有變':fresh.every(Boolean)?'更換兩張':fresh[0]?'更換正面':'更換側面';
    this.status.textContent=description+' · 三圍平均變動 '+(total/3).toFixed(2)+' cm';
    const a=first.capture_score,b=output.capture_score;
    const comparable=!editing && Number.isFinite(a) && Number.isFinite(b) &&
      first.data.calibration_sha256===output.data.calibration_sha256;
    if(!comparable || Math.abs(a-b)<1e-9 || total<.015) {
      this.explain.textContent='本次只比較尺寸與輪廓。請優先保留站姿、取景和剪影正確的那組。';
    } else {
      this.explain.textContent='綜合模型間的分歧與輪廓偏差，'+(a<b?'前次':'這次')+
        '的指標較低。請先核對兩組的站姿與剪影。指標較低仍可能量得更不準，尺寸變動也無法當作實際誤差。';
    }
    this.images.forEach((box,i)=>{
      const item=i?output:first;
      const diag=item.data.diagnostics;
      const notes=[diag.weight_check?.message,...(diag.capture_advice||[]),...diag.warnings].filter(Boolean);
      box.querySelector('img').src='data:image/png;base64,'+item.overlay;
      box.querySelector('p').textContent=notes.join(' ')||'沒有觸發提醒。';
    });
  }
}
