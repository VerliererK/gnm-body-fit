'use strict';

// Compare only fits of the same pair. All data stays in memory in this tab.
// Server-side reconstruction repeats the check on the two confirmed masks.
class PerspectiveComparison {
  constructor() {
    this.config=JSON.parse(document.getElementById('status').dataset.perspective);
    this.panel=document.getElementById('perspective');
    this.title=document.getElementById('perspective-title');
    this.summary=document.getElementById('perspective-summary');
    this.table=document.getElementById('perspective-sizes');
    this.version=document.getElementById('download-version');
    this.button=document.getElementById('try-perspective');
    this.clear();
  }
  preview(photos) {
    const a=photos.front?.perspective?.front,b=photos.side?.perspective?.side;
    if(!Number.isFinite(a) || !Number.isFinite(b))return '';
    const c=this.config,mean=(a+b)/2;
    const high=mean>=c.high || Math.max(a,b)>=c.singleHigh;
    const low=mean<=c.low || Math.min(a,b)<=c.singleLow;
    return high===low?'':c.messages[high?'high':'low'];
  }
  clear() {
    this.original=this.corrected=null;
    this.panel.hidden=this.table.hidden=true;
    this.summary.textContent=this.version.textContent='';
    this.title.textContent='核對拍攝角度';
    this.button.textContent='試算透視校正';
    for(const cell of this.table.querySelectorAll('td'))cell.textContent='';
  }
  accept(out,trial) {
    const hint=out.data.diagnostics.perspective;
    if(!trial){
      this.clear();
      if(hint)this.original=out;
      return;
    }
    if(!hint?.applied || !this.original ||
       hint.direction!==this.original.data.diagnostics.perspective.direction){
      throw Error('無法套用透視校正。已保留原模型，請改用水平拍攝的照片。');
    }
    this.corrected=out;
  }
  other(current) {
    return this.corrected && (current===this.corrected?this.original:this.corrected);
  }
  display(current) {
    if(!this.original)return;
    const active=current===this.corrected;
    const direction=this.original.data.diagnostics.perspective.direction==='high'?'俯拍':'仰拍';
    this.title.textContent='請核對是否'+direction+' · 研究用透視校正';
    this.version.textContent=active?' · 透視校正版':' · 原模型';
    this.panel.hidden=false;
    this.table.hidden=!this.corrected;
    this.summary.textContent=this.corrected
      ? '目前顯示及下載'+(active?'校正版':'原模型')+'。變動量為校正版減去原模型。'
      : '目前顯示原模型，尚未校正。';
    this.button.textContent=!this.corrected?'試算透視校正':active?'切回原模型':'查看校正版';
    if(!this.corrected)return;
    for(const row of this.table.querySelectorAll('tbody tr')){
      const key=row.dataset.perspectiveSite;
      const a=this.original.data.measurements_cm[key],b=this.corrected.data.measurements_cm[key];
      const [left,right,delta]=row.querySelectorAll('td');
      left.textContent=a.toFixed(2);right.textContent=b.toFixed(2);
      left.classList.toggle('chosen',!active);right.classList.toggle('chosen',active);
      delta.textContent=Math.abs(b-a)<.005?'0.00':(b>a?'+':'')+(b-a).toFixed(2);
    }
  }
}
