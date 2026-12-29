// No browser or downloads. Exercise pose feedback in camera and screen space.
import assert from 'node:assert/strict';
import { inclinations } from '../scripts/browser/level.mjs';
import { framing, SteadyShot } from '../scripts/browser/framing.mjs';

// Upright portrait is beta ±90°, upright landscape gamma ±90°.
for (const sign of [1,-1]) {
    assert.equal(inclinations(sign*90,0,0).issue,'level');
    assert.equal(inclinations(sign*90,30,180).issue,'level');
    assert.equal(inclinations(sign*87,0,0).issue,'level');
    assert.equal(inclinations(sign*86,0,0).issue,'pitch');
    assert.equal(inclinations(sign*95,0,0).issue,'pitch');
    assert.equal(inclinations(sign*78,90,0).issue,'roll');
    assert.equal(inclinations(0,sign*90,90).issue,'level');
    assert.equal(inclinations(0,sign*90,270).issue,'level');
    assert.equal(inclinations(0,sign*79,90).issue,'pitch');
    assert.equal(inclinations(14,sign*90,90).issue,'roll');
}
assert.equal(inclinations(0,0).issue,'pitch');
assert.ok(Math.abs(inclinations(0,73,90).pitch-17)<1e-8);
assert.ok(Math.abs(inclinations(30,-90,-90).roll-30)<1e-8);
for (const invalid of [[null,0],[0,null],[NaN,0],[0,Infinity],[181,0],[0,91]])
    assert.equal(inclinations(...invalid),null);

const mask = new Uint8Array(100*200);
for (let row=20;row<180;row++) mask.fill(1,row*100+20,row*100+71);
mask[40*100+11] = 1;
const profile = {
    top:20, height_px:160, left:50, mask, direction:'front',
    flags:['small'], span:new Array(200).fill(0.3),
};
const check = (p,mirror = false) => framing('front',{...profile,...p},100,200,mirror);
const good = check({});
assert.equal(good.issue,null);
assert.equal(good.x,0.11);
assert.equal(good.w,0.60);
assert.equal(check({},true).x,0.29);
assert.equal(check({left:25}).issue,'moveRight');
assert.equal(check({left:25},true).issue,'moveLeft');
assert.equal(check({left:80},true).issue,'moveRight');
assert.equal(check({top:0,flags:['cropped']}).issue,'headroom');
assert.equal(check({top:40,flags:['cropped']}).issue,'footroom');
assert.equal(check({top:0,height_px:200,flags:['cropped']}).issue,'near');
assert.equal(check({top:50,height_px:100}).issue,'far');
assert.equal(check({direction:'side',flags:['arms']}).issue,'frontOnly');
assert.equal(check({flags:['small','arms']}).issue,'arms');
assert.equal(check({flags:['multiple','cropped']}).issue,'multiple');

const gate = new SteadyShot();
function start() {
    assert.equal(gate.update(good,0),null);
    assert.equal(gate.update(good,500),null);
    assert.equal(gate.update(good,1100),3);
    assert.equal(gate.update(good,2150),2);
    assert.equal(gate.update(good,3210),1);
}
start();
assert.equal(gate.due(4099),false);
assert.equal(gate.due(4100),true);
assert.equal(gate.update(good,4100),0);
for (const sample of [null,{...good,issue:'near'},{...good,direction:null},
        {...good,cx:0.58},{...good,y:0.16},{...good,w:0.7},{...good,h:0.71},
        {...good,shape:[0.1,0.1,...good.shape.slice(2)]}]) {
    gate.reset();
    start();
    assert.equal(gate.update(sample,4200),null);
    assert.equal(gate.due(4300),false);
    assert.equal(gate.update(good,4400),null);
}
gate.reset();
start();
assert.equal(gate.update(good,7000),null);
assert.equal(gate.due(7500),false);
console.log('Passed framing, mirror directions, stable countdown and last-frame rejection.');
