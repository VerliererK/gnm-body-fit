/* Self-contained viewer for the uncompressed, single-surface GLB exported here. */
(() => {
  'use strict';
  const main = ['chest', 'waist', 'hip'];
  function decode(encoded) {
    const raw = atob(encoded), out = new Uint8Array(raw.length);
    for (let i = 0; i < out.length; ++i) out[i] = raw.charCodeAt(i);
    return out.buffer;
  }
  function parse(buffer) {
    const view = new DataView(buffer);
    const len = view.getUint32(12, true);
    const data = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 20, len)));
    const primitive = data.meshes[0].primitives[0];
    function read(index) {
      const part = data.accessors[index], chunk = data.bufferViews[part.bufferView];
      const start = 28 + len + (chunk.byteOffset || 0) + (part.byteOffset || 0);
      const T = {5123: Uint16Array, 5125: Uint32Array, 5126: Float32Array}[part.componentType];
      return new T(buffer, start, part.count * (part.type === 'VEC3' ? 3 : 1));
    }
    const box = data.accessors[primitive.attributes.POSITION];
    return {
      positions: read(primitive.attributes.POSITION), normals: read(primitive.attributes.NORMAL),
      indices: new Uint16Array(read(primitive.indices)),
      width: box.max[0] - box.min[0], height: box.max[1] - box.min[1]
    };
  }
  function torsoSlice(positions,edges,level){
    // Same edge/plane section as gnm_measure.torso_at. The GLB stores
    // metres. Work on the actual mesh at this height, without interpolation
    // between the exported half-centimetre rows or including the arms.
    const height=level/100,points=[];
    for(let i=0;i<edges.length;i+=2){
      const a=3*edges[i],b=3*edges[i+1];
      const ya=positions[a+1]-height,yb=positions[b+1]-height;
      if((ya<0)===(yb<0))continue;
      const t=ya/(ya-yb);
      points.push([positions[a]+t*(positions[b]-positions[a]),
                   positions[a+2]+t*(positions[b+2]-positions[a+2])]);
    }
    // Monotone chain convex hull for a taut tape. Discard duplicate and
    // collinear points, including when the plane coincides with a vertex.
    points.sort((a,b)=>a[0]-b[0]||a[1]-b[1]);
    const half=items=>{
      const out=[];
      for(const p of items){
        while(out.length>=2){
          const a=out[out.length-2],b=out[out.length-1];
          if((b[0]-a[0])*(p[1]-a[1])>(b[1]-a[1])*(p[0]-a[0]))break;
          out.pop();
        }
        out.push(p);
      }
      out.pop();
      return out;
    };
    const hull=half(points).concat(half(points.reverse()));
    if(hull.length<3)return null;
    let girth=0,previous=hull[hull.length-1];
    for(const p of hull){
      girth+=Math.hypot(p[0]-previous[0],p[1]-previous[1]);
      previous=p;
    }
    const span=k=>{
      const values=hull.map(p=>p[k]);
      return (Math.max(...values)-Math.min(...values))*100;
    };
    return {height_cm:level,girth_cm:girth*100,width_cm:span(0),depth_cm:span(1),path_xz_m:hull};
  }
  function ribbon(points, thickness) {
    // Plane normal using Newell's method handles tilted tapes on arms and legs.
    const n = [0, 0, 0], c = [0, 0, 0];
    points.forEach((p, i) => {
      const q = points[(i + 1) % points.length];
      for (let j = 0; j < 3; ++j) {
        const k = (j+1)%3, l = (j+2)%3;
        n[j] += (p[k]-q[k]) * (p[l]+q[l]);
        c[j] += p[j] / points.length;
      }
    });
    const m = Math.hypot(...n) || 1, vertices = [], ix = [];
    points.forEach((p, i) => {
      const a = i * 2, b = (a+2) % (points.length*2);
      for (const sign of [-1,1]) {
        for (let j = 0; j < 3; ++j)
          vertices.push(p[j] + (p[j]-c[j])*.032 + sign*thickness*n[j]/m);
      }
      ix.push(a, b, a+1, b, b+1, a+1);
    });
    return {positions:new Float32Array(vertices), indices:new Uint16Array(ix)};
  }

  function webRenderer(gl) {
    function shader(type, src) {
      const sh = gl.createShader(type);
      gl.shaderSource(sh, src);
      gl.compileShader(sh);
      if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(sh));
      return sh;
    }
    const prog = gl.createProgram();
    gl.attachShader(prog, shader(gl.VERTEX_SHADER, `
      attribute vec3 position, normal;
      uniform mat3 rotation;
      uniform vec3 origin, scale;
      varying vec3 N;
      void main(){
        vec3 p = rotation * (position - origin);
        gl_Position = vec4(p * scale, 1.0);
        N = rotation * normal;
      }`));
    gl.attachShader(prog, shader(gl.FRAGMENT_SHADER, `
      precision mediump float;
      uniform vec3 color;
      varying vec3 N;
      void main(){
        if(color.r >= 0.0) {gl_FragColor=vec4(color,1.0); return;}
        vec3 n = normalize(N);
        vec3 l = normalize(vec3(-.64, .93, .8));
        float key = max(0., dot(n, l));
        float wrap = max(0., dot(n, normalize(vec3(1., .4, -.6))));
        float light = .48 + .45 * key + .13 * wrap + .09 * n.y;
        vec3 tint = mix(vec3(.20,.31,.36),vec3(.89,.94,.96),smoothstep(.25,1.16,light));
        float spec = pow(max(dot(n,normalize(l+vec3(0.,0.,1.))),0.),30.);
        float rim = pow(1.-max(0.,n.z),3.);
        gl_FragColor = vec4(tint + .115*spec + .14*rim, 1.0);
      }`));
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(prog));
    gl.useProgram(prog);
    gl.enable(gl.DEPTH_TEST);
    const attr = name => gl.getAttribLocation(prog, name);
    const loc = name => gl.getUniformLocation(prog, name);
    const pos = attr('position'), norm = attr('normal');
    const rot = loc('rotation'), origin = loc('origin'), scale = loc('scale'), color = loc('color');
    function buffer(data, type=gl.ARRAY_BUFFER) {
      const id = gl.createBuffer();
      gl.bindBuffer(type, id); gl.bufferData(type, data, gl.STATIC_DRAW); return id;
    }
    return {
      prepare(shape) {
        const points=buffer(shape.positions), normals=shape.normals && buffer(shape.normals);
        const ix=buffer(shape.indices, gl.ELEMENT_ARRAY_BUFFER);
        return {
          draw(rgb) {
            gl.uniform3fv(color, rgb || [-1,0,0]);
            gl.bindBuffer(gl.ARRAY_BUFFER, points);
            gl.enableVertexAttribArray(pos);
            gl.vertexAttribPointer(pos, 3, gl.FLOAT, false, 0, 0);
            if(normals) {
              gl.bindBuffer(gl.ARRAY_BUFFER, normals);
              gl.enableVertexAttribArray(norm);
              gl.vertexAttribPointer(norm, 3, gl.FLOAT, false, 0, 0);
            } else gl.disableVertexAttribArray(norm);
            gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ix);
            gl.drawElements(gl.TRIANGLES, shape.indices.length, gl.UNSIGNED_SHORT, 0);
          },
          clear() { for (const id of [points,normals,ix]) if(id) gl.deleteBuffer(id); }
        };
      },
      start(w,h,rotation,centre,unit) {
        gl.viewport(0,0,w,h);
        gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
        gl.uniformMatrix3fv(rot, false, rotation);
        gl.uniform3fv(origin, centre);
        gl.uniform3f(scale, unit*2/w, unit*2/h, -.45);
      },
      finish() {},
      clear() {gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);}
    };
  }
  // Offline browsers with WebGL disabled can still inspect and rotate the
  // same triangles. Use a CPU depth buffer rather than a static placeholder.
  function softwareRenderer(canvas) {
    const ctx = canvas.getContext('2d');
    let width, height, rot, centre, unit, z, frame;
    function draw(shape, rgb, points) {
      const {positions:p,normals:n,indices:ix}=shape;
      const [a,b,c,d,e,f,g,h,i]=rot;
      for (let k=0, j=0; k<p.length; k+=3, j+=4) {
        const x=p[k]-centre[0], y=p[k+1]-centre[1], v=p[k+2]-centre[2];
        points[j]=width*.5+unit*(a*x+d*y+g*v);
        points[j+1]=height*.5-unit*(b*x+e*y+h*v);
        points[j+2]=c*x+f*y+i*v;
        if(n) {
          const nx=a*n[k]+d*n[k+1]+g*n[k+2], ny=b*n[k]+e*n[k+1]+h*n[k+2];
          const nz=c*n[k]+f*n[k+1]+i*n[k+2];
          points[j+3]=Math.min(1, Math.max(0,.2+.65*Math.max(0,-.46*nx+.67*ny+.58*nz)+.15*ny+.19*nx*nx));
        }
      }
      for (let t=0;t<ix.length;t+=3) {
        const A=4*ix[t],B=4*ix[t+1],C=4*ix[t+2];
        const x=points[A],y=points[A+1],u=points[B],v=points[B+1],s=points[C],r=points[C+1];
        const det=(v-r)*(x-s)+(s-u)*(y-r);
        if (Math.abs(det)<1e-6 || (!rgb && det>0)) continue;
        const x0=Math.max(0,Math.ceil(Math.min(x,u,s))),x1=Math.min(width-1,Math.floor(Math.max(x,u,s)));
        const y0=Math.max(0,Math.ceil(Math.min(y,v,r))),y1=Math.min(height-1,Math.floor(Math.max(y,v,r)));
        for(let py=y0;py<=y1;++py) for(let px=x0;px<=x1;++px){
          const m=((v-r)*(px-s)+(s-u)*(py-r))/det, l=((r-y)*(px-s)+(x-s)*(py-r))/det, o=1-m-l;
          if (m<0 || l<0 || o<0) continue;
          const q=py*width+px, depth=m*points[A+2]+l*points[B+2]+o*points[C+2];
          if(z[q]>=depth) continue;
          z[q]=depth;
          const L=m*points[A+3]+l*points[B+3]+o*points[C+3];
          frame.data[q*4]=rgb ? rgb[0]*255 : 55+180*L;
          frame.data[q*4+1]=rgb ? rgb[1]*255 : 80+164*L;
          frame.data[q*4+2]=rgb ? rgb[2]*255 : 94+154*L;
          frame.data[q*4+3]=255;
        }
      }
    }
    return {
      prepare(shape) {
        const p = new Float32Array(4*shape.positions.length/3);
        return {draw(rgb){draw(shape,rgb,p);},clear(){}};
      },
      start(w,h,r,c,s) {
        if(width!==w||height!==h) {
          width=w; height=h; frame=ctx.createImageData(w,h); z=new Float32Array(w*h);
        }
        rot=r;centre=c;unit=s;z.fill(-10);frame.data.fill(0);
      },
      finish(){ctx.putImageData(frame,0,0);},
      clear(){
        ctx.clearRect(0,0,canvas.width,canvas.height);
        width=height=0;
        rot=centre=unit=z=frame=null;
      }
    };
  }

  class BodyViewer {
    constructor(canvas, text=zh=>zh) {
      this.text=text;
      this.canvas=canvas;
      const gl=canvas.getContext('webgl',{alpha:true,antialias:true,preserveDrawingBuffer:true});
      this.renderer=gl ? webRenderer(gl) : softwareRenderer(canvas);
      this.dpr=gl ? 2.5 : 1.5;
      this.assets={}; this.view('angle');
      this.select('main');
      let drag;
      canvas.addEventListener('pointerdown',e=>{
        if(!e.isPrimary) return;
        canvas.setPointerCapture(e.pointerId);
        drag=[e.clientX,e.clientY,this.yaw,this.pitch];
      });
      canvas.addEventListener('pointermove',e=>{
        if(!drag || !e.isPrimary) return;
        this.yaw=drag[2]+(e.clientX-drag[0])*.011;
        this.pitch=Math.max(-.65,Math.min(.65,drag[3]+(e.clientY-drag[1])*.006));
        this.request();
      });
      canvas.addEventListener('lostpointercapture',()=>{drag=null;});
      canvas.addEventListener('keydown',e=>{
        if(e.key==='ArrowLeft') this.yaw-=.23;
        else if(e.key==='ArrowRight') this.yaw+=.23;
        else if(e.key==='ArrowUp') this.zoomBy(1.15);
        else if(e.key==='ArrowDown') this.zoomBy(1/1.15);
        else if(e.key==='Home') this.view('front');
        else return;
        e.preventDefault();this.request();
      });
      canvas.addEventListener('wheel',e=>{
        if (!e.ctrlKey && !e.metaKey && document.activeElement!==canvas) return;
        e.preventDefault(); this.zoomBy(e.deltaY<0 ? 1.09 : 1/1.09);
      },{passive:false});
      this.resizer=new ResizeObserver(()=>this.request());
      this.resizer.observe(canvas);
    }
    load(buffer,paths={},torso=[],edges=null,bounds=null) {
      this.clear();
      const obj=parse(buffer);
      this.height=obj.height; this.width=obj.width; this.paths={...paths};
      // In-browser fits only need to transfer the mesh and torso edges.
      if(torso===null && edges instanceof Uint16Array && bounds){
        torso=[];
        for(let i=Math.ceil(bounds[0]*2);i<=Math.floor(bounds[1]*2);i++){
          const row=torsoSlice(obj.positions,edges,i/2);
          if(row)torso.push(row);
        }
      }
      this.torso=torso;
      if(this.ruler) {
        this.ruler.hidden=!torso.length;
        this.ruler.open=false;
        if(torso.length) {
          this.positions=obj.positions;
          this.edges=edges instanceof Uint16Array?edges:edges?new Uint16Array(decode(edges)):null;
          this.slider.step=this.edges?'0.1':'0.5';
          this.target.step=this.slider.step;
          this.limits=this.edges && bounds?bounds:[torso[0].height_cm,torso[torso.length-1].height_cm];
          this.target.min=this.slider.min=this.limits[0];
          this.target.max=this.slider.max=this.limits[1];
          this.updateRulerHint();
          this.slider.value=paths.waist[0][1]*100;
        }
      }
      this.assets.body=this.renderer.prepare(obj);
      for(const [key,points] of Object.entries(paths))
        this.assets[key]=this.renderer.prepare(ribbon(points,.0029*this.height));
      this.view('angle');this.select('main');this.render();
    }
    updateRulerHint(){
      if(this.ruler && this.torso.length){
        const s=this.slider;
        this.hint.textContent=s.min+'–'+s.max+this.text(' cm，每格 ',' cm · ')+s.step+this.text(' cm',' cm steps');
      }
    }
    clear(){
      Object.values(this.assets).forEach(x=>x.clear());
      this.assets={};this.paths={};this.torso=[];
      this.positions=this.edges=this.slice=this.limits=null;
      this.height=this.width=0;
      this.renderer.clear();
      if(this.ruler){
        this.ruler.open=false;this.ruler.hidden=true;
        this.ruler.querySelector('polygon').removeAttribute('points');
        this.ruler.querySelectorAll('b').forEach(n=>n.textContent='');
        // The range bounds and its accessible name can also encode a person's dimensions.
        for(const name of ['aria-valuetext','min','max'])this.slider.removeAttribute(name);
        this.slider.value='';
        for(const key of ['aria-invalid','min','max'])this.target.removeAttribute(key);
        this.target.value='';
        this.message.textContent=this.hint.textContent='';
      }
    }
    select(key) {
      if(this.ruler && key!=='slice'){
        this.ruler.open=false;
        if(this.paths[key] && [...main,'natural_waist'].includes(key))
          this.slider.value=this.paths[key][0][1]*100;
      }
      this.active=key; this.request();
    }
    sectionAt(level){
      const rows=this.torso;
      if(!rows.length || !this.limits || !Number.isFinite(level) ||
         level<this.limits[0] || level>this.limits[1])return null;
      const index=(level-rows[0].height_cm)*2;
      if(Number.isInteger(index) && index>=0 && index<rows.length)return rows[index];
      return this.edges?torsoSlice(this.positions,this.edges,level):null;
    }
    bindRuler(panel,select) {
      // Local inspection only. Selecting a level never changes the fit.
      this.ruler=panel;
      const slider=this.slider=panel.querySelector('#ruler-height');
      const target=this.target=panel.querySelector('#ruler-target');
      const message=this.message=panel.querySelector('#ruler-message');
      this.hint=panel.querySelector('#ruler-hint');
      const jump=()=>{
        if(!this.torso.length)return;
        const value=target.valueAsNumber;
        if(!Number.isFinite(value) || value<+slider.min || value>+slider.max || target.validity.stepMismatch){
          target.setAttribute('aria-invalid','true');
          message.textContent=this.text('請輸入 '+slider.min+' 到 '+slider.max+' cm 之間的高度，間隔 '+slider.step+' cm。',
              'Enter '+slider.min+'–'+slider.max+' cm in '+slider.step+' cm steps.');
          target.focus();
          return;
        }
        slider.value=String(value);
        slider.oninput();
      };
      panel.querySelector('#ruler-set').onclick=jump;
      target.onkeydown=e=>{
        if(e.key==='Enter'){e.preventDefault();jump();}
        else if(e.key==='Escape'){e.preventDefault();slider.oninput();}
      };
      target.oninput=()=>{target.removeAttribute('aria-invalid');message.textContent='';};
      slider.onkeydown=e=>{
        const direction={ArrowLeft:-1,ArrowDown:-1,ArrowRight:1,ArrowUp:1}[e.key];
        if(direction && !e.shiftKey){
          e.preventDefault();
          slider.value=String(slider.valueAsNumber+direction*.5);
          slider.oninput();
        }
      };
      slider.oninput=()=>{
        if(!this.torso.length)return;
        const row=this.sectionAt(slider.valueAsNumber);
        if(!row){
          message.textContent=this.text('這個高度無法取得完整截面，請改選附近的位置。','No closed section here. Try a nearby height.');
          return;
        }
        this.slice=row;
        target.value=row.height_cm.toFixed(1);
        target.removeAttribute('aria-invalid');
        message.textContent='';
        const points=row.path_xz_m.map(([x,z])=>[x,row.height_cm/100,z]);
        if(this.assets.slice)this.assets.slice.clear();
        this.paths.slice=points;
        this.assets.slice=this.renderer.prepare(ribbon(points,.0029*this.height));
        const x=points.map(v=>v[0]),z=points.map(v=>v[2]);
        const midX=(Math.max(...x)+Math.min(...x))*.5;
        const midZ=(Math.max(...z)+Math.min(...z))*.5;
        // Keep one physical scale across all levels of this person's body.
        const scale=Math.min(11400/Math.max(...this.torso.map(r=>r.width_cm)),
                             8400/Math.max(...this.torso.map(r=>r.depth_cm)));
        const outline=points.map(([u,_,v])=>[60+(u-midX)*scale,46-(v-midZ)*scale].join(','));
        panel.querySelector('polygon').setAttribute('points',outline.join(' '));
        for(const name of ['level','girth','width','depth']){
          const cm=row[name==='level'?'height_cm':name+'_cm'];
          panel.querySelector('#ruler-'+name).textContent=cm.toFixed(1)+' cm';
        }
        slider.setAttribute('aria-valuetext',this.text('離地 '+row.height_cm+' 公分，圍度 '+row.girth_cm.toFixed(1)+' 公分',
            row.height_cm+' cm above floor, circumference '+row.girth_cm.toFixed(1)+' cm'));
        select('slice');
      };
      panel.ontoggle=()=>{
        if(panel.open)slider.oninput();
        else if(this.active==='slice')select('main');
      };
    }
    view(name) {
      this.yaw={front:0,side:-Math.PI/2,back:Math.PI,angle:.4}[name] || 0;
      this.pitch=0;this.zoom=1;this.request();
    }
    zoomBy(f) {this.zoom=Math.max(.67,Math.min(3.5,this.zoom*f));this.request();}
    request(){
      if(!this.raf) this.raf=requestAnimationFrame(()=>{this.raf=null;this.render();});
    }
    render(){
      const c=this.canvas;
      if(!this.assets.body || !c.clientWidth || !c.clientHeight) return;
      const dpr=Math.min(this.dpr,Math.max(devicePixelRatio,1.45));
      const w=Math.round(c.clientWidth*dpr), h=Math.round(c.clientHeight*dpr);
      if(c.width!==w || c.height!==h) {c.width=w;c.height=h;}
      const co=Math.cos(this.yaw),si=Math.sin(this.yaw),cx=Math.cos(this.pitch),sx=Math.sin(this.pitch);
      const rot=[co,sx*si,-cx*si,0,cx,sx,si,-sx*co,cx*co];
      const unit=Math.min(.895*h/this.height,.93*w/this.width)*this.zoom;
      const centre=[0,this.height*.5,0];
      const selected=this.paths[this.active];
      if(this.zoom>1 && selected){
        // Keep a selected wrist, ankle or oblique section in view while orbiting.
        // At normal magnification the whole body stays framed.
        for(let axis=0;axis<3;axis++){
          const values=selected.map(p=>p[axis]);
          const middle=(Math.min(...values)+Math.max(...values))/2;
          centre[axis]+=(middle-centre[axis])*Math.min(1,this.zoom-1);
        }
      }
      this.renderer.start(w,h,rot,centre,unit);
      this.assets.body.draw();
      const keys=this.active==='main' ? main : [this.active];
      for(const key of keys) if(this.assets[key])
        this.assets[key].draw(this.active==='main' ? [.0,.58,.49] : [.0,.84,.67]);
      this.renderer.finish();
      if(this.onRender) this.onRender({scale:unit/dpr,origin:h/(2*dpr)+centre[1]*unit/dpr,yaw:this.yaw});
    }
  }
  BodyViewer.decode=decode;
  window.BodyViewer=BodyViewer;
})();
