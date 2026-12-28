'use strict';

// Keep the live mesh, editor and photos in place when switching language.
// Localize text nodes and accessible labels only. Never touch form values,
// the embedded model, URLs, API responses or downloads.
const language = (() => {
  const toggle = document.getElementById('language');
  const labels = ['aria-label', 'aria-valuetext', 'title', 'alt'];
  const originals = new WeakMap();
  const chinese = /[、\u3400-\u9fff]/;
  let en = false;

  // Composite UI strings contain measurements or multiple API warnings.
  const fragments = {
    ...english,
    '正面照｜':'Front photo · ', '側面照｜':'Side photo · ',
    '三圍平均變動':'Mean change', '身高＋體重':'Height + weight', '僅身高':'Height only',
    '左側四段平均絕對差':'Mean limb error', '三圍平均絕對誤差':'Mean girth error',
    '下腹部':'Lower abdomen', '腰部最細處':'Narrowest waist',
    '離地約':'Height ≈', '，每格':' in steps of', '公分，圍度':'cm, girth ',
    '公分':'cm', '請輸入 ':'Enter a height from ', ' 到 ':' to ',
    ' 之間的高度，間隔 ':' in steps of ', '。':'.',
    '下載使用目前的':'Download selection · ', '。兩版在 ':' — Across ',
    ' 個相同高度的周長最多相差 ':' levels, girth changed by up to ',
    '。曲線較貼合，實際深度和周長仍可能偏差更大。':'. A closer profile can still yield larger measurement errors.',
    '綜合模型間的分歧與輪廓偏差，':'Based on model agreement and outline fit, the ',
    '的指標較低。請先核對兩組的站姿與剪影。指標較低仍可能量得更不準，尺寸變動也無法當作實際誤差。':
      ' fit scored lower. Check both poses and masks. A lower score does not guarantee better accuracy.',
    '找不到原版範例，請確認 examples/':'Check the original example files in examples/'
  };
  for(const view of ['正面','側面']){
    for(const [site,part] of [['頭頂','head'],['腳底','feet'],['頭頂和腳底','head and feet']]){
      fragments[view+'剪影的'+site+'可能不完整。請對照原圖，補回看得見的部分。若原圖也有缺漏，建議重拍。'] =
        english[view]+' mask · Check the '+part+'. Restore visible pixels or retake if cropped.';
    }
  }
  const keys=Object.keys(fragments).sort((a,b)=>b.length-a.length);
  const pattern=new RegExp(keys.map(s=>s.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')).join('|'),'g');
  function text(raw){
    if(!en || !chinese.test(raw))return raw;
    return raw.replace(pattern, key=>fragments[key]);
  }
  function render(node,attr){
    const value=attr?node.getAttribute(attr):node.data;
    if(value==null)return;
    const saved=originals.get(node);
    const old=saved?.get(attr);
    const raw=old && old.output===value ? old.raw : value;
    if(!chinese.test(raw)){
      saved?.delete(attr);
      return;
    }
    const output=text(raw);
    if(!saved)originals.set(node,new Map());
    originals.get(node).set(attr,{raw,output});
    if(output===value)return;
    if(attr)node.setAttribute(attr,output);
    else node.data=output;
  }
  function visit(root){
    if(root===toggle || root.parentElement===toggle)return;
    if(root.nodeType===Node.TEXT_NODE){
      if(!root.parentElement?.matches('script,style'))render(root,null);
      return;
    }
    if(root.nodeType!==Node.ELEMENT_NODE || root.matches('script,style'))return;
    for(const attr of labels)if(root.hasAttribute(attr))render(root,attr);
    for(const child of root.childNodes)visit(child);
  }
  const observer=new MutationObserver(records=>{
    for(const item of records){
      if(item.type==='attributes')render(item.target,item.attributeName);
      else if(item.type==='childList')item.addedNodes.forEach(visit);
      else visit(item.target);
    }
  });
  function apply(englishMode){
    observer.disconnect();
    en=englishMode;
    document.documentElement.lang=en?'en':'zh-Hant';
    toggle.lang=en?'zh-Hant':'en';
    toggle.textContent=en?'繁體中文':'English';
    visit(document.documentElement);
    if(en)observer.observe(document.documentElement,{
      subtree:true,childList:true,characterData:true,attributeFilter:labels
    });
  }
  const url=new URL(location.href);
  apply((url.searchParams.get('lang')||document.documentElement.lang)==='en');
  toggle.onclick=()=>{
    apply(!en);
    language.onChange?.();
    if(location.protocol!=='file:'){
      url.searchParams.set('lang',en?'en':'zh-TW');
      history.replaceState(null,'',url);
    }
  };
  return {
    text,
    source:el=>originals.get(el.firstChild)?.get(null)?.raw ?? el.textContent,
    onChange:null
  };
})();
