# 瀏覽器版建置與驗收

[繁體中文版](https://verliererk.github.io/gnm-body-fit/?lang=zh-TW) · [English app](https://verliererk.github.io/gnm-body-fit/?lang=en) · [Python 工作台](../README.zh-TW.md#python-工作台) · [WASM 數值比對](../wasm/README.md) · [手機拍攝驗收](phone-check.md)

## 在本機建置

從專案根目錄執行。使用 Python 3.12、uv、Rust 1.88 以上和 `wasm32-unknown-unknown` target。先用 `rustup target list --installed` 檢查，缺少時執行 `rustup target add wasm32-unknown-unknown`。

```bash
uv sync --locked
.venv/bin/python scripts/gnm_pages.py
.venv/bin/python -m http.server 8766 --bind 127.0.0.1 --directory outputs/samples/pages
```

開啟 [http://127.0.0.1:8766/](http://127.0.0.1:8766/)。只提供 `outputs/samples/pages/` 這個靜態目錄。重新建置會替換該目錄。網站需要 HTTPS 或 loopback 才能使用相機、Web Crypto 和 service worker。測試更新時請關閉舊分頁再開啟，既有分頁會繼續使用它載入的版本。

[建置腳本](../scripts/gnm_pages.py)以固定清單打包前端與兩組已驗證的公開範例。首次建置需要網路下載 [GNM、PP-MattingV2](../models/README.md)、[MediaPipe Pose](../models/licenses/NOTICE.md)、ONNX Runtime Web 的固定版本和授權文字。每個下載檔都核對大小和 SHA-256。建置時只從 npm 壓縮檔取出指定檔案，不執行套件安裝腳本。Rust crate 使用 `--locked --offline`，不需要額外 crate。

## 運算與隱私

| 步驟 | 實作 |
| --- | --- |
| 相機與選圖 | 取得單張已轉正的影像，長邊最多 1,800 px。只把畫面像素交給本機處理。手機的影像格式與相機權限取決於瀏覽器 |
| 即時提醒 | 選用的 MediaPipe Pose 在單獨的 worker 分析中央 256 × 256 畫面，估計輪廓、肩肘腕、髖膝踝。低信心或方向不明時不會啟動自動快門。姿勢資料僅供預覽 |
| 去背 | 一般照片使用 PP-MattingV2 和單執行緒 ONNX Runtime Web WASM。透明與黑白圖可跳過這一步。正式擬合重新取得剪影 |
| 檢查 | 提取最大連通區的 200 層輪廓，檢查截邊、手臂間隙、腳距與視角。正式照片另用兩個[研究模型](../models/README.md)檢查頭腳缺漏和俯仰。提醒限於可見輪廓，無法確認實際關節或鏡頭角度 |
| 擬合 | Rust WASM 由兩張剪影、身高和選填體重求解 115 維 GNM 參數。支援 SIMD 和純量版。PP-MattingV2 的 Web runtime 需要 SIMD |
| 輪廓對照 | 把模型軀幹和皮尺投影到正面與側面。預設顯示擬合用的剪影，按「對照原圖」才會顯示照片，切回 3D 會關閉原圖。水平皮尺可在兩種檢視間同步調整 |
| 匯出 | 以完成的網格顯示 3D 皮尺。GLB 和 OBJ 採用公尺，CSV、JSON 顯示公分。JSON 含身高、選填體重與診斷資訊。匯出檔請妥善保存 |

應用程式不會上傳照片、輸入值或模型。網路請求用來取得同站的公開檔案。GitHub Pages 會收到一般網站的請求資訊。語言切換使用 `?lang=en` 或 `?lang=zh-TW`。service worker 安裝時用建置清單的 SHA-256 完整性資訊取得靜態程式、圖示與範例。新版本會等待舊分頁關閉，避免在擬合期間換版。出現更新提示時，請先下載需要的結果，關閉所有 GNM Body Fit 分頁後再開啟。

「離線使用」可先下載全部公開資產，建議使用 Wi-Fi。開啟面板時會逐檔核對模型大小和 SHA-256。暫停、關閉或中斷後，已驗證的完整檔案會保留，未完成的檔案從頭下載。看到「已備妥」再離線。無法使用 Cache Storage 時，仍可在線上建模。瀏覽器可能因儲存空間不足而移除檔案。

## 裝置相容性

| 缺少的功能 | 還能使用的功能 |
| --- | --- |
| 相機權限 | 連拍開啟失敗時可直接選擇正面照。也可回到首頁，從相簿各選一張。 |
| 相機 API | 在相機 App 拍好再選圖，仍可去背、檢查與建模。 |
| WebGL | 改用 Canvas 2D 軟體繪圖，仍可旋轉、量測與下載。 |
| WebAssembly SIMD | 可用純量 WASM 處理黑白剪影、透明背景圖和 BodyM 範例。此模式的「離線使用」只下載建模、校正及輪廓檢查所需的檔案，約 56 MB。 |
| WebAssembly、Web Worker、Web Crypto 任一必要功能 | 網頁會停用建模。請在 HTTPS 或 loopback 使用新版瀏覽器，或使用本機 Python 工作台。 |

## 資料與拍攝操作

模型檔名帶有內容摘要，版本間能重用相同的檔案。[載入程式](../scripts/browser/resources.mjs)在裝置上逐檔檢查快取與下載內容，只儲存建置清單中的公開檔案。若快取中的模型未通過完整性檢查，連線時會重新下載這個檔案。GNM 身形基底與校正係數直接讀入 WASM 的目標區段，再對該段核對摘要。

「清除」會關閉運算 worker、移除當次結果、清空縮圖與欄位。切到背景時相機會停止。相簿原檔、主動下載的 CSV、JSON、GLB、OBJ 繼續由使用者保管。

觸控裝置若提供 `DeviceOrientationEvent`，可按相機上方的「水平儀」，需要權限時再由瀏覽器詢問。只使用 `beta`、`gamma` 和螢幕方向，估算手機前後傾與左右歪的幅度。兩者在約 3° 內會顯示接近水平，請另行確認鏡頭高度。這是架設手機時的參考值，與鏡頭光學、人物站位和透視校正無關。未開啟、無資料或拒絕權限也能拍照。

單張相機預設是一般 10 秒倒數。選「站穩拍」並按「開始」後才會啟用自動快門。至少 3 次檢查通過且跨越 1 秒才開始 3 秒倒數，倒數中仍會檢查。最後一張也會獨立確認，符合條件才進入預覽。可隨時取消。90 秒無法確認或模型無法載入時會停止等待，恢復一般倒數，需重新按快門。此功能可能受遮擋、寬鬆衣物、側身幅度或光線影響。建議直式拍攝，橫式請站在畫面中央。

「正側面連拍」可先看 12 秒示範。畫面顯示全身站姿與俯視腳印，並使用實拍的提示音及選用的本機語音。示範不存取相機、不分析姿勢、不下載模型，可重播、靜音或返回設定。切到背景會停止示範。若聽不見聲音，可先檢查手機的靜音和媒體音量，或請他人協助按畫面提示拍攝。

實拍先按「開啟相機」，再按「開始連拍」。聽見快速兩聲或看到「原地轉 90°」再轉身，留在原地看向前方。相機會重新檢查側面，再次站穩才開始第二次倒數。長聲表示兩張都拍完。兩張並排確認，可重拍其中一張。若第二張無法完成，可先接受正面再另拍側面。相機停格或轉向時會重設自動倒數。模型下載失敗可在分頁仍開著時重試，關閉處理中斷視窗將捨棄新照片。

連拍預設開啟「人物偏小時，自動放大中央取景」。先看正面全幅預覽，人物約佔畫面高度 30% 至 60%、估計至少有 280 個原始垂直像素、姿勢模型信心值至少 0.9 且四周能留白時，才會在畫面中央取景。第一輪需站穩至少 1 秒、通過 3 次檢查。裁切最多 2.4 倍，預覽和實拍使用同一比例，重新檢查站姿、留白和穩定度才開始倒數。側面和單張重拍沿用倍率，不會隨著人走動調整。裁切不會增加原始解析度，也無法修正透視。若想用完整畫面，可以在連拍設定關閉。相簿和一般單張拍攝沿用原取景。

連拍時，若取景比例相同，第二張會參照第一張在畫面上的位置、可見高度及小腿輪廓，提醒你回到原位或對齊腳跟。確認前用相同鏡頭補拍側面時，站穩拍仍會參照正面站位。手動重拍正面後，舊站位會清除。這些提示無法量出實際站距。若已經站好但持續收到提醒，可改用單張倒數。倒數及等待站穩期間，支援的瀏覽器會嘗試保持螢幕亮起。拍完、取消或切到背景會釋放螢幕喚醒鎖，無法取得時仍可拍攝。

連拍的語音指引預設關閉。瀏覽器若能提供介面語言的本機語音，可在連拍的提示音下方勾選「加上本機語音指引」。開拍後會朗讀固定的姿勢與轉身提示，持續一段時間的問題才會播報。每次播報都要重新確認該語音標記為 `localService`，無法確認時只使用畫面與提示音。沒有語音輸入，也不會朗讀個人資料。

「姿勢對照」顯示實際用於擬合的剪影與示範站姿，可切換全身、軀幹與雙腳。兩者依可見身高縮放，方便比對手臂空隙、肩髖朝向與腳跟位置。這個畫面不表示原始相片的留白量。請用「檢查剪影」對照原圖。拍攝警示旁的連結會開啟相應站姿或相機擺法，從結果頁開啟時可保留目前模型。

「檢查剪影」中，綠色代表保留的區域。使用雙指縮放或按 ＋、－，按倍率回到全圖。選「移動」拖曳定位。沿原圖看得見的邊緣補回或擦除，畫筆旁的放大鏡顯示實際位置。可復原及重做最近 12 筆，或按「還原剪影」回到初始去背結果。按「套用剪影」才生效，關閉會捨棄這次的筆畫。JSON 的 `diagnostics.edited_views` 列出手動修改過的視角。

若原圖本身有裁切，請重拍。俯拍或仰拍提醒由正側面合併判斷，可能誤報。網站不會自動改動剪影或套用透視校正。JSON 的 `diagnostics.capture_advice` 單獨列出拍攝提示代碼。提醒模型無法下載時，仍可建模。

## 可重跑的測試

[數值驗證](../wasm/README.md)需要 Node.js 22 以上。下列瀏覽器測試另外需要已安裝的 Chromium 和 `playwright-core`。將 `CHROMIUM_EXECUTABLE` 設為已安裝瀏覽器的絕對路徑，若 Node.js 無法解析套件，另設 `PLAYWRIGHT_CORE`。

```bash
PYTHONPATH=scripts .venv/bin/python -m unittest discover -s tests -p test_pages.py -v
.venv/bin/python scripts/gnm_wasm.py --browser --simd --extended
.venv/bin/python scripts/gnm_browser_check.py --photos
.venv/bin/python scripts/gnm_pose_check.py --count 128 --seed 541298
node tests/pages_smoke.mjs http://127.0.0.1:8766/
node tests/pages_camera.mjs http://127.0.0.1:8766/
node tests/pages_guidance.mjs http://127.0.0.1:8766/
node tests/pages_mask.mjs
node tests/pages_editor.mjs http://127.0.0.1:8766/
node tests/pages_framing.mjs
node tests/pages_spoken.mjs
node tests/pages_live.mjs http://127.0.0.1:8766/
node tests/pages_practice.mjs http://127.0.0.1:8766/
node tests/pages_selfie.mjs http://127.0.0.1:8766/
node tests/pages_distance.mjs http://127.0.0.1:8766/
node tests/pages_recovery.mjs http://127.0.0.1:8766/
node tests/pages_fallbacks.mjs http://127.0.0.1:8766/
node tests/pages_offline.mjs outputs/samples/pages
```

- `gnm_browser_check.py` 在建置完成後用 Node.js 與 Python 比對兩組公開 BodyM 正側面及人工截短後的 52 組輪廓。加上 `--photos` 會暫時啟動 loopback，用 Chromium 讀取公開 BodyM 剪影、COMFI 照片及 HSRD-100 彩色投影，逐像素比對清理後的剪影，再檢查有無體重的 19 項尺寸。HSRD-100 圖片不會打包到網站。
- `pages_smoke.mjs` 比對公開 BodyM、COMFI 範例的結果，測試語言切換、交換與重複照片、修正剪影、皮尺、正側面輪廓疊圖、四種下載、資料清除、請求範圍和離線重載後的實拍擬合。
- `pages_mask.mjs` 檢查二值筆畫與復原紀錄大小。`pages_editor.mjs` 用公開剪影驗證雙指縮放、單筆修改、取消、鍵盤復原與重做、重新擬合、還原結果與匯出的修改標記。
- `pages_guidance.mjs` 驗證正側面任一張先拍、身高與體重欄位導引、姿勢局部對照、重拍取消與從結果返回。
- `pages_camera.mjs` 使用公開剪影模擬攝影機，檢查水平儀與權限、自拍倒數、換鏡頭、重拍、相機權限遭拒和串流釋放。此測試不使用實體鏡頭。
- `pages_framing.mjs` 以固定輸入測試左右鏡像、入鏡位置與倒數。 `pages_live.mjs` 使用 COMFI 和 BodyM 公開素材模擬相機，實跑 MediaPipe Pose、站位修正、姿勢提示、倒數中斷、穩定後拍照和重拍。
- `pages_practice.mjs` 驗證連拍示範的 Web Audio 計時、靜音、重播、切到背景、聲音權限失效，以及中英文直橫式介面。檢查全程未要求相機或下載模型。實機音量仍須另測。
- `pages_spoken.mjs` 驗證只使用本機語音，檢查提示節奏、取消與語音失效的處理。`pages_selfie.mjs` 驗證正側面連拍、轉身前等待、單張重拍、只用正面與取消。`pages_recovery.mjs` 在隔離的 Chromium 中模擬中斷與不完整下載、姿勢模型失效、相機中途關閉及切到背景。
- `pages_distance.mjs` 以佔畫面高度約 38% 的公開素材模擬遠距連拍，檢查置中、前後偏離站位、裁切倍率、留白、姿勢複檢、單張重拍、擬合和關閉自動取景。
- `pages_offline.mjs` 直接讀取網站目錄，在獨立的 loopback 站點測試暫停續傳、下載中斷、空間不足、同大小錯誤內容、截短檔案、選擇性修復、兩分頁等待更新和斷網後重新建模。
- `pages_fallbacks.mjs` 在既有 Chromium 關閉 WebGL，模擬缺少 SIMD、相機 API 或 WebAssembly，以及拒絕權限。實際載入純量 WASM 建模，檢查畫面、水平皮尺、模型請求與選圖。
- 接受網址的指令也可將最後一個參數換成 `https://verliererk.github.io/gnm-body-fit/`，用新的 Chromium 使用者環境驗收已發布的版本。
- 同剪影與 Python 的胸、參考腰、臀圍各需在 0.1 cm 內，其他各項在 0.2 cm 內。此門檻是數值一致性要求。與人體實測的差異請見[驗證指南](validation.md#如何解讀)。

## 即時站姿的合成測試

[`gnm_pose_check.py`](../scripts/gnm_pose_check.py) 對每種 GNM 身形用相同鏡頭投影 12 個情境。手機固定在身高中點、距離 3–4 m，左右轉各半。將 480 × 640 二值圖送入 Chromium，走與相機相同的 256 × 256 MediaPipe Pose、WASM 剪影分析和連拍站位檢查。只測單幀能否進入等待站穩的狀態。每次報告會寫到 `outputs/evaluation/pose/`。

下表使用與開發時不同的 128 個 seed，從 541298 起算，共 1,536 張。結果取自本機 Chromium 159。無提醒表示當下沒有偵測到問題。有提醒包含無法確定方向的情況。

| 畫面 | 無提醒 | 有提醒 |
| --- | ---: | ---: |
| 依指引站立，正面 ±3° | 128 | 0 |
| 依指引站立，側面 90° ±3° | 126 | 2 |
| 正面，手臂貼腰或舉高 | 0 | 256 |
| 正面，雙腳過近或過寬 | 0 | 256 |
| 正面，雙腿近乎平行 | 125 | 3 |
| 正面，偏轉 15° | 19 | 109 |
| 正面，偏轉 35° | 0 | 128 |
| 側面，少轉 15° | 27 | 101 |
| 側面，少轉 35° | 0 | 128 |
| 側面，比正面遠 80 cm | 0 | 128 |

鏡頭近似水平時，轉身會讓靠近鏡頭的肩膀看起來偏高、同一側的腳底偏低。正面檢查會交叉核對這個現象和肩、髖相對深度，無法直接從剪影還原轉角。合成資料的動作和背景都很單純。真人的衣物、身體不對稱、鏡頭歪斜、光線與遮擋都可能造成漏報或誤報，亦可能無法區分背面與正面。仍需按[手機拍攝驗收](phone-check.md)實測連續畫面和使用體驗。

## 發布範圍

[GitHub Actions](../.github/workflows/deploy-pages.yml)在 `main` 更新涉及建置的檔案時先跑 Rust、Python 及 JS 的移植測試，再推送單獨的網站目錄到 GitHub Pages。研究資料、參考尺寸、Python 工作台的輸出及個人照片都不列入建置。網站公開的模型包含由 GNM Body V4 轉換的固定姿勢基底、由 BodyM 與模擬樣本訓練的校正係數、PP-MattingV2 及 MediaPipe Pose 的 ONNX 檔。BodyM 的示範內容和校正限非商業研究。詳見[第三方授權](../models/licenses/NOTICE.md)。
