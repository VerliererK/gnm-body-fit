import assert from 'node:assert/strict';
import { localVoice, SpokenGuide } from '../scripts/browser/spoken.mjs';

const voices = [
    {lang:'zh-TW', name:'remote', voiceURI:'remote',localService:false},
    {lang:'en-US', name:'unmarked', voiceURI:'unmarked'},
    {lang:'zh-CN', name:'local Chinese', voiceURI:'cn', localService:true},
    {lang:'zh_Hant_TW', name:'local Taiwan', voiceURI:'tw', localService:true},
    {lang:'en-GB', name:'local English', voiceURI:'en', localService:true},
];
const events = [];
let active = voices;
globalThis.speechSynthesis = {
    getVoices:()=>active,
    speak:s=>events.push([s.voice.voiceURI,s.text]),
    cancel:()=>events.push('cancel'),
};
globalThis.SpeechSynthesisUtterance = class { constructor(text) { this.text = text; } };
assert.equal(localVoice(false), voices[3]);
assert.equal(localVoice(true), voices[4]);
assert.equal(localVoice(true,{getVoices(){throw Error('disabled');}}),null);
assert.equal(localVoice(false,{getVoices:()=>voices.slice(0,2)}),null);
const guide = new SpokenGuide(localVoice(false));
guide.announce('face camera',0);
guide.utterance.onend();
guide.update('left',2000);
guide.update('right',2400);
guide.update('left',3700);
guide.update('left',4400);
assert.deepEqual(events,[['tw','face camera']]);
guide.update('left',4600);
assert.equal(events.length,2);
guide.update(null,4700);
guide.update(null,4800);
assert.equal(events.at(-1),'cancel');
guide.update('left',5000);
guide.update('left',9000);
assert.equal(events.length,3);
guide.update('left',14000);
assert.equal(events.length,4);
guide.stop();
active = [voices[0],voices[1]];
guide.announce('never fall back',20000);
assert.deepEqual(events,[['tw','face camera'],['tw','left'],'cancel',['tw','left'],'cancel']);
console.log('Passed local voice selection, cooldown, cancellation and disappearing voices.');
