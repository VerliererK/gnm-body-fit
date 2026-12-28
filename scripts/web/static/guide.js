'use strict';
const el=id=>document.getElementById(id);
const data=JSON.parse(el('study').textContent);
const parts={chest:'胸圍',waist:'參考腰圍',hip:'臀圍'};
const fmt=n=>n.toFixed(2);
const plus=n=>(Math.round(n*100)>0?'+':'')+(Math.abs(n)<.005?'0.00':fmt(n));
const ci=x=>x.map(plus).join(' 至 ');
const conditions={
  side:['側面角度', [['side_5','偏 5°'],['side_10','偏 10°'],['side_15','偏 15°'],['other_side','換一側']]],
  front:['正面角度', [['front_5','偏 5°'],['front_10','偏 10°'],['front_15','偏 15°']]],
  distance:['相機距離', [['distance_2','2 m'],['distance_2.5','2.5 m'],['distance_5','5 m']]],
  lens:['鏡頭高度', [['lens_0.2','20%'],['lens_0.35','35%'],['lens_0.65','65%'],['lens_0.8','80%']]],
  roll:['畫面歪斜', [['roll_3','偏 3°'],['roll_6','偏 6°']]],
  reference:['基準拍法',[['reference','3.5 m　·　全高 50%']]]
};
let factor='side', condition='side_10', split='testB', sign='both_signs', kg=2;
function btn(value,title){
  const b=document.createElement('button');
  b.dataset.value=value;
  b.textContent=title;
  return b;
}
function select(id,action){
  el(id).addEventListener('click',e=>{
    const v=e.target.closest('button')?.dataset.value;
    if(v!=null)action(v);
  });
}
function mark(id,selected){
  for(const b of el(id).children)b.setAttribute('aria-pressed',b.dataset.value===String(selected));
}
function addRow(table,title,values,active=false){
  const row=document.createElement('tr');
  const h=document.createElement('th');
  h.scope='row';h.textContent=title;row.append(h);
  if(active)row.className='active';
  for(const value of values){
    const box=document.createElement('td');
    box.textContent=value;
    row.append(box);
  }
  el(table).append(row);
}
function bars(parent,values,maximum){
  const wrap=el(parent);
  wrap.replaceChildren();
  for(const [text,value] of values){
    const label=document.createElement('span'),track=document.createElement('div');
    const bar=document.createElement('i'),number=document.createElement('strong');
    label.textContent=text;track.className='track';
    bar.style.width=(value/maximum*100)+'%';track.append(bar);
    number.textContent=fmt(value)+' cm';wrap.append(label,track,number);
  }
}
const maxCamera=Math.ceil(Math.max(...Object.values(data.camera).flatMap(x=>Object.values(x.change_cm))));
function camera(){
  const study=data.camera[condition];
  const views=study.views;
  const a=views[0];
  const [front,side]=data.indexes[condition];
  for(const [k,idx] of [['front',front],['side',side]])el(k).src='data:image/png;base64,'+data.images[idx];
  mark('factors',factor);
  mark('conditions',condition);
  const caption={
    front:'正面偏轉 '+Math.abs(a.front)+'°，側面固定',
    side:condition==='other_side'?'轉向另一側，維持 90°':'側面偏轉 '+Math.abs(a.side-90)+'°，正面固定',
    roll:'相機左右歪斜 '+Math.abs(a.roll)+'°',
    lens:'鏡頭離地為身高的 '+Math.round(a.lens*100)+'%',
    distance:'兩個視角都在 '+a.distance+' m 外拍攝',
    reference:'基準拍法與自身比較'
  };
  el('condition').textContent=caption[factor];
  const drawing=views.length===2
    ?'圖示 '+(factor==='roll'?'旋轉 '+a.roll+'°':factor==='front'?'正面 '+a.front+'°':'側面 '+a.side+'°')+'，數值取兩方向平均'
    :condition==='other_side'?'對側剪影已水平翻轉，便於比較':'依人物全高對齊的投影';
  el('pictured').textContent=drawing;
  el('change').textContent=fmt(study.macro_change_cm);
  el('p90').textContent=fmt(study.p90_person_mean_change_cm);
  bars('camera-bars',Object.entries(parts).map(([k,label])=>[label,study.change_cm[k]]),maxCamera);
  el('camera-explain').textContent=condition==='reference'
    ?'比較相同的剪影，輸出不變。選擇上方條件，查看拍攝位置改變後的差距。'
    :'平均改變的 95% 信賴區間為 '+study.change_ci95_cm.map(fmt).join(' 至 ')+' cm。約一成身形的平均改變超過 '+fmt(study.p90_person_mean_change_cm)+' cm。';
  el('camera-reference').replaceChildren();
  for(const [group,key] of [['female','最細腰'],['male','參考腰']]){
    const item=study.against_labels[group];
    addRow('camera-reference',group+' · '+key+' · '+item.people+' 人',
           [fmt(item.reference_mae_cm),fmt(item.changed_mae_cm),plus(item.mae_increase_cm)]);
  }
  el('camera-count').textContent='本條件完成 '+study.success+' / '+study.attempted_pairs+' 對，'+study.warned+
    ' 對有警告。相較基準共 '+study.paired_people+' 人可配對。分組只用於解讀標註。';
  for(const i of [0,1])el('camera-list-'+i).replaceChildren();
  let index=0;
  for(const [key,[name,items]] of Object.entries(conditions)){
    if(key==='reference')continue;
    for(const [id,label] of items){
      const r=data.camera[id];
      addRow('camera-list-'+Math.floor(index/8),name+' · '+label,
        [fmt(r.macro_change_cm),fmt(r.p90_person_mean_change_cm)],id===condition);
      index++;
    }
  }
}
function choose(value,initial){
  factor=value;
  const options=conditions[factor][1];
  condition=initial||options[0][0];
  el('conditions').replaceChildren(...options.map(([k,t])=>btn(k,t)));
  camera();
}
function weight(){
  mark('split',split);mark('kg',kg);mark('sign',sign);
  const group=data.weights[split];
  const m=group.offsets.find(row=>row.absolute_kg===kg)[sign];
  const text=sign==='both_signs'?'±':sign==='under'?'少填 ':'多填 ';
  const delta=m.reduction_vs_blank_cm;
  const scope=m.reduction_ci95_cm;
  el('weight-setting').textContent=(sign==='both_signs'?'兩方向平均　':'')+text+kg+' kg';
  el('mae').textContent=fmt(m.macro_mae_cm);
  el('improved').textContent=m.people_improved_pct.toFixed(1);
  el('weight-population').textContent='BodyM '+(split==='testB'?'Test-B · 角度與光線較多變':'Test-A · 受控拍攝')+'，'+
    group.complete_people+' 人、'+group.complete_pairs.toLocaleString('en-US')+' 對剪影。';
  bars('weight-bars',[
    ['留白',group.blank.macro_mae_cm],
    ['紀錄體重',group.recorded.macro_mae_cm],
    [text+kg+' kg',m.macro_mae_cm]
  ],5);
  el('weight-explain').textContent='平均誤差比留白'+(delta>=0?'少':'多')+' '+fmt(Math.abs(delta))+
    ' cm。誤差減少量的 95% 信賴區間為 '+ci(scope)+' cm。'+
    (scope[0]<=0 && scope[1]>=0?'區間含 0，無法確認有改善。':'');
  el('weight-parts').replaceChildren();
  for(const [key,label] of Object.entries(parts)){
    const part=document.createElement('div');
    const count=document.createElement('b');
    count.textContent=fmt(m.mae_cm[key])+' cm';
    part.textContent=label;part.append(count);el('weight-parts').append(part);
  }
  for(const [key,item] of Object.entries(data.weights)){
    const target='weight-'+key;
    el(target).replaceChildren();
    addRow(target,'留白',['—','—',fmt(item.blank.macro_mae_cm)]);
    addRow(target,'0 kg',['—','—',fmt(item.recorded.macro_mae_cm)]);
    for(const trial of item.offsets){
      addRow(target,trial.absolute_kg+' kg',
        ['under','over','both_signs'].map(k=>fmt(trial[k].macro_mae_cm)),trial.absolute_kg===kg);
    }
  }
}
const repeatViews={front:'只換正面',side:'只換側面',both:'兩張都換'};
const repeatAlerts={
  all:'全部',pose_or_calibration:'姿勢或輪廓提醒',boundary_only:'只有邊界提醒',
  any_warning:'任一提醒',no_warning:'沒有提醒'
};
let repeatSplit='testB', repeatMode='height_weight', repeatGroup='pose_or_calibration';
function retake(){
  const study=data.retakes[repeatSplit];
  const groups=study[repeatMode];
  if(!groups[repeatGroup])repeatGroup='all';
  const current=groups[repeatGroup];
  mark('repeat-split',repeatSplit);mark('repeat-input',repeatMode);
  for(const button of el('repeat-warnings').children)button.hidden=!groups[button.dataset.value];
  mark('repeat-warnings',repeatGroup);
  el('repeat-count').textContent=current.people+' 人，'+current.starts.toLocaleString('en-US')+' 個起點。'+({
    pose_or_calibration:'含遮腰、站姿異常、輪廓偏離訓練樣本或不同模型估計不一致。',
    boundary_only:'只出現頭頂、腳底或左右輪廓碰到邊界的提醒。',
    any_warning:'至少出現一項系統提醒，含裁切、姿勢、校正與模型擬合。',
    no_warning:'沒有提醒仍可能有誤差，重要尺寸請用皮尺複核。',
    all:'兩組正側面照輪流當起點，計算每一種換照方式。'
  })[repeatGroup];
  const entries=Object.entries(repeatViews);
  const values=entries.map(([key,label])=>[label,current[key].mean_change_cm]);
  bars('repeat-bars',values,Math.ceil(Math.max(...values.map(x=>x[1])))||1);
  const difference=current.side_minus_front_change_cm;
  const [lo,hi]=current.contrast_ci95_cm;
  el('repeat-change').textContent='只換側面的三圍平均變化比只換正面'+(difference>=0?'多 ':'少 ')+fmt(Math.abs(difference))+
    ' cm。兩者差值的 95% 信賴區間為 '+ci([lo,hi])+' cm。'+(lo<=0&&hi>=0?'區間含 0，難以判別哪一張影響更大。':'');
  for(const id of ['repeat-errors','repeat-parts','repeat-confidence'])el(id).replaceChildren();
  const three=sites=>Object.keys(parts).map(key=>fmt(sites[key]));
  addRow('repeat-errors','原本',[fmt(current.baseline_mae_cm),'—']);
  addRow('repeat-parts','原本',three(current.baseline_by_site_cm));
  for(const [key,label] of entries){
    const row=current[key];
    addRow('repeat-errors',label,[fmt(row.mae_cm),plus(row.reduction_cm)]);
    addRow('repeat-parts',label,three(row.mae_by_site_cm));
    addRow('repeat-confidence',label,[ci(row.reduction_ci95_cm),row.people_improved_pct.toFixed(1)+'%']);
  }
  const both=current.both, range=both.reduction_ci95_cm;
  el('repeat-result').textContent=repeatGroup==='all'
    ?'正側面交叉配對後，兩種換法用到相同的影像組合，整組對掃描的平均誤差相同。'
    :'兩張都換後，'+both.people_improved_pct.toFixed(1)+'% 的人變準。平均誤差減少量的 95% 信賴區間為 '+
      ci(range)+' cm。'+(range[0]<=0&&range[1]>=0?'區間含 0，無法確認有改善。':'');
}
el('repeat-warnings').append(...Object.entries(repeatAlerts).map(([key,title])=>btn(key,title)));
select('repeat-split',value=>{repeatSplit=value;retake();});
select('repeat-input',value=>{repeatMode=value;retake();});
select('repeat-warnings',value=>{repeatGroup=value;retake();});
retake();
el('factors').append(...Object.entries(conditions).map(([k,[title]])=>btn(k,title)));
el('kg').append(...data.weights.testB.offsets.map(({absolute_kg:n})=>btn(n,n+' kg')));
select('factors',v=>choose(v));
select('conditions',v=>{condition=v;camera();});
select('kg',v=>{kg=Number(v);weight();});
select('sign',v=>{sign=v;weight();});
select('split',v=>{split=v;weight();});
choose(factor,condition);weight();


