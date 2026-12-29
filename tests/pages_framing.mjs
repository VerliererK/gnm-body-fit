// No browser or downloads. Exercise pose feedback in camera and screen space.
import assert from 'node:assert/strict';
import { inclinations } from '../scripts/browser/level.mjs';
import { limbCues, posture, readPose } from '../scripts/browser/pose.mjs';
import { CaptureScreen } from '../scripts/browser/screen.mjs';
import { DistanceCrop, framing, SteadyShot, station } from '../scripts/browser/framing.mjs';
import { directMask, lightingIssue, solidColour } from '../scripts/browser/pixels.mjs';

// Ignore letterboxing, isolated noise and bright spots on a covered camera.
function image(width,height,gray) {
    const data = new Uint8ClampedArray(width*height*4);
    for (let y=0; y<height; y++) for (let x=0; x<width; x++) {
        const value = gray(x,y);
        data.set([value,value,value,255],4*(y*width+x));
    }
    return {width,height,data};
}
const portrait = x=>x>=42 && x<213;
assert.equal(lightingIssue(image(256,256,x=>portrait(x)?255:0),171),'bright');
assert.equal(lightingIssue(image(256,256,x=>portrait(x)?128:0),171),'flat');
assert.equal(lightingIssue(image(256,256,(x,y)=>y===0 ? 255 : 6),455),'dark');
assert.equal(lightingIssue(image(256,256,x=>x===8 ? 0 : 250)),'bright');
assert.equal(lightingIssue(image(256,256,x=>x<128?43:49)),'flat');
assert.equal(lightingIssue(image(256,256,x=>x<128?32:224)),null);
assert.equal(lightingIssue(image(256,256,x=>x<245?0:255)),null);
assert.equal(lightingIssue(image(1280,720,x=>x<1190?255:0)),null);
const blank = image(512,512,()=>128);
assert.ok(solidColour(blank));
blank.data[blank.data.length-2]--;
assert.equal(lightingIssue(blank),'flat');
assert.equal(solidColour(blank),false);
blank.data[blank.data.length-2]++;
blank.data[3]=0;
assert.equal(solidColour(blank),false);
const binary = image(80,160,x=>Number(x>20 && x<60));
assert.equal(lightingIssue(binary),'dark');
assert.equal(directMask(binary).mask.reduce((sum,v)=>sum+v),39*160);
binary.data[3]=0;
assert.equal(directMask(binary).source,'alpha');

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
// A centred silhouette that fills the width cannot gain room by moving
// left or right. Correct raised arms first. For a displaced torso show the
// direction that actually brings it back to the centre of the preview.
assert.equal(check({flags:['edges']}).issue,'sideRoom');
assert.equal(check({flags:['edges','raised']}).issue,'raised');
assert.equal(check({left:59,flags:['edges','raised']}).issue,'moveLeft');
assert.equal(check({left:59,flags:['edges','raised']},true).issue,'moveRight');
assert.equal(check({left:30,flags:['edges']}).issue,'moveRight');
assert.equal(check({left:30,flags:['edges']},true).issue,'moveLeft');
assert.equal(check({top:0,flags:['edges','raised']}).issue,'headroom');
assert.equal(check({flags:['edges','multiple','raised']}).issue,'multiple');
assert.equal(framing('side',{...profile,flags:['edges']},100,200,false).issue,'sideRoom');
assert.equal(check({top:50,height_px:100}).issue,'far');
assert.equal(check({top:50,height_px:100,flags:['small','raised']}).issue,'raised');
assert.equal(check({top:50,height_px:100,flags:['raised','cropped']}).issue,'cropped');
assert.equal(check({direction:'side',flags:['arms']}).issue,'frontOnly');
assert.equal(check({flags:['small','arms']}).issue,'arms');
assert.equal(check({flags:['multiple','cropped']}).issue,'multiple');

// A centred person from a wide-angle preview may initially be too small
// for reliable classification. Recheck direction only on the enlarged view.
const crop=new DistanceCrop();
const distant={...good,issue:'far',direction:null,x:.34,w:.32,y:.31,h:.38,cx:.5};
const frameAt=(time,changes={},confidence=.95,height=1080)=>
    crop.update({...distant,...changes},confidence,height,time);
for (const issue of ['multiple','near','cropped','sideRoom','headroom',null])
    assert.equal(frameAt(0,{issue}),null);
