// Small original posture studies. Each example carries a text label and a
// check or cross so the instructions also work without colour.
import { say } from './language.mjs';

function phone(index) {
    const [x,y,angle] = [[18,36,0],[18,12,17],[18,60,-17]][index];
    const post = Math.max(51,y+7);
    return `<path d="M5 69H109" stroke="#bbc6bb"/>
        <path d="M${x} ${y}V${post}L7 69M18 ${post}L29 69" stroke="#3f5a55" stroke-width="2"/>
        <g transform="translate(${x} ${y}) rotate(${angle})">
            <rect x="-5" y="-10" width="10" height="20" rx="2" fill="#304c4b"/>
            <circle cx="2" cy="-6" r="1.4" fill="#fff"/>
            <path d="M7 0H84" stroke="currentColor" stroke-width="2" stroke-dasharray="3 3"/>
        </g>
        <g transform="translate(90,4)">
            <ellipse cx="0" cy="5" rx="4.6" ry="5.2" fill="#bd805d"/>
            <path d="M-5 5Q-5 -2 1 0Q6 0 4 8L1 5L-2 2Z" fill="#473635"/>
            <path d="M0 12V33" stroke="#2f7265" stroke-width="11"/>
            <path d="M0 33L1 47L0 62H-5" stroke="#314a51" stroke-width="7"/>
            <path d="M1 15L-1 26L-3 36" stroke="#e7ac80" stroke-width="3.5"/>
        </g>
        <path d="M79 36H100" stroke="#d27538" stroke-width="3"/>`;
}

function arms(index) {
    const angle = [27, 2, 87][index];
    const arm = (sign) => `<g transform="translate(56 24) scale(${sign} 1) translate(12 0) rotate(${-angle})">
        <path d="M0 2L0 19L1 38" stroke="#cf8a62" stroke-width="6"/>
        <path d="M0 1L0 8" stroke="#347c6d" stroke-width="8"/>
        <path d="M1 36L1 42" stroke="#cf8a62" stroke-width="5"/>
    </g>`;
    return `<path d="M47 52L43 78H69L65 52" fill="#324c53"/>
        <path d="M53 12V20H59V12" fill="#c98864"/>
        <ellipse cx="56" cy="10" rx="6.8" ry="7.7" fill="#df9f74"/>
        <path d="M49 10Q48 1 56 2Q64 1 63 10L57 6L51 8Z" fill="#493332"/>
        <path d="M52 19Q56 24 60 19L68 21L65 45L66 56Q56 59 46 56L47 45L44 21Z" fill="#327869"/>
        ${arm(-1)}${arm(1)}
        ${index===0?'<path d="M42 46H29M33 42L29 46L33 50M70 46H83M79 42L83 46L79 50" stroke="#185b51" stroke-width="2.2"/>'
            :index===1?'<path d="M34 32L34 59M78 32L78 59" stroke="currentColor" stroke-width="2.2" stroke-dasharray="4 3"/>'
            :'<path d="M21 35V55M16 50L21 55L26 50M91 35V55M86 50L91 55L96 50" stroke="currentColor" stroke-width="2.2"/>'}`;
}

function feet(index,practice=false) {
    // Viewed from above. Camera at the bottom, both toes point to the right.
    const foot = (sign) => `<g transform="translate(${56+sign*(index===2?14:0)} ${26+sign*12}) scale(1 ${sign})">
        <path d="M-14 -4Q-21 -4 -21 1Q-21 6 -15 6L-2 5Q13 8 14 3Q17 -5 8 -6Q0 -7 -4 -3Z" fill="currentColor"/>
        <g fill="currentColor">
            <circle cx="18" cy="-4.5" r="2.6"/><circle cx="18" cy=".8" r="2"/>
            <circle cx="16.5" cy="4.7" r="1.55"/><circle cx="13.5" cy="7" r="1.3"/>
            <circle cx="10.5" cy="8" r="1"/>
        </g>
    </g>`;
    return `<path d="M56 59V8" stroke="#98aaa6" stroke-width="1.4" stroke-dasharray="2 3"/>
        <g ${practice ? 'class="turn-feet"' : ''} transform="rotate(${index===1?34:0} 56 26)">
            ${foot(-1)}${foot(1)}
            ${index===0?'<path d="M33 5V46'+(practice?'':'M82 26H96M91 21L96 26L91 31')+'" stroke="currentColor" stroke-width="2"/>':''}
        </g>
        <rect x="44" y="57" width="24" height="14" rx="3" fill="#304c4b"/>
        <path d="M50 57L52 54H60L62 57" fill="#304c4b"/>
        <circle cx="56" cy="64" r="4" stroke="#f6f8f4" stroke-width="1.6"/>`;
}

export function turnDiagram() {
    return `<svg viewBox="10 -11 92 88" fill="none" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <circle cx="56" cy="26" r="32" stroke="#bdd3c6" stroke-dasharray="2 3"/>
        <path d="M56 -6V53M24 26H88" stroke="#809d93" stroke-width="1.5"/>
        <circle cx="56" cy="26" r="2.5" fill="#a45120"/>
        ${feet(0,true)}
        <path class="turn-arc" d="M72 54A32 32 0 0 0 88 26L83 32M88 26L92 33" stroke="#a45120" stroke-width="2.2"/>
    </svg>`;
}

export function floorGuide() {
    return `<details class="floor-guide">
        <summary>${say('用地面十字對準 90°','Line up a 90° turn')}<i data-icon="down"></i></summary>
        <div class="floor-info">
        <p>${say('用地磚接縫或平貼的膠帶做十字。交點在兩腳之間，一條線指向鏡頭。',
            'Use tile seams or tape to mark a cross between your feet. Point one line at the camera.')}</p>
        <div class="floor-steps">
          <figure>${turnDiagram()}<figcaption>1 · ${say('腳尖朝鏡頭','Face the camera')}</figcaption></figure>
          <figure>${turnDiagram()}<figcaption>2 · ${say('腳尖朝左或右','Face left or right')}</figcaption></figure>
        </div>
        <p>${say('在側方選個與眼睛同高的目標。肩髖一起轉，腳尖順著橫線。平視目標，別回頭看手機。',
            'Pick an eye-level spot along the other line. Turn shoulders, hips and toes to face it. Keep looking ahead.')}</p>
        </div>
    </details>`;
}

export function diagrams(view) {
    const {draw,title,labels} = {
        setup:{
            draw:phone, title:say('鏡頭高度','Lens height'),
            labels:[say('齊腰水平','Waist level'),say('從上往下','Too high'),say('從下往上','Too low')],
        },
        front:{
            draw:arms, title:say('手臂與腰之間要有空隙','Leave space by the waist'),
            labels:[say('手臂微張','Arms out'),say('夾住腰側','Arms too close'),say('舉得太高','Arms too high')],
        },
        side:{
            draw:feet, title:say('從上往下看，鏡頭在圖的下方','Top view · Camera below'),
            labels:[say('腳跟對齊','Heels aligned'),say('沒轉到位','Partial turn'),say('前後跨步','Staggered feet')],
        },
    }[view];
    return `<div class="mini-guide">
        <h3>${title}</h3>
        <div class="examples-row">${labels.map((label,i)=>`<figure>
          <svg viewBox="0 0 112 76" fill="none" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${draw(i)}</svg>
          <figcaption><i data-icon="${i?'close':'check'}"></i><span class="sr-only">${i?say('避免','Avoid '):say('建議','Try ')}</span>${label}</figcaption>
        </figure>`).join('')}</div>
    </div>`;
}
