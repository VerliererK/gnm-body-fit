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
    for (const width of [1366, 390, 320]) {
      const page = await browser.newPage({ viewport: { width, height: 1024 }, javaScriptEnabled: false });
      const errors = [];
      page.on('pageerror', e => errors.push(e.message));
      page.on('request', r => { if (r.url() !== url) errors.push(r.url()); });
      await page.goto(url);
      const n = await page.evaluate(() => [innerWidth, document.documentElement.scrollWidth,
        document.querySelectorAll('table').length]);
      assert.equal(n[0], n[1]);
      assert(n[2] >= 24);
      for (const [id, rows] of [['repeat', 4], ['resolution', 4], ['bodym-gaps', 4], ['gaps', 3], ['turns', 13], ['raw-scans', 14], ['coverage', 16], ['photo-value', 14], ['boundary', 12], ['photo-changes', 21], ['landscape', 19], ['perspective', 14], ['envelope', 10]]) {
        const block = page.locator('#' + id);
        assert(await block.isVisible());
        assert.equal(await block.locator('tbody tr').count(), rows);
      }
      assert.equal(await page.locator('#turns table').last().locator('tbody td').count(), 45);
      assert(await page.locator('#turns').getByText('1,700 mm', {exact: false}).count());
      assert.equal(await page.locator('a[href="#gaps"]').count(), 1);
      assert.equal(await page.locator('a[href="#coverage"]').count(), 1);
      assert.equal(await page.locator('#coverage table').count(), 3);
      assert.equal(await page.locator('a[href="#photo-value"]').count(), 1);
      assert.equal(await page.locator('#photo-value table').count(), 3);
      assert.equal(await page.locator('#photo-value a[href="profiles.html"]').count(), 1);
      assert(await page.locator('#photo-value a').isVisible());
      assert.equal(await page.locator('a[href="#boundary"]').count(), 1);
      assert.equal(await page.locator('#boundary table').count(), 3);
      assert.deepEqual(await page.locator('#boundary tbody').first().locator('tr').nth(2).locator('td').allTextContents(),
        ['NHR 合計', '107 / 112', '5.38%', '9.56%', '87', '13', '7']);
      assert.equal(await page.locator('a[href="#photo-changes"]').count(), 1);
      const changes = page.locator('#photo-changes table');
      assert.equal(await changes.count(), 2);
      assert.equal(await changes.first().locator('tbody td').count(), 14 * 8);
      assert.equal(await changes.last().locator('tbody td').count(), 7 * 7);
      assert.equal(await changes.first().locator('tbody tr').nth(5).locator('td').nth(1).textContent(), 'JPEG 70 · 480 px');
      for (const row of await changes.first().locator('tbody tr').all()) {
        assert.match(await row.locator('strong').textContent(), /^\d+\.\d{2}$/);
      }
      assert.equal(await page.locator('a[href="#landscape"]').count(),1);
      const wide = page.locator('#landscape table');
      assert.equal(await wide.count(),3);
      for (const [i,cells] of [6*8,6*7,7*7].entries()) {
        assert.equal(await wide.nth(i).locator('tbody td').count(),cells);
      }
      assert.equal(await wide.first().locator('tbody tr').last().locator('td').nth(1).textContent(),'1,192');
      assert.equal(await wide.nth(1).locator('tbody tr').last().locator('td').nth(2).textContent(),'4.04');
      assert.equal(await wide.nth(1).locator('tbody tr').last().locator('td').nth(3).textContent(),'5.70');
      assert.equal(await wide.last().locator('tbody tr').nth(2).locator('td').first().textContent(),'剪影 · 合計');
      assert.equal(await page.locator('a[href="#perspective"]').count(),1);
      const angle=page.locator('#perspective table');
      assert.equal(await angle.count(),2);
      assert.equal(await angle.first().locator('tbody td').count(),10*7);
      assert.equal(await angle.last().locator('tbody td').count(),4*7);
      assert.equal(await angle.first().locator('tbody tr').nth(5).locator('td').nth(2).textContent(),'6.34 → 2.57');
      assert.equal(await angle.last().locator('tbody tr').nth(1).locator('td').last().textContent(),'17 / 16');
      assert.equal(await page.locator('a[href="#envelope"]').count(),1);
      assert.equal(await page.locator('#envelope table').count(),3);
      assert.equal(await page.locator('#envelope a').getAttribute('href'),'envelope.html');
      assert.equal(await page.locator('#envelope tbody strong').count(),3);
      assert.deepEqual(await page.locator('#envelope .case-metric div>div>span:last-child').allTextContents(),
        ['12.12','9.15','5.94','5.80','9.52','9.98']);
      assert((await page.textContent('#envelope')).includes('0.002 mm'));
      assert((await page.textContent('#envelope')).includes('不能保證真人誤差'));
      const highlights = await page.locator('#photo-value tbody strong').allTextContents();
      assert.deepEqual(highlights, ['2.12', '1.47', '3.16', '2.34', '8.29', '3.56',
        '1.44', '2.03', '2.01', '3.32', '1.94', '1.46', '3.01', '2.23']);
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
