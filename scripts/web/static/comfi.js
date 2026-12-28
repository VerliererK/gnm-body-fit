// These photographs and references occur only in the dedicated COMFI page.
document.title='GNM Body Fit · 真人實拍與四肢長度';
const {study,images,inputs,height:lightFit}=payload.comparison;
const {example,shoulder_sensitivity:alt}=study;
const methodLabels={
  template:'等比縮放 · 身高',geometry:'幾何 · 身高',geometry_weight:'幾何 · 加體重',
  height:'預設 · 身高',height_weight:'預設 · 加體重'
};
const lineLabels={...payload.labels,leg_length:'腿全長',torso_length:'軀幹長'};
const signed=x=>(x>0?'+':'')+x.toFixed(2);
const limits=(x,delta=false)=>x.map(v=>delta?signed(v):v.toFixed(2)).join(' 至 ')+' cm';
let method='height_weight',ref='supplied';
function groupButtons(name,active){
  for(const b of document.querySelectorAll('[data-'+name+']'))
    b.setAttribute('aria-pressed',String(b.dataset[name]===active));
}
function line(parent,key,label,values){
  const row=document.createElement('tr');
  row.dataset.value=key;
  const head=document.createElement('th');
  head.scope='row';head.textContent=label;row.append(head);
  for(const value of values){
    const cell=document.createElement('td');
    cell.textContent=value;row.append(cell);
  }
  get(parent).append(row);
  return row;
}
function results(){
  const source=ref==='supplied' ? study : alt;
  const target=ref==='supplied' ? example.reference_cm : example.marker_shoulder_cm;
  const partError=mode=>study.primary_segments.reduce(
    (n,k)=>n+Math.abs(example.predictions_cm[mode][k]-target[k]),0
  )/study.primary_segments.length;
  const estimates=example.predictions_cm[method];
  const group=source.modes[method];
  for(const k of ['length-table','group-table','method-table'])get(k).replaceChildren();
  get('ref-name').textContent=ref==='supplied'?'原始標註':'重算肩點';
  for(const [key,value] of Object.entries(target)){
    const model=estimates[key];
    const report=group.measurements[key];
    line('length-table',key,lineLabels[key],[value.toFixed(2),model.toFixed(2),signed(model-value)]);
    line('group-table',key,lineLabels[key],[report.mae.toFixed(2),signed(report.bias),report.p90.toFixed(2)]);
  }
  for(const [k,label] of Object.entries(methodLabels)){
    const row=line('method-table',k,label,[partError(k).toFixed(2),source.modes[k].four_segments_mae_cm.toFixed(2)]);
    row.classList.toggle('selected',k===method);
  }
  get('individual').textContent=partError(method).toFixed(2);
  get('cohort').textContent=group.four_segments_mae_cm.toFixed(2);
  get('group-name').textContent='全組 · '+source.people+' 人等權';
  get('cohort-ci').textContent='全組 95% 信賴區間為 '+limits(group.four_segments_ci95_cm)+'。';
  get('group-caption').textContent=methodLabels[method]+'　'+source.people+' 人 · '+get('ref-name').textContent;
  const diff=source.paired.height_to_height_weight;
  get('paired').textContent='加填體重後，'+diff.improved_people+' 人誤差縮小，'+diff.worse_people+
    ' 人變大。平均減少 '+signed(diff.reduction_cm)+' cm，95% 信賴區間為 '+limits(diff.ci95_cm,true)+
    '。'+(diff.ci95_cm[0]<=0&&diff.ci95_cm[1]>=0?'區間含 0，無法確認加填體重能改善四段長度。':'');
  const template=source.paired['template_to_'+method];
  get('template-check').textContent='和等比縮放相比，目前選用的預設模式有 '+template.improved_people+
    ' 人誤差縮小、'+template.worse_people+' 人變大。四段平均絕對差'+
    (template.reduction_cm<0?'多了 ':'少了 ')+Math.abs(template.reduction_cm).toFixed(2)+' cm。';
  const upper=s=>s.modes[method].measurements.upper_arm_length.mae.toFixed(2);
  get('shoulder-text').textContent='兩種量法的左肩點平均相距 '+alt.mean_left_shoulder_gap_cm.toFixed(2)+
    ' cm。上臂全組平均絕對差為 '+upper(study)+' cm（原始標註）與 '+upper(alt)+
    ' cm（重算肩點）。切換只改變評分參考，模型保持原樣。';
  get('motion-methods').textContent='送入 '+study.attempted+' 人，完成 '+study.people+' 人，這種輸入有 '+
    (study.people-group.pairs_without_warnings)+' 人收到建模提醒，仍納入結果。參考量測取自 Vicon 標記衍生的靜態關節座標。共 '+
    study.finite_frames.toLocaleString('en-US')+' 個影格，逐幀算三維距離，取每人中位數。先平均各人上臂、前臂、大腿與小腿的絕對差，再跨人平均。95% 信賴區間以人為單位重抽 2,000 次。';
  groupButtons('fit',method);
  groupButtons('ref',ref);
}
get('motion-intro').textContent='身高 '+inputs.height_cm+' cm。靜止正面與行走近側面各一張，自動去背後建模。';
document.querySelector('[data-fit=height_weight]').textContent='加填體重 '+inputs.weight_kg+' kg';
get('motion-provenance').textContent='圖中為 COMFI '+example.subject+'，第 '+example.camera+' 號相機的 Static 第 '+
  example.static_frame+' 幀與 CircularWalking 第 '+example.walking_frame+
  ' 幀，從 0 起算。全組正面取影片中點，近側面依站姿與手腳重疊程度人工挑選。影格和展示個案在量測前選定。模型只收到兩張影格、身高及選填體重。';
get('shoulder-code').href=alt.source;
for(const [i,set] of [...get('frames').children].entries()){
  set.children[0].src='data:image/jpeg;base64,'+images[i].photo;
  set.children[1].src='data:image/png;base64,'+images[i].mask;
}
function showPhotos(key){
  get('frames').dataset.show=key;
  groupButtons('image',key);
}
for(const button of document.querySelectorAll('[data-image]'))button.onclick=()=>showPhotos(button.dataset.image);
for(const button of document.querySelectorAll('[data-fit]'))button.onclick=()=>{
  if(method!==button.dataset.fit){
    method=button.dataset.fit;
    display(method==='height'?lightFit:payload);
    results();
  }
};
for(const button of document.querySelectorAll('[data-ref]'))button.onclick=()=>{
  ref=button.dataset.ref;
  results();
};
showPhotos('photo');
results();
