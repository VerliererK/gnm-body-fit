// Included only in the dedicated public demonstration, never in individual reports.
const comparison=payload.comparison;
document.title='GNM Body Fit · 真人剪影與掃描標註';
const pair=document.createElement('details');
pair.id='input-pair';
const heading=document.createElement('summary');
heading.textContent='查看這組真人剪影與模型投影';
const overlay=new Image();
overlay.alt='灰色為原始正面、側面剪影，綠色為模型軀幹投影';
const caption=document.createElement('p');
caption.textContent='灰色為原始剪影，綠色為模型軀幹投影。輪廓貼近時仍可能有圍度誤差。';
pair.append(heading,caption,overlay);
get('warnings').after(pair);
const modes=document.querySelectorAll('[data-input]');
function compare(variant){
  const scores=get('references');
  scores.replaceChildren();
  let sum=0;
  for(const [key,reference] of Object.entries(comparison.reference)){
    const row=document.createElement('tr');
    const name=document.createElement('th'),locate=document.createElement('button');
    name.scope='row';
    locate.textContent=payload.labels[key];
    locate.onclick=()=>{
      select(key);
      if(innerWidth<=780)get('section-info').scrollIntoView({block:'start'});
    };
    name.append(locate);row.append(name);
    const diff=metrics[key]-reference;
    sum+=Math.abs(diff);
    for(const value of [metrics[key].toFixed(2),reference.toFixed(2),(diff>0?'+':'')+diff.toFixed(2)]){
      const cell=document.createElement('td');
      cell.textContent=value;row.append(cell);
    }
    scores.append(row);
  }
  const label=variant==='both'?'身高＋體重':'僅身高';
  get('delta').textContent=label+' · 三圍平均絕對誤差 '+(sum/3).toFixed(2)+' cm';
  modes.forEach(b=>b.setAttribute('aria-pressed',b.dataset.input===variant));
  overlay.src='data:image/png;base64,'+comparison.overlays[variant];
}
modes.forEach(b=>b.onclick=()=>{
  if(b.getAttribute('aria-pressed')==='true')return;
  const variant=b.dataset.input;
  display(variant==='height'?comparison.height:payload);
  compare(variant);
});
compare('both');
