// Run against an existing local gnm_web.py and an installed Chromium.
// Needs PLAYWRIGHT_CORE and CHROMIUM_EXECUTABLE, see README.md. No downloads.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { execFileSync } = require('node:child_process');
const os = require('node:os');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const origin = 'http://127.0.0.1:' + (process.env.PORT || 8765);
const sample = path.resolve(__dirname, '../examples/bodym');
const python = process.env.VENV_PYTHON || path.resolve(__dirname, '../.venv/bin/python');
const gpu = !process.env.NOGPU;
const dest = fs.mkdtempSync(path.join(os.tmpdir(), 'gnm-smoke-'));

async function test(browser) {
  const page = await browser.newPage({
    viewport: gpu ? {width: 1366, height: 940} : {width: 390, height: 844},
    deviceScaleFactor: 1
  });
  const errors = [];
  const events = [];
  page.setDefaultTimeout(90000);
  page.on('pageerror', e => errors.push(e.message));
  page.on('request', r => {
    const url = new URL(r.url());
    if (url.pathname === '/api/example-reference') events.push('labels');
    if (url.origin !== origin && !['data:', 'file:', 'blob:'].includes(url.protocol)) {
      errors.push('Unexpected request ' + url.origin);
    }
  });
  page.on('response', r => {
    if (new URL(r.url()).pathname === '/api/fit' && r.ok()) events.push('fitted');
  });
  const click = s => page.locator(s).first().click();
  const visible = s => page.waitForSelector(s, {state:'visible'});
  async function ruler(tag) {
    await click('#ruler summary');
    const input=page.locator('#ruler-height');
    await page.waitForFunction(() => document.querySelector('#ruler-level').textContent.includes('cm'));
    const start=Number(await input.inputValue());
    const initial=await page.getAttribute('#cross-section polygon','points');
    await input.press('ArrowRight');
    assert.equal(Number(await input.inputValue()), start + .5);
    assert.notEqual(await page.getAttribute('#cross-section polygon','points'),initial);
    assert((await page.locator('#ruler-girth').innerText()).includes('cm'));
    await input.press('Home');
    assert.equal(await input.inputValue(), await input.getAttribute('min'));
    await input.press('End');
    assert.equal(await input.inputValue(), await input.getAttribute('max'));
    await input.press('Home');
    await layout(tag);
    await click('#ruler summary');
  }
  async function layout(tag) {
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    assert(overflow <= 1, tag + ' horizontal overflow ' + overflow);
    if (process.env.SCREENSHOTS) {
      const name = (gpu ? 'desktop-' : 'mobile-') + tag + '.png';
      await page.screenshot({path:path.join(process.env.SCREENSHOTS, name),fullPage:true});
    }
  }
  await page.goto(origin);
  await page.waitForSelector('#waiting[hidden]', {state:'attached'});
  await layout('home');
  await click('#guide');
  await visible('#instructions[open]');
  await page.keyboard.press('Escape');
  await click('#example');
  await visible('#results');
  await visible('#comparison');
  assert.deepEqual(events, ['fitted','labels']);
  const known = await page.locator('[data-comparison=waist] td').allTextContents();
  assert.equal(known[1], '73.15');
  assert(Math.abs(Number(known[0])-Number(known[1])-Number(known[2]))<.011);
  assert.equal(await page.inputValue('#height'), '174');
  assert.equal(await page.inputValue('#weight'), '56.7');
  assert.equal(await page.locator('#all-values button').count(), 19);
  assert.equal(await page.locator('#all-values button:enabled').count(), 19);
  assert.equal(await page.locator('#state').innerText(), '範例結果');
  const withWeight = await page.locator('.summary').innerText();
  assert(!withWeight.includes('—'));
  await layout('sample');
  const weightRow='#weight-check [data-site=waist] td';
  await visible('#weight-check');
  assert.equal(await page.getAttribute('#weight-check','open'),null);
  assert.match(await page.locator('#weight-effect').innerText(),/3\.27 cm/);
  await click('#weight-check summary');
  assert.deepEqual(await page.locator(weightRow).allTextContents(),['81.47','78.05','-3.42']);
  await layout('weight-check');
  await click('#weight-check summary');
  await ruler('ruler');
  for (const id of ['zip', 'glb']) {
    const [file] = await Promise.all([page.waitForEvent('download'), click('#'+id)]);
    await file.saveAs(path.join(dest,'browser.'+id));
  }
  const glb = fs.readFileSync(path.join(dest,'browser.glb'));
  assert.equal(glb.slice(0,4).toString(), 'glTF');
  assert.equal(glb.readUInt32LE(8), glb.length);
  // Extract only the report. The ZIP should describe exactly the displayed GLB.
  execFileSync(python, ['-c', [
    'import pathlib, zipfile',
    'with zipfile.ZipFile("browser.zip") as z:',
    '    assert z.testzip() is None',
    '    assert z.read("model.glb")==pathlib.Path("browser.glb").read_bytes()',
    '    pathlib.Path("viewer.html").write_bytes(z.read("viewer.html"))'
  ].join('\n')], {cwd:dest});
  await click('[data-tab=overlay]');
  await visible('#overlay img');
  await layout('overlay');
  await click('[data-tab=table]');
  await layout('table');
  await click('#all-values [data-key=natural_waist]');
  await page.waitForFunction(() => document.querySelector('#selected').textContent.includes('離地約'));
  assert((await page.locator('#selected').textContent()).includes('最細腰圍'));
  await click('[data-pose=side]');
  await click('#zoomin');
  await click('#zoomout');
  await click('#reset');
  await click('#tapes');
  assert.equal(await page.getAttribute('#tapes', 'aria-pressed'), 'false');
  await page.locator('#mesh').press('ArrowRight');
  await page.locator('#mesh').press('Home');
  await page.waitForSelector('[data-pose=front][aria-pressed=true]');
  await click('#front-box .edit');
  await visible('#editor[open]');
  const maskData=()=>page.evaluate(()=>editing.mask.toDataURL());
  const initialMask=await maskData();
  const unscaled=await page.locator('#paint-area').boundingBox();
  for(let i=0;i<5;i++) await click('#paint-larger');
  assert(await page.locator('#paint-larger').isDisabled());
  const scaled=await page.locator('#paint-area').boundingBox();
  assert(Math.abs(scaled.height/unscaled.height-6)<.04);
  const scrolled=()=>page.locator('#paint-viewport').evaluate(el=>el.scrollTop);
  const before=await scrolled();
  assert(before>0);
  await click('#pan');
  const frame=await page.locator('#paint-viewport').boundingBox();
  const x=frame.x+frame.width/2,y=frame.y+frame.height/2;
  await page.mouse.move(x,y);
  await page.mouse.down();
  await page.mouse.move(x-40,y-60,{steps:4});
  await page.mouse.up();
  assert(Math.abs(await scrolled()-before-60)<2);
  assert(await page.locator('#undo').isDisabled());
  await layout('editor');
  await click('#compare-photo');
  await page.mouse.click(x,y);
  assert(await page.locator('#undo').isDisabled());
  await click('#compare-photo');
  await click('#paint-smaller');
  await click('#paint-fit');
  assert.equal(await scrolled(),0);
  assert.equal(await maskData(),initialMask);
  await click('#erase');
  const box = await page.locator('#paint-area').boundingBox();
  await page.mouse.click(box.x+box.width/2,box.y+box.height/2);
  assert.notEqual(await maskData(),initialMask);
  await click('#undo');
  assert.equal(await maskData(),initialMask);
  await click('#apply');
  await page.waitForSelector('#editor', {state:'hidden'});
  assert(await page.locator('#results').isVisible());
  assert.equal(await page.locator('.summary').innerText(),withWeight);
  await page.fill('#weight','');
  assert(await page.locator('#weight-check').isHidden());
  assert.deepEqual(await page.locator(weightRow).allTextContents(),['','','']);
  await click('#swap');
  assert((await page.locator('#status').innerText()).includes('放反'));
  if (await page.locator('#retake-link').count()) {
    await visible('#retake-link');
    assert.equal(await page.getAttribute('#retake-link a','href'),'/guide#retake');
  }
  await click('#swap');
  assert(!(await page.locator('#status').innerText()).includes('放反'));
  await click('#submit');
  await visible('#results');
  // Undo left the public masks unchanged. Comparing the same pair without
  // weight should still fetch the labels, only after the fit has finished.
  await visible('#comparison');
  assert.notEqual(await page.locator('.summary').innerText(), withWeight);
  await click('#clear');
  assert.equal(await page.inputValue('#height'), '');
  assert(await page.locator('#retake-link').isHidden());
  assert(await page.locator('#ruler').isHidden());
  assert(await page.locator('#comparison').isHidden());
  assert.deepEqual(events, ['fitted','labels','fitted','labels']);
  await click('#example');
  await visible('#comparison');
  await click('#compare-weight');
  await visible('#comparison');
  assert.equal(await page.inputValue('#weight'), '');
  assert(await page.locator('#weight-check').isHidden());
  assert((await page.locator('#comparison-summary').innerText()).includes('僅身高'));
  assert.notEqual(await page.locator('.summary').innerText(), withWeight);
  await click('#compare-weight');
  await visible('#comparison');
  assert.equal(await page.locator('.summary').innerText(), withWeight);
  await page.fill('#height','178');
  assert(await page.locator('#comparison').isHidden());
  assert(await page.locator('#weight-check').isHidden());
  await click('#submit');
  await visible('#results');
  assert(await page.locator('#comparison').isHidden());
  await click('#clear');
  assert(await page.locator('#submit').isDisabled());
  await page.setInputFiles('#front', {name:'x.png',mimeType:'image/png',buffer:Buffer.from('x')});
  await visible('#status.error');
  assert(await page.locator('#submit').isDisabled());
  // Chromium may not decode HEIC. The editor should use the local preview.
  const heic=path.join(dest, 'front.heic');
  execFileSync(python, ['-c', [
    'import sys, pillow_heif',
    'from PIL import Image',
    'pillow_heif.register_heif_opener()',
    'Image.open(sys.argv[1]).convert("RGB").save(sys.argv[2],"HEIF",quality=99)'
  ].join('\n'),path.join(sample,'front.png'),heic]);
  await page.setInputFiles('#front', heic);
  await click('#front-box .edit');
  await visible('#editor[open]');
  assert.equal(await page.locator('#paint-area').evaluate(c=>c.height),960);
  await page.keyboard.press('Escape');
  await click('#clear');
  await page.fill('#height','174');
  await page.setInputFiles('#front',path.join(sample,'front.png'));
  await page.setInputFiles('#side',path.join(sample,'front.png'));
  await visible('#submit:enabled');
  assert((await page.locator('#status').innerText()).includes('兩張都像正面照'));
  await page.setInputFiles('#side',path.join(sample,'side.png'));
  await visible('#submit:enabled');
  await page.setInputFiles('#front',path.join(sample,'side.png'));
  await visible('#submit:enabled');
  assert((await page.locator('#status').innerText()).includes('兩張都像側面照'));
  for (const view of ['front','side']) {
    await page.setInputFiles('#'+view, path.join(sample,view+'.png'));
  }
  await visible('#submit:enabled');
  await click('#submit');
  await visible('#results');
  assert(await page.locator('#comparison').isHidden());
  assert.equal(events.filter(e=>e==='labels').length,5);
  await page.fill('#height','174');
  await page.fill('#weight','125');
  await click('#submit');
  await visible('#weight-check[open]');
  assert.match(await page.locator('#weight-note').innerText(),/體重單位/);
  assert.equal(await page.inputValue('#weight'),'125');
  assert.equal(await page.evaluate(()=>current.data.inputs.weight_kg),125);
  assert.equal(events.filter(e=>e==='labels').length,5);
  await layout('verify-kg');
  await click('#clear');
  assert(await page.locator('#weight-check').isHidden());
  assert.equal(await page.locator('#weight-note').textContent(),'');
  if (process.env.RGB_FOLDER) {
    await page.fill('#height','165');
    for (const view of ['front','side']) {
      await page.setInputFiles('#'+view, path.join(process.env.RGB_FOLDER,view+'_img.jpg'));
    }
    await visible('#submit:enabled');
    await click('#submit');
    await visible('#results');
    await click('#clear');
  }
  await page.goto(pathToFileURL(path.join(dest,'viewer.html')).href);
  const canvas=await page.locator('canvas').boundingBox();
  const actions=await page.locator('.actions').boundingBox();
  assert(canvas.y+canvas.height<=actions.y+1);
  await visible('#primary [data-section=waist]');
  assert.equal(await page.locator('#lengths button').count(),8);
  for(const key of ['height','arm_length','shin_length','shoulder_width']){
    await click('[data-section='+key+']');
    await visible('svg[data-dimension='+key+']');
    assert.equal(await page.locator('[data-anchor]').count(),key==='arm_length'?3:2);
    assert.match(await page.innerText('#section-info'),/\d+\.\d cm/);
    assert.doesNotMatch(await page.innerText('#section-info'),/離地約/);
  }
  await click('[data-section=waist]');
  assert.equal(await page.locator('[data-dimension]').count(),0);
  assert((await page.locator('#section-info').textContent()).includes('離地約'));
  await click('[data-view=side]');
  await click('[data-view=front]');
  await click('[data-section=wrist]');
  for(let i=0;i<6;i++) await click('#in');
  const target=await page.evaluate(()=>{
    const old=viewer.renderer.start;
    let centre;
    viewer.renderer.start=function(...args){centre=args[3];return old.apply(this,args);};
    viewer.render();
    viewer.renderer.start=old;
    return {centre,points:viewer.paths.wrist};
  });
  for(const dim of [0,1,2]){
    const axis=target.points.map(point=>point[dim]);
    assert(Math.abs(target.centre[dim]-(Math.min(...axis)+Math.max(...axis))/2)<1e-5);
  }
  await layout('wrist');
  await click('#toggle');
  await click('#reset');
  await layout('report');
  await click('#weight-check summary');
  assert.deepEqual(await page.locator(weightRow).allTextContents(),['81.47','78.05','-3.42']);
  await layout('report-weight');
  await click('#weight-check summary');
  await ruler('report-ruler');
  assert.deepEqual(errors, []);
}

(async () => {
  if (!process.env.CHROMIUM_EXECUTABLE) throw Error('Please set CHROMIUM_EXECUTABLE.');
  let browser;
  try {
    browser = await chromium.launch({
      executablePath: process.env.CHROMIUM_EXECUTABLE,
      args: gpu ? ['--enable-unsafe-swiftshader', '--use-angle=swiftshader'] : ['--disable-webgl']
    });
    await test(browser);
    console.log(gpu ? 'desktop' : 'mobile CPU', 'browser checks passed');
  } finally {
    if (browser) await browser.close();
    fs.rmSync(dest, {force:true,recursive:true});
  }
})().catch(e => {console.error(e);process.exitCode=1;});
