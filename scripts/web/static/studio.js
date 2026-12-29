'use strict';
const $ = id => document.getElementById(id);
const each = (selector, fn) => document.querySelectorAll(selector).forEach(fn);
const viewer = new DimensionViewer($('mesh'));
const retake = new CaptureComparison();
const angleTrial = new PerspectiveComparison();
const sideTrial = new SideRefinement();
const views = ['front', 'side'];
const names = {front:'正面', side:'側面'};
// Display-only crops for the two fixed public frames. Inference always uses
// the full image, including when the user switches to the mask preview.
const realCrops = {front:[596,98,266,562],side:[696,109,245,504]};
const photos = {}, sequence = {front:0, side:0}, errors = {};
const segmentJobs = {}, downloads = new Set();
let fitJob;
let exampleSequence = 0;
let current, template, busy = false, sample = false, editing;
const decodedImage = async src => {
  const image = new Image(); image.src = src; await image.decode(); return image;
};
const projectionView = new PhotoProjection({
  getFit:()=>current, getPhoto:key=>photos[key], decode:decodedImage,
  getSlice:()=>viewer.slice,
  onSelect:key=>{
    tab('model');
    if(key==='slice'){
      viewer.ruler.open=true;viewer.slider.oninput();
    }else selectTape(key);
  }
});
const toBlob = canvas => new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
const png = text => 'data:image/png;base64,' + text;
function status(note='', kind='') {
  $('status').textContent = note; $('status').className = kind;
  if($('retake-link')) $('retake-link').hidden=kind!=='warning';
}
async function api(url, body, signal) {
  let response;
  try {
    response=await fetch(url, body ? {method:'POST', headers:{'X-GNM-Client':'1'}, body, signal} : {signal});
  } catch {
    throw Error('連不上本機服務，請確認 gnm_web.py 仍在執行。');
  }
  let data;
  try {data = await response.json();} catch {throw Error('本機服務沒有回應，請確認服務仍在執行。');}
  if(!response.ok) throw Error(data.error || '操作失敗，請再試一次。');
  return data;
}
function ready(){
  const loaded = views.every(v=>photos[v]?.mask);
  const validHeight=$('height').value && $('height').validity.valid;
  $('details-step').classList.toggle('done', !!validHeight && $('weight').validity.valid);
  $('photos-step').classList.toggle('done', loaded);
  document.querySelector('.summary').hidden=!current;
  $('next-step').hidden=!!current;
  $('next-step').textContent=busy?'正在建立模型…':!validHeight?'先輸入赤腳身高，或選擇範例。':
    !$('weight').validity.valid?'請確認體重或留白。':
    loaded?'確認剪影後，按「建立 3D 模型」。':
    photos.front?'還需要一張側面照。':photos.side?'還需要一張正面照。':'加入正面與側面全身照。';
  $('swap').hidden = !loaded; $('formats').hidden=loaded;
  $('submit').disabled = busy || !loaded || !validHeight || !$('weight').validity.valid;
  $('submit').querySelector('span').textContent=busy?'正在擬合身形…':(current?.data.diagnostics.perspective?.applied || current?.data.diagnostics.side_refinement?.applied)?'重新建立原模型':current?'重新建立模型':'建立 3D 模型';
  each('.drop,.edit,.examples button,#swap,#compare-weight,#try-perspective,#refine-action,#zip,#glb,.number input',e=>e.disabled=busy);
  $('example').setAttribute('aria-pressed',sample?.kind==='bodym');
  const real=sample?.kind==='real';
  $('real-example').setAttribute('aria-pressed',real);
  $('real-tip').hidden=!real;
  $('real-toggle').disabled=!real || !loaded;
  $('real-toggle').textContent=real && sample.silhouettes?'查看照片':'查看剪影';
  $('scan-example').setAttribute('aria-pressed',sample?.kind==='scan');
  $('scan-tip').hidden=sample?.kind!=='scan';
  $('pose-tip').hidden=real || !$('scan-tip').hidden;
  retake.update(current,photos,!!sample,busy);
}
function pairWarning(){
  const a=photos.front?.direction,b=photos.side?.direction;
  if(a==='front' && b==='front')return '兩張都像正面照。請將第二張換成轉滿 90° 的側面照。';
  if(a==='side' && b==='side')return '兩張都像側面照。請將第一張換成雙臂微張的正面照。';
  if(a==='side' && b==='front')return '照片可能放反了。請確認順序，或按「交換正側面」。';
  return '';
}
function alignmentWarning(){
  const a=photos.front?.alignment,b=photos.side?.alignment;
  if(!a || !b || a.overlap || a.widths.length!==b.widths.length)return '';
  // Same linear quantile as gnm_capture_check.check_alignment. The preview
  // uses only two short vectors already returned by the segmentation calls.
  const conf=$('status').dataset;
  const v=b.widths.map((x,i)=>2*x-a.widths[i]).sort((x,y)=>x-y);
  const rank=(v.length-1)*Number(conf.quantile);
  const lo=Math.floor(rank),hi=Math.ceil(rank);
  const q=v[lo]+(rank-lo)*(v[hi]-v[lo]);
  return q>Number(conf.limit)?conf.alignment:'';
}
function showWarnings() {
  const failures=views.map(v=>errors[v]).filter(Boolean);
  if(failures.length){status(failures.join(' '),'error');return;}
  const pair=pairWarning();
  if(pair){status(pair,'warning');return;}
  const issues=views.flatMap(v=>photos[v]?.warnings?.[v] || []);
  const alignment=alignmentWarning();
  if(alignment)issues.push(alignment);
  const perspective=angleTrial.preview(photos);
  if(perspective)issues.push(perspective);
  if(photos.side?.gaps?.length && photos.side.source!=='edited'){
    issues.push('側面剪影有細縫。可在「修正剪影」預覽補縫，請保留真正的背景。');
  }
  if(issues.length) status(issues.join(' '),'warning');
  else if(sample && views.every(v=>photos[v]?.mask)){
    const message={
      bodym:'已載入 BodyM 真人剪影。你可清空體重，比較兩種結果。',
      scan:'已完成彩色投影去背。可按「修正剪影」查看原圖。',
      real:'已完成實拍去背。可切換查看照片與剪影。'
    };
    status(message[sample.kind],'ok');
  }
  else status();
}
function selectTape(key){
  viewer.select(key);
  $('tapes').setAttribute('aria-pressed',key!=='none');
  each('[data-key]',btn=>btn.setAttribute('aria-pressed',btn.dataset.key===key));
  const info=$('selected'), level=current?.data.section_heights_cm[key];
  info.hidden=level==null && !current?.lengths?.[key];
  info.textContent='';
  if(!info.hidden){
    const label=language.source(document.querySelector('#all-values [data-key="'+key+'"] span'));
    const location=key==='waist'?'下腹部 · ':key==='natural_waist'?'腰部最細處 · ':'';
    info.textContent=label+' '+current.data.measurements_cm[key].toFixed(1)+' cm'+
        (level==null?'':'\n'+location+'離地約 '+level.toFixed(1)+' cm');
  }
}
function tab(id){
  each('[data-tab]',btn=>{
    $(btn.dataset.tab).hidden = btn.dataset.tab!==id;
    btn.setAttribute('aria-pressed',btn.dataset.tab===id);
  });
  $('ruler').hidden=id!=='model' || !current?.torso?.length;
  if(id==='overlay')projectionView.open(viewer.active);
  else projectionView.clear();
  viewer.request();
}
function openObject(data){
  if(!data) return;
  viewer.load(BodyViewer.decode(data.glb),data.paths,data.torso,data.torso_edges,data.data?.ruler_range_cm,data.lengths);
  viewer.view('angle');
  selectTape('main');
  $('waiting').hidden=true;
}
viewer.bindRuler($('ruler'),selectTape);
$('ruler-photo').hidden=false;
$('ruler-photo').onclick=()=>{if(current && viewer.slice)tab('overlay');};
function invalidate(){
  angleTrial.clear();sideTrial.clear();
  $('comparison').hidden=true;
  renderWeightCheck(null);
  if(!current) return;
  current=null;
  retake.update(null,photos,!!sample,busy);
  $('results').hidden=true;
  $('state').className='';$('state').textContent='示意模型';
  $('overlay').querySelector('img').removeAttribute('src');
  each('[data-tab]',btn=>btn.disabled=btn.dataset.tab!=='model');
  each('[data-key]',btn=>{btn.querySelector('b,strong').textContent='—';btn.disabled=true;});
  $('selected').hidden=true; $('selected').textContent='';
  $('scale').querySelector('span').textContent='';
  tab('model');
  if(template)openObject(template);
  else viewer.clear();
  showWarnings();
}
viewer.onRender=({scale,origin,yaw})=>{
  const top=origin-scale*viewer.height;
  $('ground').style.top=origin+'px';
  $('ground').style.bottom='auto';
  $('ground').hidden=viewer.zoom>1.1 || Math.abs(viewer.pitch)>.17;
  $('scale').hidden=viewer.zoom>1.1 || Math.abs(viewer.pitch)>.17;
  $('scale').style.height=(scale*viewer.height)+'px';
  $('scale').style.top=top+'px';
  $('scale').querySelector('span').textContent=current ? current.data.inputs.height_cm+' cm' : '';
  const facing=Math.cos(yaw);
  const pose=facing>.999?'front':facing<-.999?'back':Math.abs(facing)<.045?'side':null;
  each('[data-pose]',b=>b.setAttribute('aria-pressed',b.dataset.pose===pose));
};
async function initial(){
  try {
    template=await api('/api/template');
    if(!current && !busy) openObject(template);
  } catch(e) {
    if(current || busy)return;
    $('waiting').textContent='無法載入示意模型'; status(e.message,'error');
  }
}
function canvasFor(w,h) {
  const canvas=document.createElement('canvas');canvas.width=w;canvas.height=h;return canvas;
}
function dispose(v){
  segmentJobs[v]?.abort();
  delete segmentJobs[v];
  if(photos[v]?.src) URL.revokeObjectURL(photos[v].src);
  delete photos[v];
  delete errors[v];
  $(v).value='';
  const box=$(v+'-box');
  box.classList.remove('loaded','loading');
  const thumb=box.querySelector('.thumb');
  thumb.hidden=true;thumb.removeAttribute('src');
  thumb.classList.remove('real');
  thumb.alt=names[v]+'剪影';
  box.querySelector('.edit').hidden=true;
  box.querySelector('.upload-label span').textContent='選擇照片';
}
function maskPreview(mask,crop){
  const [x,y,w,h]=crop || [0,0,mask.width,mask.height];
  const mini=canvasFor(Math.max(1,Math.round(w*220/h)),220);
  const ctx=mini.getContext('2d');
  ctx.drawImage(mask,x,y,w,h,0,0,mini.width,mini.height);
  const im=ctx.getImageData(0,0,mini.width,mini.height);
  for(let i=0;i<im.data.length;i+=4) {
    im.data[i+3]=im.data[i]; im.data[i]=76; im.data[i+1]=119; im.data[i+2]=122;
  }
  ctx.putImageData(im,0,0);
  return mini.toDataURL();
}
function maskInfo(data,source){
  return {source,warnings:data.view_warnings,multiple:data.multiple,
          direction:data.direction,revision:Symbol(),alignment:data.alignment,perspective:data.perspective,
          gaps:data.side_gaps || [],boundary:data.boundary_box};
}
function thumb(v){
  const {mask,portrait,sampleView}=photos[v];
  const box=$(v+'-box'), target=box.querySelector('.thumb');
  const show=!!portrait && !sample.silhouettes;
  target.src=show?portrait:maskPreview(mask,portrait?realCrops[sampleView]:null);
  target.classList.toggle('real',show);
  target.alt=names[v]+(show?'實拍範例，臉部已模糊':'剪影');
  target.hidden=false;
  box.classList.add('loaded');
  box.querySelector('.edit').hidden=false;
  box.querySelector('.upload-label span').textContent='更換照片';
}
async function load(v,file,example=false){
  if(!file || busy) return;
  invalidate();
  if(!example){
    exampleSequence++;
    if(sample){
      // Cancel both sample uploads, including a delayed second segmentation.
      // Keep numbers typed by the user, clear only autofilled sample values.
      views.forEach(k=>{sequence[k]++;dispose(k);});
      for(const id of sample.autofilled)$(id).value='';
      sample=false;
    }
  }
  const ticket=++sequence[v];
  dispose(v);ready();status();
  const box=$(v+'-box');
  box.classList.add('loading');
  box.querySelector('.upload-label span').textContent='分析中…';
  const body=new FormData();body.append('image',file);body.append('view',v);
  const job=segmentJobs[v]=new AbortController();
  try{
    const data=await api('/api/segment',body,job.signal);
    if(ticket!==sequence[v])return;
    const image=await decodedImage(png(data.mask));
    if(ticket!==sequence[v]) return;
    const mask=canvasFor(image.width,image.height);
    mask.getContext('2d').drawImage(image,0,0);
    const normalized=data.preview_png || data.preview_jpeg;
    const preview=normalized
      ?new Blob([BodyViewer.decode(normalized)],{type:data.preview_png?'image/png':'image/jpeg'})
      :file;
    const originalInfo=maskInfo(data,data.source);
    photos[v]={...originalInfo,originalInfo,mask,hasImage:data.source!=='mask',
               wideInput:data.can_reframe?file.slice(0,file.size,file.type):null,
               sampleView:example?v:null,capture:Symbol(),
               initial:image,src:URL.createObjectURL(preview)};
    if(example && sample?.kind==='real'){
      const full=await decodedImage(photos[v].src);
      if(ticket!==sequence[v])return;
      const [x,y,w,h]=realCrops[v];
      const mini=canvasFor(w,h);
      mini.getContext('2d').drawImage(full,x,y,w,h,0,0,w,h);
      photos[v].portrait=mini.toDataURL();
    }
    thumb(v);showWarnings();
  } catch(e) {
    if(ticket!==sequence[v])return;
    dispose(v);errors[v]=names[v]+'照｜'+e.message;showWarnings();
  } finally {
    if(segmentJobs[v]===job)delete segmentJobs[v];
    if(ticket===sequence[v]) {box.classList.remove('loading');ready();}
  }
}
views.forEach(v=>{
  const input=$(v),drop=$(v+'-drop'),box=$(v+'-box');
  drop.onclick=()=>input.click();
  input.onchange=()=>load(v,input.files[0]);
  drop.ondragover=e=>{e.preventDefault();if(!busy)box.classList.add('dragging');};
  drop.ondragleave=()=>box.classList.remove('dragging');
  drop.ondrop=e=>{e.preventDefault();box.classList.remove('dragging');load(v,e.dataTransfer.files[0]);};
  box.querySelector('.edit').onclick=()=>edit(v);
});
['height','weight'].forEach(id=>$(id).oninput=()=>{
  exampleSequence++;
  retake.clear();
  if(sample)sample.autofilled.delete(id);
  invalidate();ready();showWarnings();
});
$('swap').onclick=()=>{
  if(busy || !photos.front || !photos.side)return;
  exampleSequence++;invalidate();
  [photos.front,photos.side]=[photos.side,photos.front];
  views.forEach(thumb);showWarnings();ready();
};
$('real-toggle').onclick=()=>{
  if(sample?.kind!=='real' || !views.every(v=>photos[v]?.portrait))return;
  sample.silhouettes=!sample.silhouettes;
  views.forEach(thumb);ready();
};
function clearWorkspace(){
  // A slow fit or preview must never repopulate a cleared page, even when
  // the local Python process has already started calculating.
  fitJob?.abort();fitJob=null;busy=false;
  if($('editor').open)$('editor').close();
  exampleSequence++;retake.clear();invalidate();sample=false;
  views.forEach(v=>{sequence[v]++;dispose(v);});
  for(const url of downloads)releaseDownload(url);
  $('waiting').hidden=true;
  $('form').reset();status();ready();
}
$('clear').onclick=clearWorkspace;
// Do not keep the studio session in the browser's back/forward cache.
window.addEventListener('pagehide',clearWorkspace);
async function loadExample(kind){
  if(busy)return;
  const ticket=++exampleSequence;
  const scan=kind==='scan';
  const base={bodym:'/sample/',real:'/real/',scan:'/projection/'}[kind];
  const folder={bodym:'bodym',real:'comfi',scan:'hsrd'}[kind];
  const meta=$('scan-example').dataset;
  const details=scan?{height_cm:Number(meta.height),weight_kg:Number(meta.weight)}:api(base+'sample.json');
  try{
    const [info,front,side]=await Promise.all([details,...views.map(async v=>{
      const name=v+(scan?'.jpg':'.png');
      const res=await fetch(base+name);
      if(!res.ok) throw Error('找不到原版範例，請確認 examples/'+folder+'。');
      return new File([await res.blob()],name,{type:scan?'image/jpeg':'image/png'});
    })]);
    if(ticket!==exampleSequence || busy)return;
    retake.clear();invalidate(); sample={...info,kind,autofilled:new Set(['height','weight'])};
    $('height').value=info.height_cm; $('weight').value=info.weight_kg;
    await Promise.all([load('front',front,true),load('side',side,true)]);
    if(ticket===exampleSequence && sample && !$('submit').disabled) $('form').requestSubmit();
  } catch(e){if(ticket===exampleSequence) status(e.message,'error');}
}
$('example').onclick=()=>loadExample('bodym');
$('real-example').onclick=()=>loadExample('real');
$('scan-example').onclick=()=>loadExample('scan');
async function compareExample(out){
  // Reference values never enter /api/fit. Restrict the comparison to the
  // original public pairs with their measured inputs or no weight.
  const real=sample?.kind==='real', source=real?'ppmattingv2':'mask';
  if(!real && sample?.kind!=='bodym')return;
  if(!views.every(v=>photos[v]?.sampleView===v && photos[v].source===source))return;
  const {inputs,measurements_cm:m}=out.data;
  if(inputs.height_cm!==sample.height_cm ||
      (inputs.weight_kg!=null && inputs.weight_kg!==sample.weight_kg))return;
  let ref;
  try {ref=await api(real?'/api/real-reference':'/api/example-reference');}
  catch {return;} // Missing optional labels should never prevent a download.
  if(current!==out)return;
  $('comparison-title').textContent=real?'實拍模型與動作捕捉的差距':'範例與真人掃描的差距';
  $('bodym-note').hidden=$('bodym-reference').hidden=real;
  if($('bodym-link'))$('bodym-link').hidden=real;
  $('motion-note').hidden=$('motion-reference').hidden=!real;
  let total=0;
  const rows=document.querySelectorAll(real?'[data-motion]':'[data-comparison]');
  rows.forEach(row=>{
    const k=real?row.dataset.motion:row.dataset.comparison;
    const diff=m[k]-ref[k];
    total+=Math.abs(diff);
    const [value,source,delta]=row.querySelectorAll('td');
    value.textContent=m[k].toFixed(2);
    source.textContent=ref[k].toFixed(2);
    delta.textContent=(diff>0?'+':'')+diff.toFixed(2);
  });
  const hasWeight=inputs.weight_kg!=null;
  $('comparison-summary').textContent=(hasWeight?'身高＋體重':'僅身高')+
    (real?' · 左側四段平均絕對差 ':' · 三圍平均絕對誤差 ')+(total/rows.length).toFixed(2)+' cm';
  $('compare-weight').textContent=hasWeight?'比較只填身高的結果':'比較加填體重的結果';
  $('comparison').hidden=false;
}
$('compare-weight').onclick=()=>{
  if(busy || !current || !sample || $('comparison').hidden)return;
  $('weight').value=current.data.inputs.weight_kg==null?sample.weight_kg:'';
  sample.autofilled.add('weight');
  invalidate();ready();$('form').requestSubmit();
};
function showResult(out,switched=false,comparison=null){
  current=out;
  tab('model');
  openObject(out);
  angleTrial.display(out);
  sideTrial.display(out);
  $('comparison').hidden=true;
  const {measurements_cm:m,diagnostics}=out.data;
  $('state').textContent=diagnostics.perspective?.applied?'校正版':diagnostics.side_refinement?.applied?'細修版':sample?'範例結果':'已完成';$('state').className='ready';
  $('overlay').querySelector('img').src=png(out.overlay);
  each('[data-key]',btn=>{
    const key=btn.dataset.key;btn.querySelector('b,strong').textContent=m[key].toFixed(1);
    btn.disabled=!out.paths[key] && !out.lengths?.[key];
  });
  each('[data-tab]',btn=>btn.disabled=false);
  $('results').hidden=false;
  renderWeightCheck(out.data);
  if(sample)compareExample(out);
  const notices=[diagnostics.weight_check?.message,...diagnostics.warnings,...(diagnostics.capture_advice||[])].filter(Boolean);
  if(notices.length) status(notices.join(' '),'warning');
  else status(sample?'範例建模完成。可清空體重比較結果，或清除後上傳自己的照片。':'建模完成。請核對輪廓與量測位置，再下載檔案。','ok');
  if(comparison){
    tab('overlay');
    sideTrial.restore(comparison,projectionView,viewer);
  }else if(switched){
    $('perspective').scrollIntoView({block:'nearest',behavior:'smooth'});
  }else if(innerWidth<=900){
    // A warning lives in the form above the viewer. Keep it in sight.
    const start=notices.length?$('status'):document.querySelector('.preview');
    start.scrollIntoView({block:'start',behavior:'smooth'});
  }
}
async function build(mode='original'){
  const trial=mode==='perspective',refine=mode==='side';
  if(busy || editing || $('submit').disabled)return;
  if((trial && !angleTrial.original) || (refine && !sideTrial.original))return;
  const comparison=refine?sideTrial.snapshot(projectionView):null;
  exampleSequence++;
  const job=fitJob=new AbortController();
  busy=true;ready();
  if(refine){
    sideTrial.summary.textContent='正在調整輪廓並複核 19 項網格尺寸…';
  }else{
    tab('model');status('正在對齊兩張剪影並量測網格…');
    $('waiting').hidden=false;$('waiting').innerHTML='<i></i> 建立模型中';
  }
  const body=new FormData();
  if(trial)body.append('perspective','true');
  if(refine)body.append('refine_side','true');
  body.append('height',$('height').value); body.append('weight',$('weight').value);
  try{
    for(const v of views){
      const blob=await toBlob(photos[v].mask);
      if(job!==fitJob)return;
      body.append(v,blob,v+'.png');
      body.append(v+'_source',photos[v].source);
      body.append(v+'_multiple',String(photos[v].multiple));
    }
    const out=await api('/api/fit',body,job.signal);
    if(job!==fitJob)return;
    if(refine){
      if(!sideTrial.accept(out))return;
    }else{
      angleTrial.accept(out,trial);
      sideTrial.offer(out);
    }
    showResult(out,trial,comparison);
  } catch(err){
    if(job!==fitJob)return;
    status(err.message,'error');
    if(trial)angleTrial.summary.textContent=err.message+' 目前保留原模型。';
    if(refine)sideTrial.summary.textContent=err.message+' 目前保留原模型。';
    if(!current && template)openObject(template);
  }
  finally{
    if(job===fitJob){fitJob=null;busy=false;ready();$('waiting').hidden=true;}
  }
}
$('form').onsubmit=e=>{
  e.preventDefault();
  return build();
};
angleTrial.button.onclick=()=>{
  if(busy || editing || !current)return;
  const other=angleTrial.other(current);
  if(!other)return build('perspective');
  showResult(other,true);
  ready();
};

