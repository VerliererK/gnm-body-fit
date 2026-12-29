// Inspect the actual pixels before accepting a pair. This test needs
// neither camera access nor any models.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { chromiumArgs } from './pages_support.mjs';

const {chromium}=createRequire(import.meta.url)(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const base=process.argv[2] || 'http://127.0.0.1:8766/';
assert.ok(['127.0.0.1','localhost','verliererk.github.io'].includes(new URL(base).hostname));
const browser=await chromium.launch(chromiumArgs());
try {
    const context=await browser.newContext({isMobile:true,hasTouch:true,serviceWorkers:'block'});
    const page=await context.newPage();
    page.setDefaultTimeout(15000);
    const errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    page.on('request',r=>{
        if (r.method()!=='GET' || /\.(onnx|wasm|bin)$/.test(r.url())) errors.push(r.url());
    });
    const el=id=>page.locator('#'+id);
    const click=id=>el(id).click();
    const area=key=>page.locator('[data-area="'+key+'"]').click();
    const zoom=async()=>parseFloat(await el('shot-reset').innerText());
    const snap=async name=>{
        if (process.env.PAGES_SCREENSHOTS)
            await page.screenshot({path:process.env.PAGES_SCREENSHOTS+'/inspect-'+name+'.png'});
    };
    const client=await context.newCDPSession(page);
    const touch=(type,...points)=>client.send('Input.dispatchTouchEvent',{
        type:'touch'+type,
        touchPoints:points.map(([x,y],id)=>({x,y,id})),
    });
    const open=async(view,manual=false)=>page.evaluate(async ({view,manual})=>{
        const {reviewShot}=await import('./shot-review.mjs');
        const image=new Image();
        image.src='comfi-'+view+'.png';
        await image.decode();
        const photo=document.createElement('canvas');
        photo.width=720;
        photo.height=1080;
        const [top,h,cx]=view==='front'?[127,504,727.5]:[135,452,838];
        const scale=photo.height*.78/h;
        photo.getContext('2d').drawImage(image,360-cx*scale,108-top*scale,image.width*scale,image.height*scale);
        const initial=photo.toDataURL();
        window.result=null;
        const finish=action=>{
            window.result={
                action,style:photo.style.cssText,
                same:initial===photo.toDataURL(),size:[photo.width,photo.height],
            };
            document.querySelector('#modal').close();
        };
        const mark=manual?undefined:{cx:.5,h:.78,y:.10};
        reviewShot(view,photo,mark,()=>finish('back'),()=>finish('retake'));
    },{view,manual});
    const closed=async action=>{
        await el('modal').waitFor({state:'hidden'});
        assert.equal(await page.locator('#modal .close').getAttribute('data-label'),'close');
        assert.equal(await page.locator('#modal .close i').getAttribute('data-icon'),'close');
        const result=await page.evaluate(()=>window.result);
        assert.deepEqual(result,{action,style:'',same:true,size:[720,1080]});
    };
    const reachable=async label=>{
        const state=await page.evaluate(()=>{
            const body=document.querySelector('#modal-body');
            const issues=[];
            if (body.scrollHeight>body.clientHeight+1 || body.scrollWidth>body.clientWidth+1)
                issues.push('scroll');
            for (const btn of body.querySelectorAll('button')) {
                const r=btn.getBoundingClientRect();
                if (![r.top+2,r.bottom-2].every(y=>btn.contains(document.elementFromPoint(r.x+r.width/2,y))))
                    issues.push(btn.id || btn.dataset.area);
            }
            return issues;
        });
        assert.deepEqual(state,[],label);
    };
    await page.goto(base+'?lang=zh-TW');
    await page.setViewportSize({width:390,height:844});
    await open('front');
    const {x,y,width,height}=await el('shot-preview').boundingBox();
    const cx=Math.round(x+width/2),cy=Math.round(y+height/2);
    await touch('Start',[cx-15,cy],[cx+15,cy]);
    await touch('Move',[cx-45,cy],[cx+45,cy]);
    await touch('End');
    assert.ok(await zoom()>2);
    await click('shot-reset');
    assert.equal(await zoom(),1);
    await area('feet');
    const figure=page.locator('#shot-preview canvas');
    const first=await figure.boundingBox();
    await el('shot-preview').press('ArrowUp');
    const second=await figure.boundingBox();
    assert.ok(second.y>first.y);
    await page.keyboard.press('Escape');
    await closed('back');
    await open('side',true);
    await area('head');
    await page.locator('#modal .close').click();
    await closed('back');
    await open('front',true);
    await click('shot-repeat');
    await closed('retake');
    for (const lang of ['zh-TW','en']) {
        if (lang==='en') await click('language');
        for (const [w,h] of [[320,568],[360,640],[390,844],[568,320],[667,375],[844,390],[1024,768]]) {
            await page.setViewportSize({width:w,height:h});
            const view=w%3?'side':'front';
            const key=lang+'-'+w;
            await open(view);
            assert.equal(await page.locator('#modal .close').getAttribute('aria-label'),
                lang==='zh-TW'?'回到確認':'Back to review');
            assert.equal(await page.locator('#modal .close i').getAttribute('data-icon'),'back');
            await reachable(key);
            for (const part of ['head','torso','feet','all']) {
                await area(part);
                await reachable(key+' '+part);
                assert.equal(await page.locator('[data-area="'+part+'"]').getAttribute('aria-pressed'),'true');
                const level=await zoom();
                if (part==='all') assert.equal(level,1);
                if (part==='head' || part==='feet') assert.ok(level>1,key);
                if (part==='feet' || part==='torso') await snap(key+'-'+part);
            }
            await click('shot-back');
            await closed('back');
        }
    }
    assert.deepEqual(errors,[]);
    console.log('Shot review passed bilingual portrait and landscape, touch, keyboard, dismiss, retake and pixel preservation.');
} finally {
    await browser.close();
}
