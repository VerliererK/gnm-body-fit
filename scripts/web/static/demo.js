const get=id=>document.getElementById(id);
const viewer=new DimensionViewer(get('mesh'));
const sites=document.querySelectorAll('[data-site]');
function select(key){
  viewer.select(key);
  get('selected').hidden=true;
  get('tapes').setAttribute('aria-pressed',key!=='none');
  for(const button of sites){
    const active=button.dataset.site===key;
    button.setAttribute('aria-pressed',active);
    if(active){
      const label=language.source(button.querySelector('span'));
      const value=button.querySelector('b').textContent;
      get('selected').textContent=label+' '+value+' cm'+
        (button.dataset.level?'\n離地約 '+button.dataset.level+' cm':'');
      get('selected').hidden=false;
    }
  }
}
viewer.bindRuler(get('ruler'),select);
viewer.load(BodyViewer.decode(payload.glb),payload.paths,payload.torso,payload.torso_edges,payload.bounds,payload.lengths);
for(const button of sites)button.onclick=()=>{
  select(viewer.active===button.dataset.site?'main':button.dataset.site);
  if(matchMedia('(max-width:900px)').matches)get('model').scrollIntoView({block:'nearest'});
};
for(const button of document.querySelectorAll('[data-pose]'))button.onclick=()=>viewer.view(button.dataset.pose);
get('zoomin').onclick=()=>viewer.zoomBy(1.25);
get('zoomout').onclick=()=>viewer.zoomBy(.8);
get('reset').onclick=()=>{viewer.view('angle');select('main');};
get('tapes').onclick=()=>select(viewer.active==='none'?'main':'none');
select('main');