sideTrial.button.onclick=()=>{
  if(busy || editing || !current)return;
  const other=sideTrial.other(current);
  if(!other)return build('side');
  showResult(other,false,sideTrial.snapshot(projectionView));
  ready();
};

function releaseDownload(url){
  if(downloads.delete(url))URL.revokeObjectURL(url);
}
function download(key,mime,source=current,base='GNM-Body-Fit'){
  if(!source)return;
  const url=URL.createObjectURL(new Blob([BodyViewer.decode(source[key])],{type:mime}));
  downloads.add(url);
  const version=source.data.diagnostics.perspective?.applied?'-perspective':source.data.diagnostics.side_refinement?.applied?'-refined':'';
  const link=document.createElement('a');link.href=url;link.download=base+version+'.'+key;link.click();
  setTimeout(()=>releaseDownload(url),30000);
}
$('zip').onclick=()=>download('zip','application/zip');
$('glb').onclick=()=>download('glb','model/gltf-binary');
$('keep-result').onclick=()=>{
  if(!current || sample || busy)return;
  retake.keep(current,photos);ready();
  $('retake').scrollIntoView({block:'nearest',behavior:'smooth'});
  $('retake-upload').focus({preventScroll:true});
};
$('download-before').onclick=()=>download('zip','application/zip',retake.before,'GNM-Body-Fit-previous');
$('end-retake').onclick=()=>{retake.clear();ready();};
$('retake-upload').onclick=()=>{
  $('front-box').scrollIntoView({block:'center',behavior:'smooth'});
  $('front-drop').focus({preventScroll:true});
};
each('[data-tab]',b=>b.onclick=()=>tab(b.dataset.tab));
each('[data-key]',b=>b.onclick=()=>{
  tab('model');
  const key=b.dataset.key;
  selectTape(viewer.active===key?'main':key);
});
each('[data-pose]',b=>b.onclick=()=>viewer.view(b.dataset.pose));
$('tapes').onclick=()=>selectTape(viewer.active==='none'?'main':'none');
$('zoomin').onclick=()=>viewer.zoomBy(1.23);
$('zoomout').onclick=()=>viewer.zoomBy(1/1.23);
$('reset').onclick=()=>{viewer.view('angle');selectTape('main');};
$('guide').onclick=()=>$('instructions').showModal();
each('[data-close]',b=>b.onclick=()=>b.closest('dialog').close());

