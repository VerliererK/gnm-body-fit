# 模型、量測與校正

預設建模使用 Google GNM Body V4、PP-MattingV2 和本專案的 BodyM 校正。使用者只提供正、側面影像與身高，體重選填。擬合的目標是穿著貼身衣物的表面尺寸。遮罩沒有記錄凹面、細部形狀和深度，從兩個方向得到的形狀有多種可能。輸出為受 GNM 形狀空間限制的估計。

## 版本與用途

| 元件 | 用途與授權 |
| --- | --- |
| `bodym_v3.npz` | 本專案的研究校正。使用 [Amazon Science BodyM](https://registry.opendata.aws/bodym/)（[CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/)）和 GNM 模擬資料訓練，限非商業研究使用 |
| `coverage_v1.npz` | 選用的頭腳缺漏提醒。使用 BodyM train 剪影（CC BY-NC 4.0）與 GNM 模擬資料，限非商業研究使用 |
| `perspective_v1.npz` | 選用的相機俯仰提醒與透視試算。使用 GNM 模擬和 BodyM train 剪影（CC BY-NC 4.0），限非商業研究使用 |
| `pretrained/v4_0/gnm_body.npz` | Google GNM Body V4，Apache-2.0。網格、骨架、形狀基底及蒙皮 |
| `pretrained/ppmattingv2-human-512.onnx` | PaddleSeg 團隊 PP-MattingV2，t04glovern 轉換的 ONNX，Apache-2.0。一般照片去背 |

隨附的 `bodym_v3.npz` 的 SHA-256 是 `403c77edce65e10f468f6169284b192937aa29aa361e998d4c9337518171ada7`。此檔為 NumPy 陣列封裝，包含 schema、目標名稱、標準化統計量、PCA 基底、門檻與迴歸係數。以 `allow_pickle=False` 讀取。請僅使用可信來源的模型。

兩個上游權重的固定 revision、授權、摘要和引用方式見[來源聲明](licenses/NOTICE.md)。`scripts/gnm_weights.py` 按下列順序取得權重，並核對位元組數量及 SHA-256。遇到版本不符會停止，不會覆寫陌生檔案。

1. 專案的 `models/pretrained/`，可手動放入已核對的上游權重。
2. GNM 預設為 `~/.cache/gnm/models/v4_0/gnm_body.npz`，PP-MattingV2 預設為 `~/.cache/gnm-body-fit/ppmattingv2-human-512.onnx`。可設定 `XDG_CACHE_HOME` 變更快取根目錄，`GNM_CACHE_DIR` 可單獨指定 GNM 的 `models` 目錄。
3. 缺少的上游權重才從 Hugging Face 固定 revision 下載。`.venv/bin/python scripts/gnm_web.py --prepare` 可預先完成準備。

`bodym_v3.npz`、`coverage_v1.npz` 和 `perspective_v1.npz` 隨專案提供，沒有自動下載或替換。模型載入後會快取在程序內。替換任何權重後請重新啟動服務。公開研究驗證的各階段應使用相同檔案。瀏覽器端打包（`scripts/gnm_pages.py`）預設將 GNM `jac_v`、PP-MattingV2 與 MediaPipe Pose 轉為標準 FP16 儲存（保留 `--fp32` 可輸出原版），推論仍以 FP32 計算且前端同時相容新舊格式。

## 從兩張照片到網格

1. **前處理**　`gnm_photos.py` 校正 EXIF 方向，將長邊縮至最多 1,800 px。一般照片以 PP-MattingV2 在 CPU 推論，長邊最多 960、短邊最多 640，對齊 32 的倍數。將 alpha 放回照片大小，依下表調整門檻與濾波。透明背景與黑白遮罩跳過 ONNX。Web 編輯器優先使用已轉正、移除 EXIF 的預覽，以免瀏覽器忽略 WebP 方向標記。保留最大的連通前景，維持手臂與腰、兩腿之間的空隙。
2. **量取輪廓**　每張剪影由腳向上等距取 200 列，保留最大連通寬度、跨度、前景總寬、空隙、中心偏移、手臂與腿部資訊。`gnm_observations.py` 排除明顯重複、正側放反及兩張同面的組合，標記裁切、雙腿重疊、舉手與遮腰。左右側面都可以，兩張圖解析度可不同。
3. **估計尺寸約束**　`gnm_features.py` 以身高比例、肩部與軀幹特徵對齊剪影。`gnm_predict.py` 依體重是否已知及手臂是否遮腰選擇校正分支，取三個成員平均。抬手過高時改用純幾何並提示重拍。年齡、性別、相片檔名和測試標註都不參與推論。
4. **聯合擬合**　`gnm_model.py` 將 GNM identity 投影到 15 個 skeletal PCA 方向和 100 個 body 方向。`gnm_solver.py` 用 3.5 m 透視相機近似兩張照片，兩個方向分別微調高度比例和垂直偏移。以解析 Jacobian、Huber 權重及有界阻尼 Gauss–Newton 同時符合胸腰臀圍、四肢、肩胯線索、軀幹與腿部寬度及形狀先驗。胸腰臀的尺寸約束比四肢強。相機距離是拍攝假設，沒有從照片中量出真實距離。
5. **輸出**　鎖定輸入身高，將最低點移到 Y = 0，再由最終網格量取所有圍度。內部單位為 m，表格為 cm。`--geometry-only` 停用 BodyM 約束，仍採用 GNM 先驗及兩個視角。有體重時，純幾何分支會以體積乘 1,000 kg/m³ 當作弱約束。這個簡化假設無法量測人體密度。

### 不同解析度的去背

按照片長邊線性內插兩項參數，範圍外使用端點。亮度引導濾波採半徑 2 px、ε = 0.005。將原始與引導後的 alpha 按下表權重混合，再用門檻二值化。小圖在送入 ONNX 時已經放大，再以原圖的 2 px 做平滑可能改變手臂和腰部之間的空隙。`FIXED` 對照組一律採最後一列。`BASELINE` 是早期 768 px、門檻 0.50 的另一組對照。

| 照片長邊 px | 前景門檻 | 引導濾波結果的權重 |
| ---: | ---: | ---: |
| 320 | 0.23 | 0 |
| 480 | 0.15 | 0 |
| 640 | 0.15 | 0 |
| 960 | 0.35 | 1 |

`gnm_boundary.py` 使用這次推論已算出的 alpha 和門檻 t 來定位「查邊界」的白框。每個像素的分數為 min(alpha / t, (1 − alpha) / (1 − t))，越接近二值化門檻，分數越高。橫向距離軀幹中心在站高 11.5% 以內取全權重，至 18% 線性衰減為零。每列加權加總後平方，再乘以從頭頂往下 38.5% 站高為中心、標準差 8% 的單位峰高 Gaussian 加 0.10。對 23% 至 55% 站高每隔 1% 枚舉中心列，找總分最高的 12.5% 高度帶，顯示其中軀幹中心左右各 15% 站高的區域。選位會考慮框邊附近的像素。這個分數無法表示特定像素出錯的機率。

只有 Web 去背預覽會要求定位框。原本的二值化和最大連通區處理不變。後端僅多傳四個原剪影座標或 `null`，不保留 alpha。畫筆落下就隱藏提示框，復原到原始剪影時可再查看。提示框沒有畫進遮罩、建模輸入或匯出結果。

`gnm_side_gaps.py` 的側面細縫提示與去背分開。從頭頂往下約 23% 至 62% 站高內，取左右都有前景、水平寬度小於站高 1.2% 四捨五入像素數的空白段。每個連通區的垂直跨度須至少為站高 2% 且至少 4 px。排除明顯正面與超過 4,096 段的異常遮罩。Web 僅預覽建議，需核對原圖並套用後才會建模。CLI 和預設流程均不會自動補縫。

### 橫拍的第二版去背

`gnm_landscape.py` 只處理自動辨識為 `ppmattingv2`、轉正後寬高比至少 1.2 且未出現 `cropped`、`edges` 或 `multiple` 的影像。設讀入高度為 H、前景左右最外緣間的寬度為 W。保留全高，以前景水平中點定位，寬度為 max(round(2H/3), W + round(0.14H))，整個範圍移到原圖內。若寬度超過原寬的 85% 就不重算。這裡的像素以讀圖及長邊上限 1,800 px 處理後為準。

將這一塊 RGB 交給同一個 PP-MattingV2，按裁取後的長邊選擇解析度參數。丟棄有多重前景或碰邊的候選。把剪影平移回原圖座標，再檢查與全圖剪影的 IoU 至少為 0.70，頭頂及腳底偏移均不得大於原影像人物高度的 7.5%。無法辨識、原剪影相同或未通過檢查，均不提供第二版。以上規則只能減少切錯或換人的機會，無法保證輪廓更準。

Web 點「橫拍重算」才會在本機從原檔重做全圖定位和裁圖去背。兩版各有自己的「查邊界」和側面細縫候選，尺寸和模型仍依使用者套用的剪影計算。CLI `--reframe` 與 `gnm_pipeline.from_photos(..., reframe=True)` 會自動選用通過檢查的第二版。預設參數、個人資料欄位及校正權重不變。

## 量測線怎麼定義

`gnm_measure.py` 計算平面與三角形邊的交點，將該區域的截面凸包視為拉緊的皮尺，跨過局部小凹陷。軀幹不計入手臂。皮尺在衣物上的鬆緊、呼吸和壓縮仍可能產生差異。各區間由 GNM 關節中心插值，t = 0 是起點、t = 1 是終點，負值代表向起點之外延伸。搜尋時在區間均勻取 13 個候選截面。軀幹採水平截面，頸圍採垂直於 `neck` → `head` 主軸的截面，按三維周長選取最小值。

| 欄位 | 關節起點 → 終點 | 位置及選擇 |
| --- | --- | --- |
| `chest` | `spine_3` → `neck` | t = −0.10 至 0.33，取最大周長 |
| `waist` | `spine_1` → `spine_3` | t = 0.125，單一水平截面 |
| `natural_waist` | `spine_1` → `spine_3` | t = 0.125 至 0.76，取最小周長 |
| `hip` | `hips` → `spine_1` | t = −0.55 至 0.60，取最大周長 |
| `neck` | `neck` → `head` | t = 0.46 至 0.72，取最小周長 |

`waist` 為較低的**參考腰圍**。開發時在 BodyM train 內按人留出 400 人，停用腰圍約束來比較截面位置，選出更符合該資料標註的位置。這是本專案的操作性定義。BodyM 未指定上述 GNM 關節比例。與裁縫腰圍對照時，請先確定對方的量法。亦可用輸出的水平皮尺直接讀取指定離地高度的周長。`torso.csv` 和 `torso.json` 每 0.5 cm 列出一筆。工作台與離線檢視器的 `ruler_range_cm` 按實際可量測區間向內取至 0.1 cm，可能比表格兩端各多出 0.1–0.4 cm。非表列高度直接用 GLB 頂點與 GNM 軀幹邊求平面交點，在 XZ 平面取凸包，排除雙臂。瀏覽器無需重新建模或傳回此高度。刻度不等於人體尺寸的準確度。

四肢在模型左側、垂直肢段軸線的平面量取。傾斜截面的「離地高度」為量測線各點 Y 座標的平均值。

| 肢段 | 圍度與 t |
| --- | --- |
| 髖 → 膝 | `thigh` 0.44 |
| 膝 → 足 | `calf` 0.31，`ankle` 0.80 |
| 肩 → 肘 | `bicep` 0.51 |
| 肘 → 手 | `forearm` 0.29，`wrist` 0.94 |

`height` 為網格 Y 向全高。`crotch_height` 是內側胯下分區最低點到地面的高度。`shoulder_width` 量兩肩關節中心距離。`upper_arm_length`、`forearm_length`、`thigh_length`、`shin_length` 取左側相應兩關節的直線距離。`arm_length` 是上臂與前臂長之和。四肢的固定截面和關節中心量法可能與「最大圍度」、肩端外寬等服裝量法不同，無法反映左右不對稱。

## 校正訓練

- 資料來源為 [Ruiz 等人，Human Body Measurement Estimation with Adversarial Augmentation](https://arxiv.org/abs/2210.05667) 釋出的 BodyM train。2,018 人，共 6,134 對原始正側面剪影。每個成員另外使用同一批 6,134 對的擾動版本與 2,048 組低權重 GNM 模擬，共 14,316 列。重拍、擾動和模擬均未當作額外真人。
- 校正目標為胸、腰、臀、大腿、小腿、上臂、前臂、腳踝、手腕圍與三個長度指標。共 12 個模型，分成 `full`／`compact`、`h`／`hw`、`standard`／`oblique`／`tilt`。每次推論使用符合條件的三個成員。`compact` 減少對手臂和上半身跨度的依賴。
- 有體重時，使用 `sqrt(weight_kg / 65 × (170 / height_cm)^3)` 作為寬度尺度特徵。無體重時改用可見寬度。`full`、`compact` 的描述向量分別有 1,367、236 維。PCA rank 為 48、26。以標準化特徵、身高與尺度特徵、PCA 分數的二次交互項做多輸出 ridge，基礎 penalty 分別為 250、65。PCA 局部殘差截在 ±1 個標準化單位。訓練以同一人的樣本數負 0.8 次方降權，另對三圍殘差做 IRLS。
- `gnm_augment.py` 的訓練模擬種子為 45240–47287。獨立 `gnm_simulation.py` 評估從 782095 開始。開發驗證在 train 用 seed 5 按人留出 400 人，同一人的所有照片與擾動一起排除。正式權重用全體 train 重訓。Test-A、Test-B 與其他資料集的尺寸皆未用於擬合權重。
- 原始剪影的 train 內留出結果如下。這些數字針對 `full` 分支輸出的尺寸約束，最終 3D 網格的正式評估請看[尺寸誤差摘要](../docs/guide.zh-TW.md#尺寸誤差)。

| 400 人開發留出，MAE（cm） | 胸 | 參考腰 | 臀 |
| --- | ---: | ---: | ---: |
| 身高 | 2.070 | 2.008 | 1.694 |
| 身高與體重 | 1.702 | 1.655 | 1.315 |

當至少兩個成員的 PCA 殘差超過各自原始訓練分布 P98 時，會顯示 `shape` 警告。否則，成員對胸腰臀的標準差平均大於 0.60 cm（無體重）或 0.43 cm（有體重）時會顯示 `unstable`，門檻參考 train 留出樣本 P95。這些提醒用來判斷是否需要重拍，不能當作個人信賴區間。

## 頭腳缺漏提醒

`coverage_v1.npz` 的 SHA-256 是 `a5ec0d067c2bd33896f3635c3575a9a62a2cf2694cb1cfd578ebf9c5a82da2c9`。`gnm_coverage.py` 先核對摘要，再以 `allow_pickle=False` 載入。缺檔或版本不合時停用這項提醒，原有的邊界檢查與建模仍可用。這份權重不參與任何尺寸預測，無需使用者輸入資料。

- 訓練只用 BodyM train 的正側面剪影及配對表。以 seed 4 按人保留 400 人、1,164 對作為開發組，訓練使用其餘 1,618 人、4,970 對及 480 個 GNM 模擬身形，模擬 seed 為 45240–45719。每個視角若已碰上緣或下緣則整批排除。保留正面 5,371 張、側面 4,172 張原始剪影。
- 每張原圖各做平切、短波、長波三種頭頂缺損與三種腳底缺損。頭頂比例抽自 3–17%，腳底 2.3–12%，波形振幅為站高的 0.3–1.6%。對正面頭頂、側面頭頂、正面腳底與側面腳底各自訓練 logistic regression。使用 63 個端點寬度、漸縮與位移特徵及分段線性項。模型另存原始與三種缺損輪廓的分群平均，各做 24 群 k-means，捨棄小於 15 筆的群。
- 站高至少 200 px 且未碰上下緣時，要求分類分數高於 4。另須端點平寬或相對更接近缺損群。平寬要求首列總寬至少為站高的 6.5%（頭）或 4%（腳），且達內側 1.5% 站高區域最大總寬的 85%。缺損與原始群最近平方距離的比值門檻依上述四種位置為 0.40、0.50、0.35、0.30。側面最下方六個取樣層的最大連通寬度若超過站高的 10.5%，須同時符合平寬與群距條件，避免將完整腳掌判為截短。
- 建模前，Web 按正面、側面分別顯示建議。匯出時只有採用 BodyM 尺寸校正的個人模型另做此檢查。結果存放於 `diagnostics.capture_advice`，獨立於 `fit.flags`。純幾何實驗及舉高手臂而停用校正時，匯出不使用這份權重。

## 相機俯仰提醒與透視試算

`perspective_v1.npz` 的 SHA-256 為 `b31beda9dcddb7cfc79ea879a9a40a70b04d0005253641f319249e94acf10723`。`gnm_perspective.py` 先檢查摘要，再用 `allow_pickle=False` 載入。缺檔或版本不符時，普通建模照常執行，明確要求試算時會提示檢查權重。鏡頭方向沒有可靠的實拍真值，模型只提供複核訊號。

1. **訓練**　用 768 個 GNM 身形，各自投影正、側面各 6 個機位。相機瞄準半身高，涵蓋俯拍、仰拍、距離、左右偏轉和畫面旋轉，包含不同手腳姿勢與邊界擾動。另用 BodyM train 中 1,618 人的 4,964 對輪廓，將這些真人樣本的反應向零收縮，總權重為模擬資料的 0.2 倍。這批沒有角度標註，沒有把它當成已知水平的驗證資料，也不讀取身高體重與三圍作特徵。另保留 400 人供開發檢查。
2. **訊號**　分正、側面，從 200 個高度的主要連續寬、全寬及前景總寬取特徵，以 ridge regression 加 18 個 PCA 分量的二次項，估算仰俯反應和投影梯度。任一人像站高不足 250 px，或已有過小、裁切、多人的提示就略過。正、側反應平均至少 15 或任一至少 25 時提示俯拍，平均至多 −11 或任一至多 −20 時提示仰拍。方向衝突時不提示。這些門檻是模型分數。姿勢、衣物與真實比例都可能引發誤判。
3. **試算**　使用者選用後才重建。依兩張圖各自的反應縮減，與提示反向或不超過 5 的視角維持原尺度，5–10 間逐漸提高至 0.85 倍。角值最多 40°、梯度絕對值最多 0.34。近似以軀幹中線所在的垂直平面作透視變換，無法復原手臂遮擋、鏡頭畸變與身體不同深度造成的形變。
4. **幾何**　令 `t` 為自腳底向上的真實相對高度，`β` 為向下的俯角。針孔模型在這個平面上有 `q = (身高 / 水平距離) × sin(β) × cos(β)`，`D = 1 − q(t − 0.5)`。原圖相對高度為 `t(1 − q/2) / D`，水平寬度的放大率為 `(1 − q²/4) / (cos(β) × D)`。程式直接學習兩個投影參數，按式重取樣兩張圖的輪廓，再從頭求解網格。靜態皮尺、水平皮尺與軀幹邊界均映回原剪影座標。使用者的原圖和遮罩不變。
5. **追溯**　`diagnostics.perspective.applied` 指出是否實際套用，`direction` 為 `high` 或 `low`，`detector_sha256` 記錄版本。試算確實套用時，`views` 另存正側面兩組 `cosine` 與 `gradient`。只有預設校正的個人匯出才檢查有無新提示，沒有提醒就省略此欄。校正版有無體重的兩次求解使用相同透視參數，與重拍比較時不提供這版的選照排序。雙手過高而回到幾何分支時，也不做透視校正。

## 選用的側面細修

`gnm_refine.py` 的 `side contour v2` 只調整原生 GNM identity，使用同一個 A 姿勢與兩台固定的擬合相機。兩個人即使在各高度有相同厚度，腹部與背部的前後位置仍可能不同。這一步利用側面輪廓中心隨高度的變化，限制胸、腰、臀及四肢等既有尺寸的變動。無需新增權重或個人資料，預設關閉。

1. **適用條件**　側面站高至少 250 px，依腳掌與小腿中心偏移辨認前方，訊號須達站高的 1.2%。身高 51.75% 至 74.25% 間每隔 1.5% 取一列，16 列中至少 8 列只有單一前景段，最上與最下各 5 列都要有可用觀察。排除裁切、多重人物、舉手過高、側面姿勢與間隙異常、模型參數觸限等狀況。Web 在有俯仰提示時優先提供透視試算。
2. **求解方向**　`gnm_solver.profile_edges` 計算透視下前後邊界、中心與深度及其解析 Jacobian。扣除中心線的一個共同平移。分別以 2 mm、4 mm 標準化中心與深度殘差，使用 Huber 權重。用 SVD 求 18 個獨立量測限制的零空間，手臂全長由兩段長度決定。在這些方向內解正則化最小平方法，抑制 12 方向截面支撐值、周長與關節的變動。參數步長的二範數上限為 2.5。
3. **回到尺寸限制**　用候選 identity 重新生成頂點、關節與所有量測線。迭代重新量測與 Newton 修正，最多評估 5 次。相對原網格的 19 項尺寸變動各不得超過 0.002 mm，身高變動不得超過 0.0001 mm，任一頂點位移不得超過 15 mm。
4. **避免換到遠處截面**　胸、參考腰、臀、最細腰與頸部的 5 條水平量測線各最多上下移動 10 mm。在兩版水平皮尺共同範圍等距量 17 處，各處周長變動最多 5 mm。以上幾何檢查失敗時，依次嘗試原步長的 1/2 和 1/4。只在側面中心線平均絕對偏差下降、投影深度偏差增加不超過 0.5 mm 且未增加擬合超差或參數觸限提醒時採用。
5. **核對輸出**　`measurements.json` 的 `diagnostics.side_refinement` 包含版本、`applied` 與提示。套用時另記錄 `step_scale`、`side_rows`、`iterations`、`midpoint_residual_mm` 和尺寸、頂點、選位、定高周長的最大變化。未能通過時直接沿用原網格。`parameters.npz` 可重建當次下載的頂點。

上述門檻用於比較兩個數值模型。17 處檢查無法保證所有中間高度都在 5 mm 以內，影像中心線的改善也無法保證真人的周長、深度或關節位置更準。

## 重建與重訓

既有 `parameters.npz` 可用 GNM 原生函數重建，見 [test_npz_replay](../tests/test_pipeline.py)。先執行 [CLI 範例](../docs/guide.zh-TW.md#命令列) 建立 `bodym_demo`，再從專案根目錄執行。

```bash
PYTHONPATH=scripts .venv/bin/python - <<'PY'
import numpy as np
from gnm_model import body
with np.load("outputs/fit/bodym_demo/parameters.npz", allow_pickle=False) as p:
    vertices = body().g(identity=p["identity"], expression=p["expression"],
                        rotations=p["rotations"], translation=p["translation_m"])
    print(vertices.shape, np.ptp(vertices[:, 1]) * 100)
PY
```

若要重訓，先閱讀[資料授權和研究說明](../docs/validation.md)。下例另存檔案，保留隨附的權重。

```bash
.venv/bin/python scripts/gnm_datasets.py train
.venv/bin/python scripts/gnm_train.py --validate --workers 2 --model /tmp/gnm-bodym-replica.npz
sha256sum models/bodym_v3.npz /tmp/gnm-bodym-replica.npz
.venv/bin/python scripts/gnm_coverage_train.py --workers 2 --model /tmp/gnm-coverage-replica.npz
sha256sum models/coverage_v1.npz /tmp/gnm-coverage-replica.npz
.venv/bin/python scripts/gnm_perspective_train.py --workers 2 --model /tmp/gnm-perspective-replica.npz
sha256sum models/perspective_v1.npz /tmp/gnm-perspective-replica.npz
```

`gnm_train.py --validate` 會先做 train 內留出，再重訓完整權重。這支腳本省略 `--model` 會替換預設校正檔。`gnm_coverage_train.py` 和 `gnm_perspective_train.py` 保留開發組，不會覆蓋內容不同的檔案。不同 BLAS、CPU 或 Python 套件版本可能造成浮點或封裝位元差異。驗證報告會比對檔案摘要，若更換權重須重跑對應的評估。