assert.equal(frameAt(0,{direction:'side'}),null);
assert.equal(frameAt(0,{h:.24}),null);
assert.equal(frameAt(0,{},.4),null);
assert.equal(frameAt(0,{},.99,480),null);
assert.equal(frameAt(0,{x:.04,w:.92}),null);
assert.equal(frameAt(0,{y:.14}).issue,'centreHeight');
assert.equal(frameAt(0,{y:.48}).issue,'centreHeight');
assert.equal(frameAt(0,{cx:.31}).issue,'moveRight');
assert.equal(frameAt(0,{cx:.69}).issue,'moveLeft');
assert.equal(frameAt(0).issue,'framing');
assert.equal(frameAt(500).issue,'framing');
assert.equal(frameAt(999).issue,'framing');
assert.equal(frameAt(1000).scale,2);
assert.equal(frameAt(2000).issue,'framing');
assert.equal(frameAt(2600).issue,'framing');
assert.equal(frameAt(3000,{issue:'multiple'}),null);
assert.equal(frameAt(3200).issue,'framing');
assert.equal(frameAt(5000).issue,'framing');
assert.equal(frameAt(5500).issue,'framing');
assert.equal(frameAt(6050,{w:.45,x:.275}).issue,'framing');
assert.equal(frameAt(6600,{w:.45,x:.275}).issue,'framing');
const constrained=frameAt(7100,{w:.45,x:.275}).scale;
assert.ok(constrained<2 && constrained*.45<=.84);

const side = {...good,direction:'side'};
assert.equal(station(good,side),null);
assert.equal(station(good,{...side,h:0.71}),null);
assert.equal(station(good,{...side,h:0.68}),'returnNear');
assert.equal(station(good,{...side,h:0.91}),'returnFar');
assert.equal(station(good,{...side,h:0.91,aspect:1.5}),null);
assert.equal(station(good,{...side,h:0.91,issue:'headroom'}),null);
assert.equal(station(good,{...side,h:.54,issue:'far'}),'returnNear');
for (const issue of ['step','side_gap']) {
    assert.equal(station(good,{...side,h:.68,issue}),'returnNear');
    assert.equal(station(good,{...side,h:.91,issue}),'returnFar');
    assert.equal(station(good,{...side,issue}),null);
}
for (const issue of ['multiple','cropped','sideRoom','turnSide','uncertain'])
    assert.equal(station(good,{...side,h:.68,issue}),null);
assert.equal(station(good,{...side,cx:0.70}),'returnLeft');
assert.equal(station(good,{...side,cx:0.30}),'returnRight');
assert.equal(station(good,{...side,cx:0.45}),null);
assert.equal(station(good,{...side,direction:null,h:0.66}),null);
assert.equal(station(null,side),null);
const frontWidths={...good,lower:Array(37).fill(.12)};
const legSample=(few,rest,limit)=>({
    ...side, lower:Array.from({length:37},(_,i)=>i<limit?few:rest),
});
assert.equal(station(frontWidths,legSample(.06,.06,0)),null);
assert.equal(station(frontWidths,legSample(.074,.11,7)),'alignment');
// Suppress a local defect that spans only a few scanlines.
assert.equal(station(frontWidths,legSample(.06,.14,32)),null);
// Linear interpolation between sorted samples 7 and 8.
assert.equal(station(frontWidths,legSample(.08,.10,8)),null);
assert.equal(station(frontWidths,legSample(.08,.11,8)),'alignment');

const screen = new CaptureScreen();
await screen.hold(); // Unsupported.
screen.release();
let count=0, grant;
const reject=async()=>{throw Error('Low power');};
const wakeLock={request:reject};
Object.defineProperty(navigator,'wakeLock',{value:wakeLock,configurable:true});
await screen.hold();
screen.release();
wakeLock.request=()=>new Promise(resolve=>{grant=resolve;});
const pending=screen.hold();
screen.release();
const sentinel=()=>({released:false,async release(){this.released=true;count++;}});
wakeLock.request=async()=>sentinel();
await screen.hold();
grant(sentinel());
await pending;
assert.equal(count,1);
assert.equal(screen.lock.released,false);
await screen.hold();
screen.release();
screen.release();
assert.equal(count,2);
delete navigator.wakeLock;

