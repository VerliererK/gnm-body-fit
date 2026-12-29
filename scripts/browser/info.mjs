import { $, say, t } from './language.mjs';
import { panel } from './guide.mjs';

const link = (href, name) => `<a href="${href}" target="_blank" rel="noopener noreferrer">${name} <i data-icon="out"></i></a>`;
const note = (zh, en) => `<p>${say(zh,en)}</p>`;

$('privacy').onclick = () => panel(t('private'), `
    <h3>${say('你的照片只在這裡使用','Your photos stay here')}</h3>
    ${note('照片、剪影、身高、體重和 3D 模型只在這個分頁處理。網頁不會上傳這些資料，也不使用分析追蹤。','Photos, masks, height, weight and the 3D model are processed in this tab. This app does not upload them or run analytics.')}
    ${note('相機需要你的許可，不會開啟麥克風。即時提醒、站穩拍和連拍會在裝置上估計畫面中央的輪廓和關節位置。關閉提示或結束拍攝時，會停止分析並釋放預覽資料。連拍的照片需要你確認後才會用來建模。','Camera access requires permission. The microphone stays off. Live tips, Steady and paired capture estimate outlines and joint positions on this device. Analysis stops and preview data is released when you turn off tips or finish shooting. Paired shots are used for fitting only after you confirm them.')}
    ${note('按「水平儀」才會讀取手機的傾斜資料，僅用於畫面提示。關閉它、切換鏡頭或開始拍攝後就停止讀取。','Level reads phone tilt only after you select it. The reading is for framing and stops when you turn it off, switch cameras or start capture.')}
    ${note('選用語音指引時，瀏覽器只使用標示為本機的語音朗讀固定的站姿提示。語音不包含身高、體重或量測值。','Optional spoken guidance reads fixed posture prompts using a voice marked as local by your browser. It never reads height, weight or measurements.')}
    <h3>${say('連線與儲存','Network and storage')}</h3>
    ${note('瀏覽器會向 GitHub Pages 下載程式、公開示範與模型。GitHub 會收到一般網站請求資訊，例如 IP 位址。公開檔案可快取在裝置上供離線使用。','The browser downloads app files, public examples and models from GitHub Pages. GitHub receives normal request information such as your IP address. Public files can be cached on the device for offline use.')}
    ${note('按「清除」可移除分頁中的照片、數值和模型。原本的照片和你主動下載的檔案由你保管，需要自行刪除。','Clear removes the photos, values and model from this tab. Original photos and files you download remain under your control.')}
    <div class="modal-actions"><button class="primary" data-close>${say('知道了','Got it')}</button></div>`,'info');

$('about').onclick = () => panel(t('sources'), `
    ${note('僅供非商業研究。請使用本人或經同意的成人照片，估計尺寸若用於衣物選擇，請先在相同高度用皮尺複核。','For non-commercial research only. Use photos of yourself or consenting adults. Check important sizing decisions with a tape at the same level.')}
    <h3>BodyM · Amazon Science</h3>
    <p>${link('https://registry.opendata.aws/bodym/','BodyM')} · ${link('https://arxiv.org/abs/2210.05667','Ruiz et al.')} ·
    ${link('https://creativecommons.org/licenses/by-nc/4.0/','CC BY-NC 4.0')}</p>
    ${note('示範使用原始 Test-B 剪影。校正資料由 BodyM 與 GNM 模擬樣本訓練，轉為瀏覽器可讀的係數。','The demo uses original Test-B masks. Calibration is trained on BodyM and simulated GNM samples and converted to browser coefficients.')}
    <h3>COMFI · Chalabi et al. (2025)</h3>
    <p>${link('https://doi.org/10.5281/zenodo.17223909','COMFI')} · ${link('https://creativecommons.org/licenses/by/4.0/','CC BY 4.0')}</p>
    ${note('採用第 2 號相機的靜止與行走影格，各自加強臉部模糊後轉為 PNG。','The static and walking frames from camera 2 have additional face blur and were converted to PNG.')}
    <h3>${say('模型和運算','Models and runtime')}</h3>
    <p>Google GNM Body V4 · ${link('./GNM-LICENSE.txt','Apache-2.0')}<br>
    ${say('由原模型投影為 115 維 A 姿勢基底。','Projected to a 115-mode A-pose basis.')}</p>
    <p>PaddleSeg PP-MattingV2 · t04glovern ONNX · ${link('./PP-MattingV2-LICENSE.txt','Apache-2.0')}</p>
    <p>MediaPipe Pose · ${link('https://github.com/opencv/opencv_zoo/tree/48b10fa505aeb51fbd127fc60a5c660040e823b7/models/pose_estimation_mediapipe','OpenCV Zoo')} · ${link('./MediaPipe-Pose-LICENSE.txt','Apache-2.0')}<br>
    ${say('即時拍攝引導使用關節估計。建模只使用正式照片的剪影與輸入的身高及選填體重。','Joint estimates guide live capture. Fitting uses the final silhouettes, height and optional weight.')}</p>
    <p>Microsoft ONNX Runtime Web 1.31.1 · ${link('./onnxruntime-LICENSE.txt','MIT')} · ${link('./onnxruntime-ThirdPartyNotices.txt','Notices')}</p>
    <p>${link('https://github.com/VerliererK/gnm-body-fit/blob/main/models/licenses/NOTICE.md',say('完整第三方聲明','Complete third-party credits'))}</p>`,'info');
