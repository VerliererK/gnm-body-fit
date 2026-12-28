'use strict';
function renderWeightCheck(data) {
  const panel=document.getElementById('weight-check');
  const result=data?.diagnostics?.weight_check;
  const mean=panel.querySelector('#weight-effect');
  const note=panel.querySelector('#weight-note');
  const table=panel.querySelector('table');
  const available=result?.review!=null;
  const format=x=>Math.abs(x)<0.005?'0.00':x.toFixed(2);
  panel.hidden=!result;
  panel.open=!!result?.message;
  panel.classList.toggle('review',panel.open);
  note.hidden=!result?.message;
  note.textContent=result?.message||'';
  table.hidden=!available;
  for(const text of panel.querySelectorAll('.weight-body p:not(#weight-note)'))text.hidden=!available;
  mean.textContent=available?'三圍平均變動 '+format(result.mean_absolute_change_cm)+' cm':result?'無法比較':'';
  for (const row of panel.querySelectorAll('[data-site]')) {
    const [before,after,delta]=row.querySelectorAll('td');
    if(!available){
      before.textContent=after.textContent=delta.textContent='';
      continue;
    }
    const site=row.dataset.site;
    const change=result.weighted_minus_blank_cm[site];
    before.textContent=format(result.without_weight_cm[site]);
    after.textContent=format(data.measurements_cm[site]);
    delta.textContent=(change>=0.005?'+':'')+format(change);
  }
}