// Relative shoulder depth alone should not reject a square stance.
const pose={
    confidence:.99,shoulders:12,hips:2,
    points:Array.from({length:29},()=>({x:0,y:0,visible:.99})),
};
for (const [i,x,y] of [[11,19,20],[15,48,70],[23,10,60],[27,19,98]]) {
    pose.points[i].x=-x;
    pose.points[i+1].x=x;
    pose.points[i].y=pose.points[i+1].y=y;
}
const sample={height_px:200,direction:'front',span:Array(200).fill(.23)};
assert.equal(posture('front',sample,pose),null);
assert.equal(posture('front',sample,{...pose,hips:20}),'turnFront');
assert.equal(posture('front',sample,{...pose,confidence:.6}),'uncertain');
// If the detector puts both ankles together but the leg outlines are
// distinctly separated, avoid asking the user to widen a good stance.
pose.points[27].x=0;
pose.points[28].x=1;
assert.equal(posture('front',sample,pose),null);
sample.span[21]=.11;
assert.equal(posture('front',sample,pose),'stance');
sample.span[21]=.33;
sample.span[4]=.39;
assert.equal(posture('front',sample,pose),'wide');

// A helper behind the rear camera and a mirrored selfie see opposite
// screen positions. Arrows point away from (or toward) the same midpoint.
for (const mirror of [false,true]) {
    const subject=structuredClone(pose);
    const points=subject.points;
    for (const [i,x,y] of [[11,54,62],[12,106,62],[15,50,135],[16,110,135],[27,74,208],[28,86,208]])
        Object.assign(points[i],{x,y});
    const cues=issue=>limbCues(subject,issue,mirror,160,256);
    for (const issue of ['arms','openArms','stance','wide']) {
        const arrows=cues(issue);
        assert.equal(arrows.length,2);
        assert.equal(arrows[0].x<80,!mirror);
        for (const {x,y,dx,dy} of arrows) {
            assert.equal(y,issue==='stance'||issue==='wide'?208:135);
            assert.equal(dy,0);
            assert.ok((x-80)*dx*(issue==='wide'?-1:1)>0);
            assert.ok(x+dx>0 && x+dx<160);
        }
    }
    for (const issue of ['raised','step','far','uncertain','turnSide','sideArms',null])
        assert.deepEqual(cues(issue),[]);
    points[15].x=18;
    points[15].y=70;
    const [lower]=cues('raised');
    assert.ok(lower.dy>0 && lower.dx===0);
    assert.equal(cues('openArms').length,1);
    points[15].x=117; // Crossed hands.
    assert.deepEqual(cues('raised'),[]);
    points[15].x=5; // Cannot fit an arrow in the visible frame.
    assert.deepEqual(cues('raised'),[]);
    points[15].x=45;
    points[15].visible=.4;
    assert.deepEqual(cues('arms'),[]);
    subject.confidence=.6;
    assert.deepEqual(cues('stance'),[]);
}

// Perspective raises the nearer shoulder and lowers the nearer foot.
// Roll, uncorroborated depth, low confidence and small offsets must not
// independently block a front capture. Exercise both raw camera directions.
for (const sign of [1,-1]) {
    const width=140;
    const outline=new Uint8Array(width*256);
    const subject={...sample,span:Array(200).fill(.24),top:28,left:70,mask:outline};
    for (let y=185;y<228;y++) {
        if (y<225 || sign>0) outline.fill(1,y*width+46,y*width+58);
        if (y<225 || sign<0) outline.fill(1,y*width+82,y*width+94);
    }
    const coords=new Float32Array(33*5);
    const xyz=new Float32Array(33*3);
    for (const [i,x,y] of [[11,19,50],[15,48,99],[23,10,100],[27,19,215]]) {
        coords.set([128+x,y,0,5,5],i*5);
        coords.set([128-x,y,0,5,5],(i+1)*5);
        xyz.set([x,0,sign*2],i*3);
        xyz.set([-x,0,0],(i+1)*3);
    }
    coords[11*5+1]+=sign;
    const body=()=>readPose({
        Identity:{data:coords},Identity_1:{data:[.99]},
        Identity_2:{data:new Float32Array(256*256)},Identity_4:{data:xyz},
    },width).pose;
    const check=()=>posture('front',subject,body(),width);
    assert.equal(body().nearer,sign);
    assert.equal(check(),'square');
    coords[11*5+1]-=2*sign;
    assert.equal(check(),null);
    coords[11*5+1]+=2*sign;
    xyz[23*3+2]*=-1;
    assert.equal(check(),null);
    xyz[23*3+2]*=-1;
    coords[27*5+3]=1;
    assert.equal(check(),null);
    coords[27*5+3]=5;
    outline.fill(1,227*width+46,227*width+94);
    assert.equal(check(),null);
}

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
