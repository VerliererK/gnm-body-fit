// Post-fit verification in standalone exports only. Never mutate the fit or send measurements.
(()=>{
  const panel=get('tape-check'), waist=get('tape-waist-kind'), fields=get('tape-fields');
  const result=get('tape-result'), error=get('tape-error'), rows=get('tape-rows');
  const summary=get('tape-mean'), inputs=fields.querySelectorAll('input');
  const sites=['chest','waist','hip'];
  const slider=viewer.slider;
  let showedLevel=false;
  const back=document.createElement('button');
  back.id='tape-back';back.textContent='返回實測核對';back.hidden=true;
  document.querySelector('.viewer-panel').append(back);
  const available=viewer.torso.length>0;
  if(!available)fields.querySelectorAll('[id^="level-"]').forEach(el=>el.disabled=true);
  get('tape-limits').textContent=available?
    '這個模型可核對的離地高度為 '+slider.min+' 到 '+slider.max+' cm，請記到小數第一位。':
    '這個模型只提供自動選位，無法核對指定高度。';
  function clearResult(){
    if(showedLevel){
      // A measured height can also be present in the ruler, its accessible
      // name, and the active section. Replace all three with a model level.
      const selected=viewer.active;
      slider.value=String(data.section_heights_cm.waist);
      slider.oninput();
      select(selected==='slice'?'main':selected);
      showedLevel=false;
    }
    result.hidden=true;rows.replaceChildren();summary.textContent='';error.textContent='';
    back.hidden=true;
    for(const el of inputs)el.removeAttribute('aria-invalid');
  }
  function reset(){
    clearResult();waist.selectedIndex=0;
    for(const el of inputs)el.value='';
  }
  function reject(el,message){
    error.textContent=message;el.setAttribute('aria-invalid','true');el.focus();
  }
  function decimal(el){
    const value=el.value.trim().normalize('NFKC').replace(',','.');
    if(!value)return null;
    return /^(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)$/.test(value)?Number(value):NaN;
  }
  function node(tag,content){
    const el=document.createElement(tag);
    if(content!=null)el.textContent=content;
    return el;
  }
  function location(item,fixed){
    const button=node('button');
    const title=fixed?'同高度':'自動選位';
    const height=fixed?item.level:data.section_heights_cm[item.key];
    const circumference=fixed?item.same:item.model;
    const delta=circumference-item.tape;
    const signed=(delta>=.005?'+':delta<=-.005?'−':'')+Math.abs(delta).toFixed(2);
    button.append(node('span',title+' · 離地 '+height.toFixed(1)+' cm'),
      node('b',circumference.toFixed(2)+' cm'),node('strong','差 '+signed+' cm'));
    button.setAttribute('aria-label','查看'+item.label+'的'+button.textContent);
    button.onclick=()=>{
      if(fixed){
        showedLevel=true;
        slider.value=String(height);viewer.ruler.open=true;slider.oninput();
      }else select(item.key);
      back.hidden=false;
      const canvas=document.querySelector('.scene canvas');
      canvas.focus({preventScroll:true});
      canvas.scrollIntoView({block:'center'});
    };
    return button;
  }
  function render(items){
    const mean=(entries,key)=>(entries.reduce((sum,t)=>sum+Math.abs(t[key]-t.tape),0)/entries.length).toFixed(2);
    const matched=items.filter(t=>t.level!==null);
    summary.append(node('span','自動選位 · '+items.length+' 處平均絕對差 '+mean(items,'model')+' cm'));
    if(matched.length){
      const label=matched.length===items.length?'同高度':'有記錄高度的 '+matched.length+' 處';
      const value=matched.length===items.length?mean(matched,'same'):
        '自動 '+mean(matched,'model')+' cm，同高 '+mean(matched,'same');
      summary.append(node('span',label+' · '+value+' cm'));
    }
    for(const t of items){
      const card=node('div'),heading=node('h3');card.className='tape-site';
      heading.append(node('span',t.label),node('span','實測 '+t.tape.toFixed(2)+' cm'));
      card.append(heading,location(t,false));
      if(t.level!==null)card.append(location(t,true));
      rows.append(card);
    }
    result.hidden=false;
    if(result.getBoundingClientRect().bottom>innerHeight)result.scrollIntoView({block:'nearest'});
  }
  function verify(){
    clearResult();
    let previous=metrics.height;
    const items=[];
    for(const site of sites){
      const key=site==='waist'?waist.value:site, label=payload.labels[key];
      const field=get('tape-'+site),levelField=get('level-'+site);
      const value=decimal(field),level=levelField.disabled?null:decimal(levelField);
      if(value===null && level===null)continue;
      if(!(value>0))return reject(field,'請填寫'+label+'的實測圍度，單位為 cm。');
      let same=null;
      if(level!==null){
        if(!Number.isFinite(level) || level<+slider.min || level>+slider.max || !Number.isInteger(level*10))
          return reject(levelField,'請輸入 '+slider.min+' 到 '+slider.max+' cm 之間的離地高度，最多一位小數。');
        if(level>=previous)return reject(levelField,'請檢查高度。胸圍應比腰圍高，腰圍應比臀圍高。');
        previous=level;
        const section=viewer.sectionAt(level);
        if(!section || !Number.isFinite(section.girth_cm))return reject(levelField,'無法取得該高度的截面。請確認紀錄，或留空只比對自動選位。');
        same=section.girth_cm;
      }
      items.push({key,label,tape:value,level,model:metrics[key],same});
    }
    if(!items.length)return reject(get('tape-chest'),'請至少填寫一個部位的實測圍度。');
    render(items);
  }
  fields.addEventListener('input',clearResult);
  waist.addEventListener('change',clearResult);
  fields.addEventListener('keydown',e=>{
    if(e.key==='Enter' && !e.isComposing && e.target.tagName==='INPUT'){e.preventDefault();verify();}
  });
  back.onclick=()=>{
    panel.open=true;get('tape-run').focus({preventScroll:true});
    result.scrollIntoView({block:'center'});
  };
  get('tape-run').onclick=verify;
  get('tape-reset').onclick=()=>{reset();get('tape-chest').focus();};
  addEventListener('pagehide',()=>{reset();panel.open=false;});
  addEventListener('pageshow',e=>{if(e.persisted)reset();});
  reset();
})();
