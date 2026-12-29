import assert from 'node:assert/strict';
import { MaskHistory, identical } from '../scripts/browser/mask.mjs';

const original=Uint8Array.from({length:11*13},(_,i)=>Number(i%5===0));
const snapshot=original.slice();
const mask=new MaskHistory(original,11,13);
assert.equal(mask.bits.byteLength,18);
assert.deepEqual(mask.pixels(),original);
assert.equal(identical(mask.pixels(),original),true);
assert.equal(identical(mask.pixels(),original.subarray(1)),false);
const origin={x:0.8,y:0.1}, corner={x:10.4,y:12.8};
assert.equal(mask.draw(origin,origin,1,true),null);
mask.finish();
assert.equal(mask.canUndo,false);
assert.deepEqual(mask.draw(corner,corner,1,true),{left:10,top:12,width:1,height:1});
mask.finish();
assert.equal(mask.pixel(142),1);
assert.deepEqual(original,snapshot);
assert.equal(identical(mask.pixels(),original),false);
mask.undo();
assert.deepEqual(mask.pixels(),original);
assert.equal(mask.canUndo,false);
assert.equal(mask.canRedo,true);
mask.draw(origin,corner,3,false);
mask.finish(false);
assert.deepEqual(mask.pixels(),original);
assert.equal(mask.canRedo,true);
mask.redo();
assert.equal(mask.pixel(142),1);
mask.replace(original);
assert.deepEqual(mask.pixels(),original);
mask.undo();
assert.equal(mask.pixel(142),1);
mask.draw(origin,origin,1,false);
mask.draw(corner,corner,1,false);
mask.finish();
assert.equal(mask.canRedo,false);
assert.equal(mask.pixel(0),0);
assert.equal(mask.pixel(142),0);
mask.undo();
assert.equal(mask.pixel(0),1);
assert.equal(mask.pixel(142),1);

const line = new MaskHistory(new Uint8Array(256),16,16);
line.draw({x:-10,y:4},{x:30,y:4},1,true);
line.finish();
assert.equal(line.pixels().reduce((a,b)=>a+b),16);
for (let x=0;x<16;x++) {
    line.draw({x,y:1},{x,y:1},1,true);
    line.finish();
}
for (let i=0;i<20;i++) line.undo();
assert.equal(line.pixels().reduce((a,b)=>a+b),20);
for (let i=0;i<20;i++) line.redo();
assert.equal(line.pixels().reduce((a,b)=>a+b),32);

const big = new MaskHistory(new Uint8Array(1800*1800),1800,1800);
for (let x=0;x<20;x++) {
    big.draw({x,y:2},{x,y:2},1,true);
    big.finish();
}
assert.equal(big.past.reduce((n,bits)=>n+bits.byteLength,0),4860000);
assert.equal(big.bits.byteLength,405000);
console.log('Binary brush, clipping, undo/redo, restore, no-ops and the 12-step memory bound passed.');
