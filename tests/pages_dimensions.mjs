// Exercise the public example through the actual viewer. Compare SVG anchor
// positions with the GPU uniforms, independently of the layout code.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { chromiumArgs, sampleCheck } from './pages_support.mjs';

const {chromium}=createRequire(import.meta.url)(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const base=process.argv[2] || 'http://127.0.0.1:8766/';
const site=new URL(base);
assert.ok(['localhost','127.0.0.1','verliererk.github.io'].includes(site.hostname));
const keys=['height','crotch_height','shoulder_width','upper_arm_length','forearm_length',
    'arm_length','thigh_length','shin_length'];

function inspect({key,software}) {
    const viewer=window.testViewer, canvas=viewer.canvas;
    const svg=document.querySelector('svg[data-dimension="'+key+'"]');
    const errors=[];
    const check=(ok,reason)=>{ if (!ok) errors.push(reason); };
    const {points,cm}=viewer.lengths[key];
    const vertical=key==='height' || key==='crotch_height';
    const length=vertical ? points[1][1]-points[0][1]
        : points.slice(1).reduce((total,p,i)=>total+Math.hypot(...p.map((x,k)=>x-points[i][k])),0);
    check(Math.abs(length*100-cm)<1e-8,'3D path length');
    check(points.length===(key==='arm_length'?3:2),'joint count');
    check(svg.querySelector('text').textContent===cm.toFixed(1)+' cm','label');
    check(document.querySelector('#other-values [data-select="'+key+'"] strong').textContent===cm.toFixed(1),'row');
    check(document.querySelector('#measure-line').value===key,'picker');
    check(document.querySelector('#length-note').innerText.includes(cm.toFixed(1)+' cm'),'description');
    const rect=canvas.getBoundingClientRect();
    const drawing=svg.querySelector('g').getBoundingClientRect();
    check(drawing.left>=rect.left && drawing.right<=rect.right && drawing.top>=rect.top && drawing.bottom<=rect.bottom,
        'drawing clipped');
    check(getComputedStyle(svg).pointerEvents==='none','blocked model');
    const text=svg.querySelector('text').getBoundingClientRect(),tag=svg.querySelector('rect').getBoundingClientRect();
    check(text.left>=tag.left && text.right<=tag.right && text.top>=tag.top && text.bottom<=tag.bottom,'text clipped');
    const centres=Array.from(svg.querySelectorAll('[data-anchor]'),mark=>{
        const {x,y}=new DOMPoint(0,0).matrixTransform(mark.getScreenCTM());
        check(x<tag.left || x>tag.right || y<tag.top || y>tag.bottom,'tag covers landmark');
        return [x,y];
    });
    const rail=svg.querySelector('[data-lines=dimension]');
    const ticks=Array.from(rail.points,p=>{
        const {x,y}=new DOMPoint(p.x,p.y).matrixTransform(rail.getScreenCTM());
        check(x<tag.left-4 || x>tag.right+4 || y<tag.top-4 || y>tag.bottom+4,'tag covers ruler');
        return [x,y];
    });
    check(centres.length===points.length && ticks.length===points.length,'missing endpoints');
    const helpers=svg.querySelector('[data-lines=helpers]');
    const pairs=helpers.getAttribute('d').split('M').slice(1);
    check(pairs.length===points.length,'missing helper');
    const delta=ticks.map(([x,y],i)=>[x-centres[i][0],y-centres[i][1]]);
    for (const [i,pair] of pairs.entries()) {
        const [from,to]=pair.split('L').map(xy=>new DOMPoint(...xy.split(',').map(Number)).matrixTransform(helpers.getScreenCTM()));
        check(Math.hypot(from.x-centres[i][0],from.y-centres[i][1])<.01,'detached helper');
        check(Math.hypot(to.x-ticks[i][0],to.y-ticks[i][1])<.01,'detached ruler');
        if (vertical) check(Math.abs(delta[i][1])<.01 && Math.abs(ticks[i][0]-ticks[0][0])<.01,'height alignment');
        else if (key==='shoulder_width') check(Math.abs(delta[i][0])<.01 && Math.abs(ticks[i][1]-ticks[0][1])<.01,'shoulder alignment');
        else check(Math.hypot(delta[i][0]-delta[0][0],delta[i][1]-delta[0][1])<.01,'changed limb direction');
    }
    let maxError=0;
    const gl=canvas.getContext('webgl');
    check(!!gl!==software,'unexpected renderer');
    if (gl) {
        const program=gl.getParameter(gl.CURRENT_PROGRAM);
        const uniform=k=>gl.getUniform(program,gl.getUniformLocation(program,k));
        const r=uniform('rotation'), s=uniform('scale'), o=uniform('origin');
        for (const [i,p] of points.entries()) {
            const [x,y,z]=p.map((a,j)=>a-o[j]);
            const u=rect.left+rect.width*(1+s[0]*(x*r[0]+y*r[3]+z*r[6]))/2;
            const v=rect.top+rect.height*(1-s[1]*(x*r[1]+y*r[4]+z*r[7]))/2;
            maxError=Math.max(maxError,Math.hypot(u-centres[i][0],v-centres[i][1]));
        }
        check(maxError<.05,'WebGL alignment '+maxError);
    }
    if (vertical || key==='shoulder_width') {
        const sample=document.createElement('canvas');
        sample.width=canvas.width; sample.height=canvas.height;
        const ctx=sample.getContext('2d');
        ctx.drawImage(canvas,0,0);
        const pixels=ctx.getImageData(0,0,sample.width,sample.height).data;
        let right=-1,top=sample.height;
        for (let j=3;j<pixels.length;j+=4) if (pixels[j]>127) {
            right=Math.max(right,(j>>2)%sample.width);
            top=Math.min(top,Math.floor((j>>2)/sample.width));
        }
        check(right>=0,'empty image');
        if (vertical) check(ticks[0][0]>rect.left+rect.width*right/sample.width+5,'ruler crosses model');
        else check(ticks[0][1]<rect.top+rect.height*top/sample.height-5,'ruler below crown');
    }
    return {key,errors,maxError};
}

async function run(software) {
    const browser=await chromium.launch(chromiumArgs(software ? ['--disable-webgl'] : []));
    try {
        const page=await browser.newPage({viewport:{width:390,height:844},hasTouch:true,isMobile:true,serviceWorkers:'block'});
        page.setDefaultTimeout(65000);
        const errors=[];
        let photos=false;
        page.on('pageerror',e=>errors.push(e.message));
        page.on('request',req=>{
            const url=new URL(req.url());
            if (url.protocol==='blob:') return;
            if (req.method()!=='GET' || req.postData() || url.origin!==site.origin ||
                !url.pathname.startsWith(site.pathname) || (!photos && url.pathname.endsWith('.onnx'))) errors.push(req.url());
        });
        const click=s=>page.locator(s).click();
        const settle=()=>page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
        const choose=async key=>{
            await page.selectOption('#measure-line',key);
            await settle();
        };
        const snap=async name=>{
            if (process.env.PAGES_SCREENSHOTS && !software)
                await page.locator('.model').screenshot({path:process.env.PAGES_SCREENSHOTS+'/measure-'+name+'.png'});
        };
        await page.goto(base+'?lang=zh-TW');
        await page.locator('#card-front').waitFor();
        await page.evaluate(()=>{
            const proto=window.DimensionViewer.prototype, load=proto.load;
            proto.load=function(...args){ window.testViewer=this; return load.apply(this,args); };
        });
        await click('#sample');
        await page.locator('#results').waitFor();
        await sampleCheck(page,[89,78,97.1]);
        assert.equal(await page.locator('#measure-line optgroup option').count(),19);
        assert.equal(await page.locator('#other-values button[data-select]').count(),16);
        let count=0,max=0;
        async function verify(key) {
            const result=await page.evaluate(inspect,{key,software});
            assert.deepEqual(result.errors,[],JSON.stringify({key,count,errors:result.errors}));
            count++;
            max=Math.max(max,result.maxError);
        }
        await click('#more summary');
        for (const key of keys) {
            await click('#other-values [data-select="'+key+'"]');
            await settle();
            const bounds=await page.locator('#model').boundingBox();
            assert.ok(bounds.y>=-1 && bounds.y+bounds.height<=845,key+' remains off screen');
            await verify(key);
            await snap(key);
        }
        await page.locator('#model').press('Home');
        const sizes=software ? [[320,568],[1024,768]] : [[320,568],[390,844],[568,320],[844,390],[1280,855]];
        for (const [width,height] of sizes) {
            await page.setViewportSize({width,height});
            for (const key of keys) {
                await choose(key);
                await verify(key);
                await page.locator('#model').press('ArrowRight');
                await page.locator('#model').press('ArrowUp');
                await settle();
                await verify(key);
                await page.locator('#model').press('Home');
            }
            assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
        }
        await choose('arm_length');
        const area=await page.locator('#model').boundingBox();
        await page.mouse.move(area.x+area.width/2,area.y+area.height/2);
        await page.mouse.down();
        await page.mouse.move(area.x+area.width/2+96,area.y+area.height/2+80,{steps:6});
        await page.mouse.up();
        await settle();
        assert.ok(await page.evaluate(()=>Math.abs(testViewer.pitch)>.4));
        for (const key of keys) {
            await choose(key);
            await verify(key);
            await page.locator('#zoom-more').evaluate(button=>{
                for(let i=0;i<12;i++) button.click();
            });
            await settle();
            assert.ok(await page.locator('#zoom-more').isDisabled());
            await verify(key);
            await click('#zoom-less');
            await settle();
            await verify(key);
        }
        await click('#language');
        await settle();
        await verify('shin_length');
        assert.match(await page.locator('#length-note').innerText(),/left knee/);
        await choose('arm_length');
        // In a foreshortened arm, the projected elbow can sit well outside
        // the line between the shoulder and wrist. Keep its marker visible.
        for (const yaw of [100,110,120]) {
            await page.evaluate(deg=>{
                testViewer.yaw=deg*Math.PI/180;
                testViewer.pitch=-.65;
                testViewer.zoom=3.5;
                testViewer.request();
            },yaw);
            await settle();
            await verify('arm_length');
        }
        for (const view of ['back','side','front']) {
            await click('[data-view='+view+']');
            for (const key of ['height','upper_arm_length','thigh_length']) {
                await choose(key);
                await verify(key);
            }
        }
        await choose('shoulder_width');
        await click('[data-view=side]');
        await settle();
        await verify('shoulder_width');
        await choose('height');
        await choose('shoulder_width');
        assert.equal(await page.evaluate(()=>testViewer.yaw),0);
        await choose('waist');
        assert.equal(await page.locator('svg[data-dimension]').count(),0);
        await click('#ruler summary');
        await page.waitForFunction(()=>document.querySelector('#measure-line').value==='slice');
        await choose('arm_length');
        assert.equal(await page.locator('#ruler').evaluate(r=>r.open),false);
        await click('#outline-mode');
        assert.equal(await page.locator('#line-picker').isVisible(),false);
        await click('#other-values [data-select=height]');
        await settle();
        await verify('height');
        await click('#clear');
        await click('#confirm-clear');
        assert.equal(await page.locator('svg[data-dimension], #measure-line option').count(),0);
        assert.equal(await page.locator('#length-note').textContent(),'');
        assert.ok(await page.evaluate(()=>!testViewer.positions && !Object.keys(testViewer.lengths).length));
        // A fresh photo fit in the same viewer must use its own landmarks.
        photos=true;
        await page.setViewportSize({width:320,height:568});
        await click('#sample-more');
        await click('[data-example=comfi]');
        await page.locator('#results').waitFor();
        await sampleCheck(page,[97.8,78.3,97.0]);
        for (const key of keys) {
            await choose(key);
            await verify(key);
            if (key==='shoulder_width') await snap('en-comfi-320');
        }
        assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
        await click('#clear');
        await click('#confirm-clear');
        assert.equal(await page.locator('svg[data-dimension]').count(),0);
        assert.deepEqual(errors,[]);
        console.log(software?'Canvas 2D':'WebGL',count,'dimension views passed.',
            software?'':('Maximum screen anchor error '+max.toFixed(6)+' CSS px.'));
    } finally { await browser.close(); }
}
await run(false);
await run(true);
