# PWA 建置與驗收

[正式站](https://verliererk.github.io/gnm-body-fit/?lang=zh-TW) · [使用指南](guide.zh-TW.md) · [手機驗收](phone-check.md) · [WASM 數值比對](../wasm/README.md)

## 在本機建置

準備 Python 3.12、uv、Node.js 24、npm、Rust 1.88 以上與 `wasm32-unknown-unknown` target。從專案根目錄執行。首次下載公開模型需要網路。

```bash
uv sync --locked
rustup target add wasm32-unknown-unknown
.venv/bin/python scripts/gnm_pages.py
.venv/bin/python scripts/gnm_web_assets.py
npm --prefix web ci
npm --prefix web run check
npm --prefix web run preview
```

開啟 [http://127.0.0.1:4173/](http://127.0.0.1:4173/)。相機、Web Crypto 和 service worker 需要 HTTPS 或 loopback。預覽伺服器支援影片的 HTTP Range 請求，方便測試跳到指定站姿。

[gnm_pages.py](../scripts/gnm_pages.py) 預設將 GNM `jac_v`、PP-MattingV2 與 MediaPipe Pose 封裝為標準 FP16 資產（加上 `--fp32` 可切回原始 FP32 資產），與 WASM 和範例一併寫入 `outputs/samples/pages/`。[gnm_web_assets.py](../scripts/gnm_web_assets.py) 將引擎與授權檔放入 `web/public/engine/`，並建立 BodyM 預覽和圖示。更新模型或推論程式後，請依序重跑這兩步。Vite 會把 `web/public/` 的內容複製到網站，請勿放入私人資料。

## 自動測試

`npm --prefix web run check` 執行 TypeScript、Vitest 和正式建置。若要驗證離線更新和建模，請先完成建置，再使用已安裝的 Chrome 或 Chromium。預設執行檔為 `/usr/bin/google-chrome`，可用環境變數 `CHROMIUM_EXECUTABLE` 指定其他位置。

```bash
uv run --no-project --with playwright python web/scripts/verify_e2e.py
```

測試會在本機模擬離線重開、快取缺檔、更新中斷和修復，並以 Python 比對 BodyM 和 COMFI 各 19 項讀數。胸圍、參考腰圍、臀圍容許差異 0.1 cm，其他尺寸 0.2 cm。實拍誤差另見[驗證指南](validation.md)。

## 升級、發布與回滾

[GitHub Actions](../.github/workflows/deploy-pages.yml) 在 `main` 的建置相關檔案變更時執行測試，只把 `web/dist/` 上傳至 GitHub Pages。網站保留專案路徑 `/gnm-body-fit/`。網址參數 `?lang=en` 和 `?lang=zh-TW` 可指定介面語言。

- [Service worker](../web/public/sw.js) 依版本快取介面、教學和推論程式，核對 SHA-256 後才切換。更新後先儲存目前的結果，關閉舊分頁再重開。
- [資產載入器](../scripts/browser/resources.mjs) 從 `engine/` 下載模型，沿用原網站的快取名稱和檔案索引。相同且通過驗證的模型分段可直接重用。更換瀏覽器、清除網站資料或安裝到主畫面後，請重新檢查「離線資產」。
- 發布後請從正式站確認 3D 範例、離線檔案、相機與匯出。若建置或測試失敗，部署工作不會執行。若已發布的版本有問題，從 `main` 建立修復分支，對造成問題的合併提交執行 `git revert -m 1 <merge-sha>`，檢查差異後用 PR 合併回 `main`。首次切換前的版本是 `eb19068`。待 Pages 成功後關閉舊分頁，連線重開並檢查離線狀態。

## 既有引擎和研究測試

以下 `tests/pages_*.mjs` 的舊版介面測試與合成站姿實驗使用本機 `outputs/samples/pages/`。請勿將舊版介面測試指向正式 PWA。Chromium 測試需要已安裝的瀏覽器和 `playwright-core`。使用 `CHROMIUM_EXECUTABLE` 指定瀏覽器，必要時以 `PLAYWRIGHT_CORE` 指定套件位置。

```bash
.venv/bin/python -m http.server 8766 --bind 127.0.0.1 --directory outputs/samples/pages
```

另開終端機，依需要執行下列測試。

```bash
PYTHONPATH=scripts .venv/bin/python -m unittest discover -s tests -p test_pages.py -v
.venv/bin/python scripts/gnm_wasm.py --browser --simd --extended
.venv/bin/python scripts/gnm_browser_check.py --photos
.venv/bin/python scripts/gnm_browser_check.py --virtual-camera
.venv/bin/python scripts/gnm_pose_check.py --count 128 --seed 541298
.venv/bin/python scripts/gnm_pose_check.py --edges --count 64 --seed 918453
for lens in portrait standard landscape; do
  .venv/bin/python scripts/gnm_pose_check.py --count 64 --seed 854211 --lens "$lens"
done

# 只需 Node.js
node tests/pages_mask.mjs
node tests/pages_framing.mjs
node tests/pages_spoken.mjs

# 需要 Chromium 和本機靜態網站
node tests/pages_smoke.mjs
node tests/pages_dimensions.mjs
node tests/pages_editor.mjs
node tests/pages_safe_area.mjs
node tests/pages_guidance.mjs
node tests/pages_camera.mjs
node tests/pages_live.mjs
node tests/pages_lighting.mjs
node tests/pages_orientation.mjs
node tests/pages_practice.mjs
node tests/pages_selfie.mjs
node tests/pages_distance.mjs
node tests/pages_shot_review.mjs
node tests/pages_timed.mjs
node tests/pages_recovery.mjs
node tests/pages_fallbacks.mjs

# 自行啟動 loopback server
node tests/pages_offline.mjs outputs/samples/pages
```

- `gnm_browser_check.py` 在建置完成後用 Node.js 與 Python 比對兩組公開 BodyM 正側面及人工截短後的 52 組輪廓。加上 `--photos` 會暫時啟動 loopback，用 Chromium 讀取公開 BodyM 剪影、COMFI 照片及 HSRD-100 彩色投影，再檢查有無體重的 19 項尺寸（三圍 `<= 0.1 cm`、其餘 `<= 0.2 cm`）及 8 組長度標註的 3D 量測點：`--fp32` 建置核對剪影逐像素一致與 3D 標註點誤差 `<= 0.003 mm`；預設 FP16 建置對 BodyM 二值剪影與 COMFI／HSRD 去背剪影均核對 IoU `>= 0.9995`（並輸出差異像素數），3D 標註點改以歐氏距離 `<= 1 mm` 判定。HSRD-100 圖片不會打包到網站。
- `--virtual-camera` 以公開 BodyM 剪影和 COMFI 彩色影格生成 8 fps 的 Y4M 串流，在 loopback 網站透過 Chromium 虛擬攝影機與原生 `getUserMedia` 連拍，全程不使用實體鏡頭。一次只暫存一部影片，需約 290 MB 可用空間。BodyM 測直式、遠距 2 倍中央取景、橫式和定時拍，一律逐像素比對原始遮罩與取景範圍。COMFI 以定時拍擷取兩張彩色影像，將相同快門影格送進 Python 與瀏覽器版 PP-MattingV2：`--fp32` 建置逐像素核對去背結果並要求 19 項最大差 `<= 0.00006 cm`；預設 FP16 建置由編輯器讀回二值遮罩核對摘要與寬高後，對同快門影格的 Python 結果檢查 IoU `>= 0.9995`，19 項尺寸維持三圍 `<= 0.1 cm`、其餘 `<= 0.2 cm`。每組都檢查鏡頭釋放與下載的 JSON。JSON 的 cm 值保留四位小數。實際手機的鏡頭、感測器、音量與動作仍需另行驗收。
- `pages_smoke.mjs` 比對公開 BodyM、COMFI 範例的結果，測試語言切換、交換與重複照片、皮尺、正側面輪廓疊圖、四種下載、資料清除、請求範圍和離線重載後的實拍擬合。
- `pages_dimensions.mjs` 用 BodyM 和 COMFI 範例測試 WebGL 及 Canvas 2D。從 WebGL 讀回投影參數，核對虛線、端點與模型是否對齊。兩種繪圖方式都會檢查身高線和肩寬線是否在模型外，並測試旋轉、最大縮放、直橫式切換、雙語、皮尺切換和清除後重新建模。
- `pages_mask.mjs` 檢查二值筆畫與復原紀錄大小。`pages_editor.mjs` 用公開剪影驗證雙指縮放、單筆修改、取消、鍵盤復原與重做、重新擬合、還原結果與匯出的修改標記。
- `pages_guidance.mjs` 驗證正側面任一張先拍、身高與體重欄位導引、姿勢局部對照、重拍取消與從結果返回。
- `pages_camera.mjs` 使用公開剪影模擬攝影機，檢查水平儀與權限、自拍倒數、換鏡頭、重拍、相機權限遭拒和串流釋放。此測試不使用實體鏡頭。
- `pages_safe_area.mjs` 使用 Chromium DevTools Protocol 的 `Emulation.setSafeAreaInsetsOverride`，切換直橫式、對稱及單側挖孔的模擬版面。檢查中英文首頁、圖解、示範、連拍、正側相機、即時提醒、照片確認、姿勢對照及剪影編輯的主要按鈕能在安全區內點擊。這項測試需要支援該指令的 Chromium。
- `pages_framing.mjs` 以固定輸入測試左右鏡像、入鏡位置與倒數。 `pages_live.mjs` 使用 COMFI 和 BodyM 公開素材模擬相機，實跑 MediaPipe Pose、站位修正、姿勢提示、倒數中斷、穩定後拍照和重拍。
- `pages_lighting.mjs` 以公開剪影製造全黑、全白、純灰和偏暗的照片，檢查空白圖不下載模型，並驗證單拍重拍、0/1 剪影、透明背景、交換、擬合、匯出與清除。`pages_live.mjs` 另測鏡頭被遮住時取消站穩倒數及恢復，`pages_timed.mjs` 檢查一張過亮時保留另一張與補拍。
- `pages_orientation.mjs` 逐像素核對 JPEG 的八種 EXIF 方向，再用 4,032 × 3,024 測試圖檢查轉正與長邊縮放。最後將公開 BodyM 正側面剪影各向不同方向橫轉，寫入 JPEG 方向標記，透過選圖建立模型。測試限於 Chromium 的 JPEG 解碼，HEIC 等格式需另在目標裝置檢查。
- `pages_practice.mjs` 驗證圖解直達連結、地面十字的腳尖方向、連拍示範的 Web Audio 計時、暫停、繼續、靜音、重播、切到背景、聲音權限失效，以及中英文直橫式介面。檢查全程未要求相機或下載模型。實機音量仍須另測。
- `pages_spoken.mjs` 驗證只使用本機語音，檢查提示節奏、取消與語音失效的處理。`pages_selfie.mjs` 驗證正側面連拍、轉身前等待、單張重拍、只用正面與取消。`pages_recovery.mjs` 在隔離的 Chromium 中模擬中斷與不完整下載、姿勢模型失效、相機中途關閉及切到背景。
- `pages_distance.mjs` 以佔畫面高度約 38% 的公開素材模擬遠距連拍，檢查置中、前後偏離站位、裁切倍率、留白、姿勢複檢、單張重拍、擬合和關閉自動取景。
- `pages_shot_review.mjs` 以 COMFI 公開影像測試確認前的局部放大、雙指觸控、鍵盤、返回、重拍及像素保存，檢查中英文直橫式視窗。
- `pages_timed.mjs` 跑完兩段定時倒數，檢查未下載姿勢模型、提示音、靜音、停格、轉向、切到背景、單張重拍與擬合。
- `pages_offline.mjs` 直接讀取網站目錄，在獨立的 loopback 站點安裝 service worker。下載模型前先斷網，用新分頁開啟繁中、英文的 `#guide` 連結，確認圖解可用且關閉後保留語言。接著測試分段暫停與續傳、下載中斷、空間不足、同大小錯誤內容、截短檔案、整份模型摘要、選擇性修復、兩分頁等待更新、舊快取轉換和斷網後重新建模。
- `pages_fallbacks.mjs` 在既有 Chromium 關閉 WebGL，模擬缺少 SIMD、相機 API 或 WebAssembly，以及拒絕權限。實際載入純量 WASM 建模，檢查畫面、水平皮尺、模型請求與選圖。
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

### 窄畫面與手部觸邊

`--edges` 會固定相機距離與人物大小，將同一個正面姿勢水平移到不同位置，確認自拍預覽的方向箭頭。使用從 918453 起算的 64 個 seed，每人測兩個手臂角度、三種位置和三種取景寬度。以下為本機 Chromium 159 的 1,152 張合成剪影結果。各列共用同一批身形。

| 情境 | 480 × 640 | 360 × 640 | 310 × 640 |
| --- | ---: | ---: | ---: |
| 畫面左右偏移 16–25%，箭頭指回中央 | 256 / 256 | 256 / 256 | 256 / 256 |
| 置中，雙臂舉至 65–83°，提示放低 | 64 / 64 | 64 / 64 | 64 / 64 |
| 置中，雙臂張開 25–35°，提醒兩側留白 | 0 / 64 | 7 / 64 | 48 / 64 |

置中時仍保留左右各最多 3.5% 的隨機偏移。以原始渲染的像素檢查，963 張碰到邊界的影像都收到提醒。正常張臂、置中的 55 張留白提醒中，38 張已觸邊，另 17 張原圖仍有 1–3 px 空隙。模型在縮小的預覽上檢查，提醒可能提早出現。此測試只評估單幀的提示，沒有量測真人依照箭頭移動後的效果。

### 固定視角與中央取景

加上 `--lens` 會以長軸視角固定的針孔相機模擬原始畫面，再讓網頁選擇是否中央裁切。使用同一張正面畫面模擬 0、500、1,000 ms 三個觀察點，套用裁切後重新推論，並檢查快門畫面。側面沿用正面的倍率。這項測試能檢查取景與個別姿勢，無法驗證真人移動中的穩定度或倒數時間。

使用同一批 64 種身形，seed 從 854211 起算，每種鏡頭各 12 個情境，共 2,304 張二值圖。表中的雙面皆無提醒只統計依照指引站立的情境。中央裁切及最小留白只統計這些通過的正側面對。留白依渲染器已知的人物邊界及倍率計算，取四邊距離各佔對應寬度或高度的最小比例。

| 鏡頭 | 像素與長軸視角 | 雙面皆無提醒 | 其中中央裁切 | 最小留白 |
| --- | --- | ---: | ---: | ---: |
| `portrait` | 1,080 × 1,920，70° | 61 / 64 | 61 | 7.75% |
| `standard` | 960 × 1,280，65° | 63 / 64 | 63 | 10.48% |
| `landscape` | 1,920 × 1,080，70° | 62 / 64 | 17 | 10.50% |

三種鏡頭合計，依指引站立有 186 / 192 對在兩個視角都沒有提醒，這些畫面都沒有切到人物。正面手臂貼腰、舉高、腳距過寬和側面後退 80 cm 都收到提醒，但提示的原因不一定正確。正面腳距過近和正面偏轉 35° 各有 1 / 192 張沒有提醒。偏轉 15° 時正面有 39 / 192 張沒有提醒，側面有 23 / 192 張沒有提醒。請自行確認站位和肩髖方向。
