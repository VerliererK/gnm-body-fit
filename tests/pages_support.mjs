import assert from 'node:assert/strict';

export function chromiumArgs(extra = []) {
    if (!process.env.CHROMIUM_EXECUTABLE) throw Error('Set CHROMIUM_EXECUTABLE to an installed Chromium');
    return { executablePath:process.env.CHROMIUM_EXECUTABLE, args:['--enable-unsafe-swiftshader',...extra] };
}

export async function sampleCheck(page, expected) {
    const text = await page.locator('#primary strong').allTextContents();
    assert.deepEqual(text.map(Number), expected);
    assert.ok(await page.locator('#model').isVisible());
    assert.equal(await page.locator('#render-error').isVisible(),false);
    console.log('Browser measurements (cm)', text.join(' / '));
}
