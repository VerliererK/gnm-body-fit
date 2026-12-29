import { $, say, t } from './language.mjs';
import { assets } from './assets.mjs';
import { panel } from './guide.mjs';
import { asset, missingAssets, modelCache, scratchSpace } from './resources.mjs';
import { simd } from './support.mjs';

export async function register() {
    if (!('serviceWorker' in navigator)) return;
    try {
        const registration = await navigator.serviceWorker.register('./sw.js',{ updateViaCache:'none' });
        const update = () => {
            const next = registration.installing;
            const notify = () => {
                if (navigator.serviceWorker.controller && (registration.waiting || next?.state==='installed'))
                    $('update-note').hidden = false;
            };
            next?.addEventListener('statechange',notify);
            notify();
        };
        registration.addEventListener('updatefound',update);
        update();
    } catch { /* The page also works online without a service worker. */ }
}

function status() {
    return new Promise(resolve=>{
        const service = navigator.serviceWorker?.controller;
        if (!service) return resolve(null);
        const channel = new MessageChannel();
        const finish = result => {
            clearTimeout(timeout);
            channel.port1.close();
            resolve(result);
        };
        const timeout = setTimeout(()=>finish(null),7000);
        channel.port1.onmessage = ({data}) => finish(data);
        service.postMessage('status',[channel.port2]);
    });
}

const remaining = list => list.reduce((sum,key)=>sum+assets[key].bytes,0);
const sizeText = bytes => {
    if (bytes && bytes<100000) return Math.ceil(bytes/1000)+' KB';
    return (bytes<1e7 ? (bytes/1e6).toFixed(1) : Math.ceil(bytes/1e6))+' MB';
};

$('offline').onclick = async () => {
    panel(t('offline'),`
        ${simd ? '' : `<p class="notice">${t('maskOnly')}</p>`}
        <p>${say('建議用 Wi-Fi 下載。中斷後可繼續，已驗證的分段會保留。之後可用同一瀏覽器離線開啟。儲存空間不足或清除網站資料後，可能需要重新下載。','Use Wi-Fi to save public files for offline use in this browser. You can resume from the last verified part. Storage pressure or clearing site data may remove these files.')}</p>
        <div id="offline-state" class="notice" role="status"></div>
        <progress id="offline-progress" aria-label="${t('offline')}" hidden></progress>
        <div class="modal-actions">
          <button id="offline-stop" class="outline" hidden>${say('暫停下載','Pause download')}</button>
          <button id="prepare" class="primary" disabled><i data-icon="download"></i><span></span></button>
        </div>
        <p>${say('iPhone 可以在 Safari 的分享選單選擇「加入主畫面」。Android 可使用瀏覽器選單的「安裝應用程式」。在主畫面開啟後，請再檢查一次離線狀態。','On iPhone, use Safari’s Share menu and choose Add to Home Screen. On Android, use Install app from the browser menu. Open from your home screen and check offline access again.')}</p>
        <small class="hint" id="revision"></small>`,'info');
    const state = $('offline-state'), progress = $('offline-progress'), button = $('prepare');
    const pause = $('offline-stop');
    const here = () => $('modal').open && $('offline-state')===state;
    let pending, needed, cache;
    const verified = new Set();
    $('modal').addEventListener('close',()=>pending?.abort(),{once:true});
    const checking = say('檢查中…','Checking…');
    const unavailable = say('目前尚未啟用離線儲存。請確認允許網站資料，連線後重試。','Offline storage is unavailable. Allow site data and try again online.');
    const storageIssue = say('無法儲存公開檔案。請確認剩餘空間與瀏覽器設定。','Could not save public files. Check free space and browser settings.');
    const retry = say('重試','Retry');
    function offer(text,label,action) {
        state.textContent = text;
        progress.hidden = pause.hidden = true;
        button.querySelector('span').textContent = label;
        button.disabled = button.hidden = false;
        button.onclick = action;
    }
    async function inspect(reason='') {
        pending = new AbortController();
        const { signal } = pending;
        button.hidden = false;
        button.disabled = true;
        progress.hidden = pause.hidden = true;
        state.textContent = checking;
        button.querySelector('span').textContent = checking;
        try {
            const info = await status();
            if (!here()) return;
            if (!info?.ready || !(cache = await modelCache()))
                return offer(unavailable,retry,()=>inspect());
            $('revision').textContent = 'GNM Body Fit · '+info.revision;
            needed = await missingAssets(cache,signal,verified);
            if (!here()) return;
            if (!needed.length) {
                button.hidden = true;
                state.textContent = simd
                    ? say('已備妥全部公開資產，可離線處理照片與建立模型。','Ready to process photos and fit models offline.')
                    : say('已備妥剪影建模所需的檔案，可離線使用。','Ready to fit silhouettes offline.');
                return;
            }
            const message = say('還需要下載約 ','Remaining download: ')+sizeText(remaining(needed));
            offer(reason ? reason+' '+message : message,
                reason ? say('繼續下載','Resume download') : say('下載公開資產','Download public assets'),download);
        } catch {
            if (here()) offer(storageIssue,retry,()=>inspect());
        }
    }
    async function download() {
        pending = new AbortController();
        const { signal } = pending;
        button.hidden = button.disabled = true;
        progress.hidden = pause.hidden = false;
        pause.disabled = false;
        pause.onclick = () => { pause.disabled = true; pending.abort(); };
        const size = remaining(needed);
        progress.max = size;
        progress.value = 0;
        let offset = 0, reason = '';
        try {
            const scratch = scratchSpace(needed);
            for (const key of needed) {
                await asset(key,(_,n)=>{
                    if (!here()) return;
                    progress.value = offset+n;
                    state.textContent = say('正在下載公開資產','Downloading public assets')+' · '+
                        sizeText(offset+n)+' / '+sizeText(size);
                },{ cache,signal,required:true,scratch });
                verified.add(key);
                offset += assets[key].bytes;
            }
        } catch (error) {
            reason = signal.aborted ? say('下載已暫停。','Download paused.')
                : error.code==='integrity' ? say('檔案不完整，請重新下載。','File verification failed. Try again.')
                : error.code==='storage' ? storageIssue
                : say('下載中斷，請檢查網路。','Download interrupted. Check your connection.');
        }
        if (here()) await inspect(reason || storageIssue);
    }
    await inspect();
};