const percent=x=>x.toFixed(1)+'%';
for(const degree of [0,5,10,15,20]){
  addRow('alignment-table',degree+'°',['nomo','gnm'].map(k=>percent(data.alignment[k].angles[degree].alert_pct)));
}
const values={recorded:'紀錄體重',minus_8kg:'少填 8 kg',plus_8kg:'多填 8 kg',lb_as_kg:'把 lb 填成 kg'};
for(const [key,label] of Object.entries(values)){
  addRow('weight-review-table',label,['testB','testA'].map(k=>percent(data.quality[k].inputs[key].review_rate.pct)));
}
const review=data.quality.testB.inputs.recorded.review;
el('weight-review-note').textContent='Test-B 填寫紀錄體重且觸發提醒的 '+review.people+
  ' 人中，保留體重比留白平均少錯 '+fmt(review.reduction_vs_blank_cm)+
  ' cm。請核對 kg 和剪影再決定。沒有觸發提醒，仍可能填錯體重。';
let selectionMode='recorded',changeView='both';
const captions={front:'換正面',side:'換側面',both:'兩張都換'};
function chooseCapture(){
  mark('selection-input',selectionMode);
  mark('swap-view',changeView);
  const person=data.case.modes[selectionMode];
  const start=person.original,end=person[changeView];
  el('case-start').src='data:image/png;base64,'+start.overlay;
  el('case-next').src='data:image/png;base64,'+end.overlay;
  el('case-label').textContent=captions[changeView];
  el('case-table').replaceChildren();
  for(const [key,label] of Object.entries(parts)){
    addRow('case-table',label,[fmt(start.cm[key]),fmt(end.cm[key]),fmt(data.case.target_cm[key])]);
  }
  addRow('case-table','平均誤差',[fmt(start.mae_cm),fmt(end.mae_cm),'—'],true);
  const lower=start.score<end.score;
  const correct=lower===(start.mae_cm<end.mae_cm);
  el('case-answer').textContent=(lower?'原本':'換照後')+'的指標較低。'+(correct?
    '這次，指標較低的一組也比較接近掃描標註。':'這次，指標較低的一組反而量得更不準。');
  for(const test of ['testB','testA']){
    el('selection-'+test).replaceChildren();
    for(const [key,label] of Object.entries(captions)){
      const block=data.quality[test].selection[key][selectionMode];
      const result=block.disagreement;
      const range=result.reduction_ci95_cm;
      const interval=range.map(number=>Math.abs(number)<.005&&number!==0?number.toFixed(3):fmt(number)).join(' 至 ');
      addRow('selection-'+test,label,[fmt(block.random_mae_cm),fmt(result.mae_cm),interval],key===changeView);
    }
  }
  const result=data.quality.testB.selection[changeView][selectionMode];
  el('selection-note').textContent='Test-B '+captions[changeView]+'共 '+result.scored+
    ' 次比較。按指標選照比隨機選平均少錯 '+fmt(result.disagreement.reduction_cm)+' cm。'+
    percent(result.disagreement.people_better_pct)+' 的人改善，'+percent(result.disagreement.people_worse_pct)+' 的人變差。';
}
select('selection-input',value=>{selectionMode=value;chooseCapture();});
select('swap-view',value=>{changeView=value;chooseCapture();});
chooseCapture();