const area=$('paint-area'), paintCtx=area.getContext('2d',{willReadFrequently:true});
const viewport=$('paint-viewport'), ring=$('brush-ring');
const boundaryBox=$('boundary-box'), editNote=$('edit-note'), defaultNote=language.source(editNote);
const factors=[1,1.5,2,3,4,6];
// This frame lives entirely outside both canvases. It refers only to the
// selected matte, so drawing a stroke retires it along with the gap preview.
function showBoundary(){
  const {boundary,focusing,checking,working,preview}=editing;
  const button=$('boundary');
  button.hidden=!boundary || checking;
  button.disabled=working;
  button.setAttribute('aria-pressed',focusing);
  const alternative=photos[editing.v]?.alternative;
  const note=editing.reframing?'保留完整高度，減少左右背景後重新去背中…'
    :!focusing && !checking && alternative && editing.basis===alternative.info
      ?'正在看橫拍重算版。可切換全圖去背，對照原圖後再套用。'
    :!focusing && !checking && !$('reframe').hidden
      ?'綠色是保留區。「橫拍重算」會減少兩側背景，再去背一次。'
    :button.hidden?defaultNote:focusing
    ?preview?'正在查看原圖。按「返回剪影」繼續比對框內輪廓。'
            :'框內的去背邊界較模糊。請對照原圖，只修正可見的輪廓。'
    :'綠色是保留區。按「查邊界」放大去背較模糊處，對照原圖。';
  if(editNote.textContent!==note)editNote.textContent=note;
  boundaryBox.hidden=button.hidden || !focusing || preview;
  if(boundaryBox.hidden)return;
  const [x,y,w,h]=boundary;
  const sx=area.clientWidth/area.width,sy=area.clientHeight/area.height;
  boundaryBox.style.left=area.offsetLeft+x*sx+'px';
  boundaryBox.style.top=area.offsetTop+y*sy+'px';
  boundaryBox.style.width=w*sx+'px';boundaryBox.style.height=h*sy+'px';
}
function updateEditorControls(){
  const {tool,preview,history,working,zoom,v,gaps,checking}=editing;
  $('edit-title').textContent='修正'+names[v]+'剪影';
  for(const id of ['paint','erase','pan']){
    $(id).setAttribute('aria-pressed', !preview && (checking?'pan':tool)===id);
    $(id).disabled=working || checking;
  }
  $('gap-tools').hidden=!gaps?.length;
  $('gap-note').textContent=!gaps?.length?'':checking
    ?'橘色是待補區。放大對照原圖，若有真正的背景，請取消並用筆刷修正。'
    :'側面軀幹有細縫。只修補原圖可見、去背時遺漏的部分。';
  $('gap-preview').hidden=checking;
  $('gap-accept').hidden=$('gap-cancel').hidden=!checking;
  $('gap-accept').disabled=working || preview;
  $('gap-preview').disabled=working;
  $('compare-photo').setAttribute('aria-pressed',preview);
  $('compare-photo').textContent=preview?'返回剪影':'查看原圖';
  $('brush').disabled=working || checking || preview || tool==='pan';
  $('undo').disabled=working || checking || !history.length;
  $('apply').disabled=$('original').disabled=working || checking;
  $('inspect-area').disabled=working;
  $('paint-smaller').disabled=zoom===0;
  $('paint-larger').disabled=zoom===factors.length-1;
  $('paint-fit').textContent=factors[zoom]+'×';
  viewport.classList.toggle('moving', preview || checking || tool==='pan');
  if($('brush').disabled)ring.hidden=true;
  showMatteChoices();showBoundary();
}
function tool(id){
  if(!editing || editing.working)return;
  const redraw=editing.preview;
  editing.tool=id;editing.preview=false;
  if(redraw)renderEditor();
  updateEditorControls();
}
for(const id of ['paint','erase','pan'])$(id).onclick=()=>tool(id);
$('compare-photo').onclick=()=>{
  editing.preview=!editing.preview;
  updateEditorControls();renderEditor();
};
function sizeEditor(zoom,reset=false){
  if(!editing)return;
  // Scale only the display. All edits and undo states use the original mask grid.
  const frame=viewport.getBoundingClientRect(), before=area.getBoundingClientRect();
  const centre=(a,b,k)=>reset ? .5 : Math.min(1,Math.max(0,(a+k/2-b[0])/b[1]));
  const u=centre(frame.left,[before.left,before.width],viewport.clientWidth);
  const v=centre(frame.top,[before.top,before.height],viewport.clientHeight);
  editing.zoom=Math.max(0,Math.min(factors.length-1,zoom));
  const scale=Math.min(frame.width/area.width,frame.height/area.height)*factors[editing.zoom];
  area.style.width= Math.max(1,Math.floor(area.width*scale))+'px';
  area.style.height=Math.max(1,Math.floor(area.height*scale))+'px';
  viewport.scrollLeft=area.clientWidth*u-viewport.clientWidth/2;
  viewport.scrollTop=area.clientHeight*v-viewport.clientHeight/2;
  ring.hidden=true;
  updateEditorControls();
}
function focusBoundary(){
  const [x,y,w,h]=editing.boundary;
  const frame=viewport.getBoundingClientRect();
  const fit=Math.min(frame.width/area.width,frame.height/area.height);
  const scale=.88*Math.min(frame.width/w,frame.height/h)/fit;
  let zoom=0;
  while(zoom+1<factors.length && factors[zoom+1]<=scale)zoom++;
  sizeEditor(zoom,true);
  viewport.scrollLeft=area.clientWidth*(x+w/2)/area.width-viewport.clientWidth/2;
  viewport.scrollTop=area.clientHeight*(y+h/2)/area.height-viewport.clientHeight/2;
}
$('boundary').onclick=()=>{
  if(!editing?.boundary || editing.working || editing.checking)return;
  editing.focusing=!editing.focusing;
  editing.tool='pan';
  if(editing.preview){editing.preview=false;renderEditor();}
  if(editing.focusing)focusBoundary();
  else sizeEditor(0,true);
};
// Find the chosen region in the current mask without uploading or changing any
// pixels. These approximate positions only control the magnifier, never a tape.
$('inspect-area').onchange=e=>{
  const part=e.target.value;e.target.value='';
  if(!part || !editing || editing.working)return;
  editing.focusing=false;
  const {mask,ctx}=editing,w=mask.width,h=mask.height;
  const pixels=ctx.getImageData(0,0,w,h).data;
  const minimum=Math.max(2,Math.round(h*.003));
  const edges=(a,b,step)=>{
    for(let y=a;y!==b;y+=step){
      let n=0;
      for(let x=0,k=y*w*4;x<w;++x,k+=4){
        if(pixels[k]>=128 && ++n>=minimum)return y;
      }
    }
    return null;
  };
  const top=edges(0,h,1),bottom=edges(h-1,-1,-1);
  if(top==null || bottom<=top){sizeEditor(0,true);return;}
  const height=bottom+1-top;
  const fraction={head:.03,chest:.29,waist:.40,hip:.49,feet:.97}[part];
  const target=top+height*fraction;
  let left=w,right=-1;
  for(let y=Math.max(top,Math.floor(target-.05*height));y<=Math.min(bottom,target+.05*height);++y){
    for(let x=0,k=y*w*4;x<w;++x,k+=4){
      if(pixels[k]>=128){left=Math.min(left,x);right=Math.max(right,x);}
    }
  }
  const center=right>=left?(left+right+1)/2:w/2;
  const frame=viewport.getBoundingClientRect();
  const fit=Math.min(frame.width/w,frame.height/h);
  const across=part==='head'?.25:part==='feet'?Math.max(.30,(right-left+1)/height+.06):.35;
  const scale=Math.min(frame.width/across,frame.height/.24)/(height*fit);
  let zoom=1;
  while(zoom+1<factors.length && factors[zoom+1]<=scale)zoom++;
  sizeEditor(zoom,true);
  viewport.scrollLeft=area.clientWidth*(center/w)-viewport.clientWidth/2;
  viewport.scrollTop=area.clientHeight*(target/h)-viewport.clientHeight/2;
};
$('paint-smaller').onclick=()=>sizeEditor(editing.zoom-1);
$('paint-larger').onclick=()=>sizeEditor(editing.zoom+1);
$('paint-fit').onclick=()=>{editing.focusing=false;sizeEditor(0,true);};
window.addEventListener('resize',()=>{
  if(editing?.focusing)focusBoundary();
  else if(editing)sizeEditor(editing.zoom);
});
async function edit(v){
  const item=photos[v];
  if(!item || busy || editing)return;
  exampleSequence++;
  try{
    const image=await decodedImage(item.src);
    if(item!==photos[v] || busy || editing)return;
    const mask=canvasFor(item.mask.width,item.mask.height);
    const ctx=mask.getContext('2d',{willReadFrequently:true});
    ctx.drawImage(item.mask,0,0);
    area.width=mask.width;area.height=mask.height;
    // Cache one oriented, scaled copy, including a neutral backdrop for alpha inputs.
    paintCtx.fillStyle='#e0e6e7';paintCtx.fillRect(0,0,area.width,area.height);
    paintCtx.drawImage(image,0,0,area.width,area.height);
    const original=paintCtx.getImageData(0,0,area.width,area.height);
    const gaps=v==='side' && item.source!=='edited'?item.gaps:null;
    const basis=item.source==='edited'?null:item.alternative?.info.source===item.source
      ?item.alternative.info:item.originalInfo;
    $('editor').classList.toggle('has-gaps',v==='side' && !!(item.gaps?.length || item.originalInfo.gaps?.length));
    editing={v,mask,ctx,original,history:[],zoom:0,tool:'paint',preview:false,working:false,
             gaps,checking:false,boundary:basis?.boundary || null,focusing:false,basis};
    $('editor').showModal();sizeEditor(0,true);renderEditor();
  } catch{if(item===photos[v])status('瀏覽器無法預覽這張照片，請換成 JPEG 或 PNG。','error');}
}
function renderEditor(){
  const {original,mask,ctx,preview}=editing;
  if(preview){paintCtx.putImageData(original,0,0);return;}
  const w=mask.width,h=mask.height;
  const back=paintCtx.createImageData(w,h),pixels=original.data;
  const ink=ctx.getImageData(0,0,w,h).data;
  for(let i=0;i<ink.length;i+=4){
    if(ink[i]>=128){
      back.data[i]=pixels[i]*.54;back.data[i+1]=pixels[i+1]*.54+98;back.data[i+2]=pixels[i+2]*.54+75;
    }else{
      back.data[i]=pixels[i]*.68;back.data[i+1]=pixels[i+1]*.68;back.data[i+2]=pixels[i+2]*.68;
    }
    back.data[i+3]=255;
  }
  paintCtx.putImageData(back,0,0);
  if(editing.checking)paintGaps(paintCtx,editing.gaps,'#ff8b1a');
}
// A proposal is tied to the original, unedited mask. Never include preview
// pixels in a fit or write over a brush edit. Approving is one undoable step.
function paintGaps(ctx,gaps,colour){
  ctx.fillStyle=colour;
  for(const [y,left,right] of gaps)ctx.fillRect(left,y,right-left,1);
}
function inspectGaps(checking){
  if(!editing?.gaps?.length || editing.working)return;
  editing.preview=false;editing.checking=checking;editing.focusing=false;
  updateEditorControls();renderEditor();
}
$('gap-preview').onclick=()=>inspectGaps(true);
$('gap-cancel').onclick=()=>inspectGaps(false);
$('gap-accept').onclick=()=>{
  if(!editing?.checking || editing.preview || editing.working)return;
  const {ctx,gaps}=editing;
  editing.checking=false;
  remember();
  paintGaps(ctx,gaps,'white');
  renderEditor();
};
function remember(){
  const {ctx,mask,history}=editing;
  // A single byte per pixel, with a bounded undo stack.
  const pix=ctx.getImageData(0,0,mask.width,mask.height).data;
  const copy=new Uint8Array(pix.length/4);
  for(let j=0;j<copy.length;++j)copy[j]=pix[4*j];
  history.push({copy,gaps:editing.gaps,boundary:editing.boundary,basis:editing.basis});
  editing.basis=null;
  if(history.length>8)history.shift();
  editing.gaps=null;editing.boundary=null;editing.focusing=false;
  $('edit-error').textContent='';
  updateEditorControls();
}
function position(e) {
  const rect=area.getBoundingClientRect();
  return [(e.clientX-rect.left)*area.width/rect.width,(e.clientY-rect.top)*area.height/rect.height];
}
function stroke(e){
  const {ctx,last,tool}=editing;
  const end=position(e),size=+$('brush').value*area.width/area.clientWidth;
  ctx.strokeStyle=ctx.fillStyle=tool==='paint'?'white':'black';
  ctx.lineWidth=size;ctx.lineCap='round';
  ctx.beginPath();ctx.moveTo(...last);ctx.lineTo(...end);ctx.stroke();
  ctx.beginPath();ctx.arc(...end,size/2,0,Math.PI*2);ctx.fill();
  editing.last=end;
  if(!editing.raf)editing.raf=requestAnimationFrame(()=>{if(editing){editing.raf=0;renderEditor();}});
}
viewport.onpointerdown=e=>{
  if(!editing || !e.isPrimary || editing.working || e.button!==0 || e.target===viewport)return;
  if(editing.tool==='pan' || editing.preview || editing.checking){
    viewport.setPointerCapture(e.pointerId);
    editing.drag=[e.clientX,e.clientY,viewport.scrollLeft,viewport.scrollTop];
  } else if(e.target===area){
    viewport.setPointerCapture(e.pointerId);
    remember();editing.last=position(e);stroke(e);
  }
};
viewport.onpointermove=e=>{
  if(!editing || !e.isPrimary || editing.working)return;
  const d=editing.drag;
  if(d){
    viewport.scrollLeft=d[2]+d[0]-e.clientX;
    viewport.scrollTop=d[3]+d[1]-e.clientY;
    return;
  }
  if(editing.last)stroke(e);
  if(!$('brush').disabled && e.pointerType!=='touch'){
    const rect=area.parentNode.getBoundingClientRect();
    ring.style.left=e.clientX-rect.left+'px';ring.style.top=e.clientY-rect.top+'px';
    ring.style.width=ring.style.height=$('brush').value+'px';
    ring.hidden=false;
  }
};
viewport.onpointerleave=()=>{ring.hidden=true;};
viewport.onlostpointercapture=()=>{if(editing)editing.last=editing.drag=null;};
$('undo').onclick=()=>{
  const {ctx,mask,history}=editing;
  if(!history.length)return;
  const {copy,gaps,boundary,basis}=history.pop(),img=ctx.createImageData(mask.width,mask.height);
  editing.gaps=gaps;editing.boundary=boundary;editing.focusing=false;editing.basis=basis;
  if(editing.v==='side')$('editor').classList.toggle('has-gaps',!!gaps?.length);
  for(let j=0;j<copy.length;++j){
    img.data[4*j]=img.data[4*j+1]=img.data[4*j+2]=copy[j];img.data[4*j+3]=255;
  }
  ctx.putImageData(img,0,0);editing.preview=false;
  $('edit-error').textContent='';updateEditorControls();renderEditor();
};
// Keep both masks aligned with the same original photo. This only changes the
// editing canvas. The accepted model survives a cancelled preview or full undo.
function showMatteChoices(){
  const {v,basis,working,checking,reframing}=editing;
  const item=photos[v];
  if(!item)return; // The close event can follow pagehide or a cleared workspace.
  const available=!!(basis && (item.wideInput || item.alternative));
  const full=$('original'),other=$('reframe');
  $('matte-choices').classList.toggle('available',available);
  full.textContent=available?'全圖去背':'還原去背';
  if(available)full.setAttribute('aria-pressed',basis===item.originalInfo);
  else full.removeAttribute('aria-pressed');
  other.hidden=!available;
  other.setAttribute('aria-pressed',available && basis===item.alternative?.info);
  other.disabled=working || checking;
  other.textContent=reframing?'重算中…':'橫拍重算';
}
function setDraft(image,info){
  if(editing.basis===info)return;
  remember();
  editing.ctx.drawImage(image,0,0);
  editing.basis=info;editing.boundary=info.boundary;
  editing.preview=false;
  if(editing.v==='side'){
    editing.gaps=info.gaps;
    $('editor').classList.toggle('has-gaps',!!info.gaps?.length);
  }
  updateEditorControls();renderEditor();
}
$('original').onclick=()=>{
  if(!editing || editing.working || editing.checking)return;
  const item=photos[editing.v];
  setDraft(item.initial,item.originalInfo);
};
$('reframe').onclick=async()=>{
  const active=editing;
  if(!active?.basis || active.working || active.checking)return;
  const item=photos[active.v];
  if(item.alternative){
    setDraft(item.alternative.image,item.alternative.info);
    return;
  }
  if(!item.wideInput)return;
  active.reframing=active.working=true;
  $('edit-error').textContent='';
  updateEditorControls();
  const stillOpen=()=>editing===active && $('editor').open && photos[active.v]===item;
  try{
    // Use the original bytes, including the original orientation, rather than
    // the browser preview. The local service repeats both passes in memory.
    const form=new FormData();
    form.append('image',item.wideInput,'photo');
    form.append('view',active.v);form.append('mode','reframe');
    active.job=new AbortController();
    const data=await api('/api/segment',form,active.job.signal);
    if(!stillOpen())return;
    if(data.reframe_status){
      item.wideInput=null;
      $('edit-error').textContent=data.reframe_status==='identical'
        ?'兩次去背結果相同，已保留原剪影。'
        :'重算後的輪廓不完整或變動太大。已保留原剪影，請對照原圖。';
      return;
    }
    const image=await decodedImage(png(data.mask));
    if(!stillOpen())return;
    if(image.width!==active.mask.width || image.height!==active.mask.height ||
       data.source!=='ppmattingv2_reframed')throw Error('無法對齊兩版剪影，已保留原剪影。');
    const info=maskInfo(data,data.source);
    item.alternative={image,info};item.wideInput=null;
    setDraft(image,info);
  }catch(err){
    if(stillOpen())$('edit-error').textContent=err.message;
  }finally{
    if(stillOpen()){
      active.reframing=active.working=false;
      active.job=null;updateEditorControls();
    }
  }
};
function sameMask(a,b){
  // Compare the actual foreground, including after undo and component cleanup.
  // The undo stack is capped, so its length alone cannot detect a change.
  if(a.width!==b.width || a.height!==b.height)return false;
  for(let i=0;i<a.data.length;i+=4)if(a.data[i]!==b.data[i])return false;
  return true;
}
$('apply').onclick=async()=>{
  const active=editing;
  const {v,ctx,mask}=active;
  const item=photos[v];
  active.working=true;updateEditorControls();
  try{
    const pixels=ctx.getImageData(0,0,mask.width,mask.height);
    for(let i=0;i<pixels.data.length;i+=4){
      pixels.data[i]=pixels.data[i+1]=pixels.data[i+2]=pixels.data[i]>=128?255:0;
    }
    const previous=item.mask.getContext('2d').getImageData(0,0,mask.width,mask.height);
    if(sameMask(pixels,previous)){$('editor').close();return;}
    // Leave the working mask untouched if the server rejects the edit.
    const confirmed=canvasFor(mask.width,mask.height);
    const check=confirmed.getContext('2d',{willReadFrequently:true});
    check.putImageData(pixels,0,0);
    const blob=await toBlob(confirmed);
    if(editing!==active || !$('editor').open)return;
    const input=new FormData();input.append('image',blob,v+'.png');
    input.append('mode','mask');input.append('view',v);
    active.job=new AbortController();
    const data=await api('/api/segment',input,active.job.signal);
    const cleaned=await decodedImage(png(data.mask));
    if(editing!==active || !$('editor').open || item!==photos[v])return;
    ctx.drawImage(cleaned,0,0);
    const result=ctx.getImageData(0,0,mask.width,mask.height);
    if(sameMask(result,previous)){$('editor').close();return;}
    let info=maskInfo(data,'edited');
    for(const version of [{image:item.initial,info:item.originalInfo},item.alternative]){
      if(!version)continue;
      check.drawImage(version.image,0,0);
      if(sameMask(result,check.getImageData(0,0,mask.width,mask.height))){
        info=version.info;
        break;
      }
    }
    exampleSequence++;invalidate();
    Object.assign(item,{mask},info);
    if(sample?.kind==='real'){
      sample.silhouettes=true;views.filter(key=>photos[key]).forEach(thumb);
    }else thumb(v);
    $('editor').close();ready();showWarnings();
    if(!$('status').textContent)status('剪影已更新，請重新建立模型。','ok');
  } catch(err){
    if(editing===active && $('editor').open)$('edit-error').textContent=err.message;
  } finally{
    if(editing===active && $('editor').open){editing.working=false;updateEditorControls();}
  }
};
$('editor').onclose=()=>{
  editing?.job?.abort();
  if(editing?.raf)cancelAnimationFrame(editing.raf);
  editing=null;area.width=1;area.height=1;
  $('editor').classList.remove('has-gaps');
  boundaryBox.hidden=true;boundaryBox.removeAttribute('style');
  $('boundary').hidden=true;$('boundary').setAttribute('aria-pressed',false);
  editNote.textContent=defaultNote;
  $('reframe').hidden=true;$('reframe').setAttribute('aria-pressed',false);
  $('original').textContent='還原去背';$('original').removeAttribute('aria-pressed');
  $('matte-choices').classList.remove('available');
  $('gap-tools').hidden=true;$('gap-note').textContent='';
  ring.hidden=true;$('edit-error').textContent='';
};
initial();ready();
language.onChange=()=>{if(!$('overlay').hidden)projectionView.draw();};
