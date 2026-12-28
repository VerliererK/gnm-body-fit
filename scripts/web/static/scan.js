// This script and the two scan projections exist only in the HSRD-100 case.
document.title='GNM Body Fit · 真人掃描投影與軀幹截面';
const {study,images,height:heightFit}=payload.comparison;
let inputMode='both',layer=4;
const signed=v=>(v>0?'+':'')+v.toFixed(2);
const percent=ratio=>Number((ratio*100).toFixed(1))+'%';
const outline=row=>row.path_xz_cm.map(([x,z])=>x+','+(-z)).join(' ');
const fitButtons=document.querySelectorAll('[data-fit]');
for(const [i,k] of ['photo-front','photo-side'].entries()){
  get(k).src='data:image/jpeg;base64,'+images[i];
}
function markSelected(){
  const name='layer'+layer;
  select(name);
  get('section-info').textContent='全高 '+percent(study.reference[layer].ratio)+'　離地 '+
    study.estimates[inputMode].rgb.sections[layer].height_cm.toFixed(1)+' cm';
}
function drawScan(){
  const ref=study.reference[layer];
  const {rgb,control}=study.estimates[inputMode];
  const out=rgb.sections[layer];
  for (const k of ['front','side']) get(k+'-layer').setAttribute('points',ref[k+'_px'].map(p=>p.join(',')).join(' '));
  get('source-shape').setAttribute('points',outline(ref));
  get('fit-shape').setAttribute('points',outline(out));
  get('layer-heights').textContent='離地高度　掃描 '+ref.height_cm.toFixed(1)+'　模型 '+out.height_cm.toFixed(1)+' cm';
  get('scan-error').textContent=signed(out.girth_cm-ref.girth_cm)+' cm';
  const table=get('scan-stats');
  table.replaceChildren();
  for(const [key,label] of Object.entries({girth_cm:'周長',width_cm:'寬度',depth_cm:'深度'})){
    const row=document.createElement('tr');
    const head=document.createElement('th');
    head.textContent=label;head.scope='row';row.append(head);
    for(const value of [ref[key].toFixed(2),out[key].toFixed(2),signed(out[key]-ref[key])]){
      const cell=document.createElement('td');
      cell.textContent=value;row.append(cell);
    }
    table.append(row);
  }
  get('scan-mean').textContent='五處周長平均絕對差 '+rgb.girth_mae_cm.toFixed(2)+' cm';
  const iou=study.iou.map(x=>(100*x).toFixed(2)+'%');
  const shift=['chest','waist','hip'].reduce((n,k)=>n+Math.abs(rgb.measurements_cm[k]-control.measurements_cm[k]),0)/3;
  get('scan-quality').textContent='與已知遮罩相比，自動去背的正面 IoU 為 '+iou[0]+'、側面為 '+iou[1]+
    '。以相同的身高與體重設定，改用已知遮罩後，胸腰臀的預測平均改變 '+shift.toFixed(2)+
    ' cm。使用已知遮罩的五處周長平均絕對差仍有 '+control.girth_mae_cm.toFixed(2)+' cm。';
  fitButtons.forEach(b=>b.setAttribute('aria-pressed',b.dataset.fit===inputMode));
  [...get('layers').children].forEach((b,i)=>b.setAttribute('aria-pressed',i===layer));
  markSelected();
}
study.reference.forEach((value,i)=>{
  const b=document.createElement('button');
  b.textContent=percent(value.ratio);
  b.onclick=()=>{layer=i;drawScan();};
  get('layers').append(b);
});
fitButtons.forEach(b=>b.onclick=()=>{
  if(inputMode===b.dataset.fit)return;
  inputMode=b.dataset.fit;
  display(inputMode==='height'?heightFit:payload);
  drawScan();
});
drawScan();
