/* Dimension overlay for the interactive apps. Published profiles still
   embed the unmodified base viewer and its original renderer. */
(() => {
  'use strict';
  // Orthographic dimension drawing, in CSS pixels. Both renderers use this
  // same rotation and centre. Offset the rulers, never the measured points.
  function dimensionFrame(key,guide,vertices,rot,centre,width,height,base,zoom) {
    const across=[rot[0],rot[3],rot[6]], down=[-rot[1],-rot[4],-rot[7]];
    const xy=([x,y,z])=>[across,down].map(axis=>
      axis[0]*x+axis[1]*(y-centre[1])+axis[2]*z);
    const anchors=guide.points.map(xy);
    let left=Infinity, right=-Infinity, top=Infinity, bottom=-Infinity;
    for(let k=0;k<vertices.length;k+=3){
      const x=vertices[k], y=vertices[k+1]-centre[1], z=vertices[k+2];
      const u=across[0]*x+across[2]*z, v=down[0]*x+down[1]*y+down[2]*z;
      left=Math.min(left,u); right=Math.max(right,u);
      top=Math.min(top,v); bottom=Math.max(bottom,v);
    }
    const vertical=key==='height'||key==='crotch_height';
    const breadth=key==='shoulder_width';
    const [x,y]=anchors[0], [u,v]=anchors.at(-1);
    const dx=u-x, dy=v-y, span=Math.hypot(dx,dy);
    const sign=(x+u<0?-1:1)*(dy<0?-1:1);
    const nx=span>1e-6 ? sign*dy/span : 1, ny=span>1e-6 ? -sign*dx/span : 0;
    // Leave space for the projected elbow, even when looking along the arm
    // from a steep angle. Its distance from the shoulder–wrist line scales
    // with zoom, while the text and the clearance stay in CSS pixels.
    const bend=anchors.length===3
      ? Math.max(0,(anchors[1][0]-x)*nx+(anchors[1][1]-y)*ny) : 0;
    const half=guide.cm>=99.95?39:35;
    function layout(scale,whole) {
      const points=anchors.map(([a,b])=>[a*scale,b*scale]);
      let line,tag;
      if(vertical) {
        // Use the extremity of the actual rotated mesh, including fingers.
        // The ground contact and the crown need not share an X or Z.
        const rail=right*scale+half+9;
        line=points.map(([,b])=>[rail,b]);
        tag=[rail,(y+v)*scale/2];
      } else if(breadth) {
        const rail=top*scale-12;
        line=points.map(([a])=>[a,rail]);
        tag=[(x+u)*scale/2,rail-18];
      } else {
        // Translate the entire chain by one normal so the elbow stays a
        // real bend and the two sections keep their projected lengths.
        const offset=key==='thigh_length'||key==='shin_length'?35:23;
        line=points.map(([a,b])=>[a+nx*offset,b+ny*offset]);
        const gap=offset+bend*scale+half*Math.abs(nx)+13*Math.abs(ny)+6;
        tag=[(x+u)*scale/2+nx*gap,(y+v)*scale/2+ny*gap];
      }
      const xs=[tag[0]-half,tag[0]+half],ys=[tag[1]-13,tag[1]+13];
      for(const [a,b] of [...points,...line]){
        xs.push(a-6,a+6); ys.push(b-6,b+6);
      }
      if(whole) { xs.push(left*scale,right*scale); ys.push(top*scale,bottom*scale); }
      return {points,line,tag,half,x0:Math.min(...xs),x1:Math.max(...xs),y0:Math.min(...ys),y1:Math.max(...ys)};
    }
    // The label and arrowheads have a fixed pixel size. Fit the whole body
    // at 1x. During zoom keep at least the dimension and all anchors visible.
    const pad=9;
    function fit(limit,whole) {
      const fits=s=>{
        const box=layout(s,whole);
        return box.x1-box.x0<=width-2*pad && box.y1-box.y0<=height-2*pad;
      };
      if(fits(limit))return limit;
      let lo=0,hi=limit;
      for(let i=0;i<13;i++){
        const mid=(lo+hi)/2;
        if(fits(mid))lo=mid;
        else hi=mid;
      }
      return lo || limit;
    }
    const normal=fit(base,true);
    const maxZoom=Math.max(1,fit(3.5*normal,false)/normal);
    const scale=normal*Math.min(maxZoom,zoom), box=layout(scale,zoom<=1);
    const place=(size,lo,hi)=>Math.max(pad-lo,Math.min(size-pad-hi,
      size/2-(lo+hi)*.5*Math.max(0,Math.min(1,zoom-1))));
    const tx=place(width,box.x0,box.x1),ty=place(height,box.y0,box.y1);
    for(let k=0;k<3;k++)
      centre[k]-=((tx-width/2)*across[k]+(ty-height/2)*down[k])/scale;
    return {...box,scale,tx,ty,maxZoom};
  }

  // A transparent, non-interactive SVG keeps dimension lines legible even
  // for internal joint centres, without modifying the mesh or GLB export.
  function dimensionLayer(canvas,key,guide) {
    function node(parent,name,attrs) {
      const el=document.createElementNS('http://www.w3.org/2000/svg',name);
      for(const [k,v] of Object.entries(attrs))el.setAttribute(k,v);
      if(parent)parent.append(el);
      return el;
    }
    const ink='#075f54';
    const svg=node(null,'svg',{'aria-hidden':'true','data-dimension':key,
      preserveAspectRatio:'none',fill:'none','stroke-linecap':'round','stroke-linejoin':'round'});
    Object.assign(svg.style,{position:'absolute',left:'0',top:'0',pointerEvents:'none'});
    canvas.after(svg);
    const g=node(svg,'g',{});
    const draw=(name,attrs)=>node(g,name,attrs);
    const guides=draw('path',{stroke:'#fff','stroke-width':3.5,opacity:.9});
    const helpers=draw('path',{stroke:ink,'stroke-width':1.4,'stroke-dasharray':'4 3','data-lines':'helpers'});
    const outline=draw('polyline',{stroke:'#fff','stroke-width':5});
    const rule=draw('polyline',{stroke:ink,'stroke-width':2.2,'data-lines':'dimension'});
    const ends=draw('path',{stroke:ink,'stroke-width':1.7,fill:ink});
    const dot=()=>draw('circle',{r:4,fill:ink,stroke:'#fff','stroke-width':1.8});
    const marks=guide.points.map((_,index)=>{
      const mark=dot();
      mark.setAttribute('data-anchor',index);
      return mark;
    });
    const bend=marks.length===3 ? dot() : null;
    const label=draw('g',{});
    const tag=node(label,'rect',{y:-13,height:26,rx:9,fill:ink,stroke:'#fff','stroke-width':1.5});
    const text=node(label,'text',{'text-anchor':'middle',y:4.5,fill:'#fff','font-family':'system-ui,sans-serif',
      'font-weight':650,'font-size':13});
    text.textContent=guide.cm.toFixed(1)+' cm';
    function move(el,[x,y]) { el.setAttribute('transform',`translate(${x} ${y})`); }
    function tip([x,y],[a,b]) {
      const d=Math.hypot(a-x,b-y);
      if(d<1)return '';
      const u=(a-x)/d,v=(b-y)/d;
      const at=(t,s)=>[x+t*u-s*v,y+t*v+s*u].join(' ');
      const cap='M'+at(0,-5)+'L'+at(0,5);
      return d<17?cap:cap+'M'+at(0,0)+'L'+at(6,2.4)+'L'+at(6,-2.4)+'Z';
    }
    return {
      remove(){svg.remove();},
      draw({points,line,tag:location,half,tx,ty},w,h){
        // vh and grid sizing can leave a fractional CSS pixel. clientHeight
        // rounds it, which would shift the lower landmarks on some phones.
        const rect=canvas.getBoundingClientRect();
        svg.style.top=canvas.offsetTop+'px';
        svg.style.left=canvas.offsetLeft+'px';
        svg.setAttribute('width',rect.width);
        svg.setAttribute('height',rect.height);
        svg.setAttribute('viewBox',`0 0 ${w} ${h}`);
        move(g,[tx,ty]);
        const segments=points.map((point,i)=>'M'+point+'L'+line[i]).join('');
        for(const item of [guides,helpers])item.setAttribute('d',segments);
        for(const item of [outline,rule])item.setAttribute('points',line.join(' '));
        ends.setAttribute('d',tip(line[0],line[1])+tip(line.at(-1),line.at(-2)));
        marks.forEach((mark,i)=>move(mark,points[i]));
        if(bend)move(bend,line[1]);
        move(label,location);
        tag.setAttribute('x',-half);tag.setAttribute('width',2*half);
      }
    };
  }

  class DimensionViewer extends window.BodyViewer {
    load(buffer,paths,torso,edges,bounds,lengths={}) {
      super.load(buffer,paths,torso,edges,bounds);
      this.lengths=lengths;
    }
    clear(){
      this.dimension?.remove();
      this.dimension=null;this.lengths={};this.maxZoom=3.5;
      super.clear();
    }
    select(key) {
      if(key!==this.active && (this.dimension || this.lengths?.[key])) {
        this.dimension?.remove();
        this.dimension=null;
        this.zoom=1;
        this.maxZoom=3.5;
        // A pure side view collapses the distance between shoulders. Start
        // this measurement facing forward, then allow any manual rotation.
        if(key==='shoulder_width' && Math.abs(Math.cos(this.yaw))<.15)this.view('front');
      }
      super.select(key);
    }
    zoomBy(f) {
      const max=this.maxZoom || 3.5;
      this.zoom=Math.max(.67,Math.min(max,Math.min(this.zoom,max)*f));
      this.request();
    }
    render(){
      const guide=this.lengths?.[this.active];
      if(!guide || !this.positions)return super.render();
      const c=this.canvas;
      if(!this.assets.body || !c.clientWidth || !c.clientHeight) return;
      const dpr=Math.min(this.dpr,Math.max(devicePixelRatio,1.45));
      const w=Math.round(c.clientWidth*dpr), h=Math.round(c.clientHeight*dpr);
      if(c.width!==w || c.height!==h) {c.width=w;c.height=h;}
      const co=Math.cos(this.yaw),si=Math.sin(this.yaw),cx=Math.cos(this.pitch),sx=Math.sin(this.pitch);
      const rot=[co,sx*si,-cx*si,0,cx,sx,si,-sx*co,cx*co];
      const base=Math.min(.895*h/this.height,.93*w/this.width);
      const centre=[0,this.height*.5,0];
      const layout=dimensionFrame(this.active,guide,this.positions,rot,centre,w/dpr,h/dpr,base/dpr,this.zoom);
      this.maxZoom=layout.maxZoom;
      this.zoom=Math.min(this.zoom,this.maxZoom);
      this.dimension??=dimensionLayer(c,this.active,guide);
      this.dimension.draw(layout,w/dpr,h/dpr);
      this.renderer.start(w,h,rot,centre,layout.scale*dpr);
      this.assets.body.draw();
      this.renderer.finish();
      this.onRender?.({scale:layout.scale,origin:layout.ty+this.height*.5*layout.scale,yaw:this.yaw});
    }
  }
  window.DimensionViewer=DimensionViewer;
})();
