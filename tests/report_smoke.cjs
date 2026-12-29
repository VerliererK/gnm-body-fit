/* Use a local Chromium installation. The report itself needs no JavaScript. */
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const assert = require('node:assert/strict');
const { join } = require('node:path');
const { pathToFileURL } = require('node:url');
const { mkdirSync } = require('node:fs');
const path = join(__dirname, '..', 'outputs', 'evaluation', 'photo', 'report.html');
const url = process.argv[2] || pathToFileURL(path).href;
const screenshots = process.env.SCREENSHOTS;

(async () => {
  if (!process.env.CHROMIUM_EXECUTABLE) throw Error('Please set CHROMIUM_EXECUTABLE.');
  if (screenshots) mkdirSync(screenshots, { recursive: true });
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_EXECUTABLE,
    args: ['--disable-webgl']
  });
  try {
    for (const width of [1366, 320]) {
      const page = await browser.newPage({ viewport: { width, height: 1024 }, javaScriptEnabled: false });
      const errors = [];
      page.on('pageerror', e => errors.push(e.message));
      page.on('request', r => { if (r.url() !== url) errors.push(r.url()); });
      await page.goto(url);
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      assert(await page.locator('#photo-value a[href="profiles.html"]').isVisible());
      assert(await page.locator('#envelope a[href="envelope.html"]').isVisible());
      if (screenshots) await page.screenshot({ path: join(screenshots, 'report-top-' + width + '.png') });
      await page.click('label[for=s-h]');
      assert(await page.locator('.mode.height').isVisible());
      assert(!await page.locator('.mode.height_weight').isVisible());
      await page.click('label[for=s-w]');
      assert(!await page.locator('.mode.height').isVisible());
      assert(await page.locator('.mode.height_weight').isVisible());
      await page.locator('details:visible>summary').first().click();
      assert(await page.locator('details[open]').count() > 0);
      if (screenshots) {
        for (const id of ['render', 'repeat', 'turns', 'raw-scans', 'coverage', 'photo-value', 'boundary', 'photo-changes', 'landscape', 'perspective', 'envelope']) {
          await page.locator('#' + id).screenshot({ path: join(screenshots, 'report-' + id + '-' + width + '.png') });
        }
      }
      assert.deepEqual(errors, []);
      console.log('Offline report passed at ' + width + ' px');
      await page.close();
    }
    if (process.env.REPORT_PDF) {
      const page = await browser.newPage({ viewport: { width: 718, height: 1020 } });
      await page.goto(url);
      await page.emulateMedia({ media: 'print' });
      await page.evaluate(async () => {
        document.querySelectorAll('details').forEach(e => { e.open = true; });
        await document.fonts.ready;
      });
      assert.equal(await page.locator('.mode:visible').count(), 2);
      assert(!await page.locator('#photo-value a').isVisible());
      assert(await page.locator('#photo-value .print-profiles').isVisible());
      const clipped = await page.evaluate(() => [...document.querySelectorAll('table')]
        .filter(t => t.scrollWidth > t.parentElement.clientWidth + 2)
        .map(t => t.closest('section').id + ' ' + t.rows[0].innerText));
      assert.deepEqual(clipped, []);
      await page.pdf({
        path: process.env.REPORT_PDF, format: 'A4', printBackground: true, tagged: true, outline: true,
        margin: { left: '12mm', right: '12mm', top: '12mm', bottom: '15mm' },
        displayHeaderFooter: true, headerTemplate: '<span></span>',
        footerTemplate: '<div style="display:flex;justify-content:space-between;width:100%;margin:0 12mm;color:#526974;font-size:9px">' +
          '<span>GNM Body Fit　 /　 BODYM V3</span><span><span class="pageNumber"></span>　/　' +
          '<span class="totalPages"></span></span></div>'
      });
      await page.close();
      console.log('Saved', process.env.REPORT_PDF);
    }
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
