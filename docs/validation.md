# 驗證與重現指南

[English overview](../README.md) · [繁體中文使用說明](../README.zh-TW.md) · [模型與量法](../models/README.md) · [資料來源與授權](../models/licenses/NOTICE.md)

## 快速驗證

先依 README 安裝並執行 `--prepare`。下列指令只用隨附範例與已快取的模型，無須下載研究資料集。

```bash
PYTHONPATH=scripts .venv/bin/python -m unittest discover -s tests -v
.venv/bin/python scripts/gnm_local_eval.py examples/bodym/reference.csv --waist reference
.venv/bin/python scripts/gnm_example.py
.venv/bin/python scripts/gnm_retake_case.py
```

`gnm_local_eval.py` 分別建立有、無體重的兩個模型，參考圍度只用於建模後的評分。單一案例可用來核對程式流程。要評估新使用者的誤差，需另行蒐集多人的獨立量測。

`gnm_example.py` 產生 `outputs/samples/bodym/comparison.html`，可用瀏覽器離線比較兩版模型與標註。`gnm_retake_case.py` 產生 `outputs/evaluation/photo/retake_case.json`。對應研究成果不存在時，網站隱藏相關連結，Python 測試略過依賴該成果的比對。

若要比對相同 `fit.x` 在 Python 與 WebAssembly 產生的網格，請見[本機 WASM 驗證](../wasm/README.md)。這項檢查使用公開範例，與下方的真人尺寸誤差評估分開。

## 如何解讀

### 真人剪影與掃描標註

[BodyM](https://registry.opendata.aws/bodym/) 的校正只使用 train 的 2,018 人。Test-A 含 87 人、1,684 對影像，Test-B 含 400 人、1,160 對。兩者有一個共同 ID，分開評估。兩組都使用資料集提供的真人剪影，跳過自動去背。[原論文第 3.2 與第 4 節](https://arxiv.org/abs/2210.05667)說明如何在標準姿勢的 SMPL 網格上沿預定頂點路徑累加長度。公開標註提供腰圍數值，未提供個人腰圍離地高度。

README 的兩個指標只計成功建模且三圍標註完整的案例。每人先平均自己的多組正側面影像，再讓每人等權計入。

- **三圍 MAE** 取胸、參考腰與臀圍三項絕對誤差的平均，單位為 cm。
- **三圍同時達標率** 先對每組影像判定三項絕對誤差的最大值是否 ≤ 3 cm。若胸、腰、臀分別相差 1、4、1 cm，平均為 2 cm，該組仍未達標。

[雙照三圍研究](pose-study.md)另列姿勢、透視校正與輪廓對齊的配對實驗，包含大誤差、重拍波動、回退與 95% CI。研究候選獨立保存，README 仍對應正式版。

### 量測高度的影響

[NOMO-3d-400](https://doi.org/10.5281/zenodo.3735905) 提供掃描儀量得的腰圍與高度。本專案從真人掃描投影正側剪影，使用紀錄身高，未填體重。在同一個擬合網格上，先按模型定義選位，再用掃描記錄的離地高度重新切面。

| NOMO 標註 | 人數 | 自動選位 MAE | 已知腰高 MAE |
| --- | ---: | ---: | ---: |
| 女性組 `NaturalWaist_Height` | 177 | 4.71 cm | 3.37 cm |
| 男性組 `MaxWaist_Height` | 179 | 2.38 cm | 1.64 cm |

這項分析用參考高度分離量測位置的影響。不能把這個降幅套用到未提供腰高的 BodyM。重現方式見下方的 `gnm_nomo_scans.py`，兩組結果在 `nomo_scans.json` 的 `groups` 下，分別見 `waist_cm.named` 與 `waist_cm.at_label_height`。

### 實拍與皮尺驗證

這兩組驗證各自涵蓋一部分實際使用流程，均未併入 README 的 BodyM 表格。

- **真人彩照與自動去背**　[UniqueData](https://huggingface.co/datasets/UniqueData/body-measurements-dataset) 和 [ud-biometrics](https://huggingface.co/datasets/ud-biometrics/body-measurements-image-dataset) 的 22 對去重成人照片中，21 對完成建模，14 人有完整三圍標註。以 `pelvis` 對照臀圍，三圍 MAE 為 13.64 cm（身高）及 6.70 cm（身高＋體重）。這批壓力測試保留不同衣著、姿勢與拍攝角度，無法代表依指南穿緊身衣拍攝的精度。
- **裁縫皮尺與投影剪影**　[SINTEF](https://doi.org/10.82923/h5fd-s294) 的[專業裁縫量測](https://doi.org/10.15221/26.26)取水平最細腰圍。本專案採 A 姿勢點雲投影剪影與點雲站高，共 6 人、7 對，未填體重。使用 `natural_waist` 對照，預設校正的三圍 MAE 為 4.39 cm，純幾何為 3.19 cm。此處未使用該研究的手機剪影。

網站的 [COMFI 範例](../examples/comfi/sample.json)可對照四段肢體長度，HSRD-100 的掃描投影可對照軀幹截面。這兩組示範不提供手機雙照與真人皮尺的成對驗證。

## 自有照片與皮尺驗證

### 只核對一次建模

做好模型後下載完整 ZIP，解壓並在本機開啟 `viewer.html`。展開「核對實測三圍」，可填一至三處已記錄的圍度。腰圍預設採最細處，如果量的是下腹部的參考位置，請先改選「參考腰圍」。按「核對」可看模型與紀錄的差。正值是模型較大，負值是較小。差值先計算再顯示至兩位小數，顯示精度與實測準確度有別。

在衣物外以水平皮尺量取，若另有記錄皮尺離地的垂直高度，可輸入到 0.1 cm。系統保留自動選位的比較，再以同一個完成的網格求出記錄高度的截面。若只有部分高度可用，另列該子集兩種位置的平均絕對差，避免混合不同分母。點選位置可看 3D 量測線，再按「返回實測核對」。高度必須在介面標示範圍內，超出時不做外推。

這項評分只存在開啟的網頁中，沒有寫回模型、下載檔或瀏覽器儲存區。改動欄位會收起舊結果，按「清空」或離開頁面會清除紀錄。公開對照頁已使用指定的參考標註，不另設這個表單。

### 多人研究與重拍資料

這個流程只供研究者評分，日常建模不需要提供皮尺尺寸。建議測量者在看到預測前記錄尺寸，避免選用較接近預測的位置。

1. 取得受試者同意，用匿名代號在本機建立資料夾。按[拍攝指南](../README.zh-TW.md#拍攝方式)拍照。每人可以再獨立拍一次，雙腳與手臂回到自然位置後重新站定。用同一支手機、一般鏡頭和相近距離。保留原始失敗案例。
2. 在**同一件緊身衣外**水平繞皮尺，貼合但不壓迫。自然呼氣，胸和臀在最豐滿處量取。一般服裝腰圍在肋骨下緣與髖部之間最細處量取，使用 `natural`。若預先指定較低的參考腰高，才選 `reference`。若能同時記錄皮尺所在位置離地高度，可另外比較同一高度的水平周長。
3. 例行複測可由兩人分別量、或同一人獨立量兩次，先約定如何處理較大的差值。建議同時紀錄拍攝條件和各圍度的離地高度。請勿在看到誤差後才更改評分規則或排除身形。
4. 複製 [cohort.csv](cohort.csv)，每對照片一列。`subject` 為自行編的代號，重拍用相同代號。`front`、`side` 的相對路徑以 CSV 所在處為準。`height_cm`、`chest_cm`、`waist_cm`、`hip_cm` 必填。`weight_kg` 和其他圍度可留白。數值使用半形小數點，無單位字尾。

```csv
subject,front,side,height_cm,weight_kg,chest_cm,waist_cm,hip_cm
P001,01/front.jpg,01/side.jpg,170.5,65.2,91.0,76.0,95.5
P001,01/front2.jpg,01/side2.jpg,170.5,65.2,91.0,76.0,95.5
P002,02/front.heic,02/side.heic,164.0,,87.4,72.6,93.2
```

以上均為欄位示例。第一個指令可直接用隨附的公開 BodyM 範例，後兩個為自有資料示例。

```bash
.venv/bin/python scripts/gnm_local_eval.py examples/bodym/reference.csv --waist reference
.venv/bin/python scripts/gnm_local_eval.py /path/to/cohort.csv --waist natural --workers 2
.venv/bin/python scripts/gnm_local_eval.py /path/to/cohort.csv --waist natural --workers 2 --geometry-only
```

彙總寫到 `outputs/evaluation/photo/local_時間戳.json`，可指定 `--name`，拒絕同名覆寫。`all` 使用全體的無體重模式。`paired` 只含有填體重者，比較相同樣本的兩個模式。混合有、無體重資料時，請比較 `paired` 下的兩個指標。檔案不列個人代號、路徑和逐人明細，但小樣本統計仍可能透露個資。公開報告不會讀取 `local_*`。

已在本機重建凍結候選時，可以用同一份 CSV [配對比較正式版與研究版](pose-study.md#用新受試者驗證兩版)，另看失敗、回退、重拍與同高度量測。

### 比對相同的皮尺高度

可在 CSV 選填 `chest_height_cm`、`waist_height_cm`、`hip_height_cm` 中任一欄，單位 cm。記錄從腳底所在平面垂直量到皮尺的高度，避免沿著皮膚曲線測量。這些數字和皮尺周長都只用於建模後評分，沒有傳給建模程序。以下為欄位示意，第一列記錄三個位置，第二列只記錄腰高。

```csv
subject,front,side,height_cm,weight_kg,chest_cm,waist_cm,hip_cm,chest_height_cm,waist_height_cm,hip_height_cm
P001,01/front.jpg,01/side.jpg,170.5,65.2,91.0,76.0,95.5,121.7,105.2,88.9
P002,02/front.heic,02/side.heic,164.0,,87.4,72.6,93.2,,100.8,
```

同一指令會多輸出 `at_measured_heights`，原有評分保留。對每個位置分別報告要求比對數、建模失敗數、超出可量測區的對數與實際計分對數。`automatic` 是原模型按部位自動選位的誤差，`measured_height` 是在相同網格上以實測離地高度重新切面的誤差。`mae_reduction_cm` 為前者減後者，正值表示依實測高度量取更接近皮尺。計算使用三角面交線的凸包，不對 0.5 cm 表格取整或外推。`paired` 的同一部位必須兩種輸入都能量到才比較。離地高度一致仍可能有姿勢或呼吸差異。

## 重現研究

下載前請確認各資料集的使用條件與磁碟空間。原始研究資料預設快取於 `~/.cache/gnm-body-fit/research/`，可用 `XDG_CACHE_HOME` 調整快取根目錄。研究腳本可能覆寫同名輸出，請在獨立副本執行。

### 重現 README 的尺寸比較

```bash
.venv/bin/python scripts/gnm_datasets.py train testA testB
.venv/bin/python scripts/gnm_benchmark.py --splits testA testB --workers 3
```

這會建立 `outputs/evaluation/photo/` 下的 `testA.json` 和 `testB.json`。查看 `height` 與 `height_weight` 各自的 `primary` 欄位，`macro_mae_cm` 是三圍 MAE，`all_three_within_3cm_pct` 是三圍同時達標率。BodyM 檢查 train 受試者與測試集的交集，發現重疊即停止。可在資料齊全後先用 `.venv/bin/python scripts/gnm_benchmark.py --splits testB --workers 1 --limit 5` 跑五對，結果另存 `testB_smoke.json`。重新訓練見[校正文件](../models/README.md#重建與重訓)。

### 完整研究與本機報告

以下擴充流程還需要數 GB 的外部資料、FFmpeg 和系統 libarchive。執行各段前請先核對[第三方使用條件](../models/licenses/NOTICE.md)。請先完成上面的基準測試及快速驗證，特別是 `gnm_retake_case.py`。

```bash
# Texel 與 NHR 需要 libarchive 系統程式庫和下列 research extra
uv sync --locked --extra research

# 實拍彩照壓力測試，另存 rgb.json
.venv/bin/python scripts/gnm_datasets.py unique extra
.venv/bin/python scripts/gnm_benchmark.py --splits rgb --workers 3

# 身高、有無體重、幾何對照、配對及敏感度
.venv/bin/python scripts/gnm_benchmark.py --workers 3 --geometry-only
.venv/bin/python scripts/gnm_photo_value.py --workers 3
# 僅使用 BodyM testB 的指定公開檔案產生雙人互動示範
.venv/bin/python scripts/gnm_profiles.py
.venv/bin/python scripts/gnm_capture_eval.py --workers 3
.venv/bin/python scripts/gnm_sensitivity.py --workers 3
.venv/bin/python scripts/gnm_weight_eval.py --workers 3
.venv/bin/python scripts/gnm_retake_eval.py --workers 3
.venv/bin/python scripts/gnm_quality_eval.py --workers 3
.venv/bin/python scripts/gnm_simulation.py --workers 3
.venv/bin/python scripts/gnm_simulation.py --workers 3 --geometry-only

# 獨立掃描資料與皮尺
.venv/bin/python scripts/gnm_texel.py --download
.venv/bin/python scripts/gnm_texel.py --geometry-only
.venv/bin/python scripts/gnm_texel_sections.py
# Part 2 壓縮檔約 981 MiB，只需下載一次
.venv/bin/python scripts/gnm_texel_repeat.py --download
.venv/bin/python scripts/gnm_gap_eval.py
.venv/bin/python scripts/gnm_gap_bodym.py --workers 2
.venv/bin/python scripts/gnm_turn_widths.py
.venv/bin/python scripts/gnm_sintef.py --download --grayscale
.venv/bin/python scripts/gnm_sintef.py --grayscale --geometry-only
.venv/bin/python scripts/gnm_nomo.py --download --workers 3
# 另取原始掃描約 658 MiB，僅供科學研究
.venv/bin/python scripts/gnm_nomo_scans.py --download --workers 2
.venv/bin/python scripts/gnm_nomo.py --geometry-only --workers 3
.venv/bin/python scripts/gnm_nomo.py --mesh-height --workers 3

# 補充單例，單獨產生 HSRD-100 互動頁。初次下載約 55 MB
.venv/bin/python scripts/gnm_hsrd.py --download

# 另行產生真人實拍比較頁。COMFI 需已安裝 FFmpeg，驗證環境用 6.1.1
# 僅取指定 ZIP 項目，約 1.02 GB。NHR 首幀另約 48 MB
.venv/bin/python scripts/gnm_comfi.py --download
# 指定的真人實拍單例，另加局部模糊，核對前景重疊率
.venv/bin/python scripts/gnm_real_example.py --download --verify
.venv/bin/python scripts/gnm_nhr_eval.py --download
.venv/bin/python scripts/gnm_resolution_eval.py

# 去背開發組與保留組，另配對原掃描標註
.venv/bin/python scripts/gnm_rendered.py --download --development --workers 2
.venv/bin/python scripts/gnm_rendered.py --development --baseline --workers 2
.venv/bin/python scripts/gnm_rendered.py --workers 2
.venv/bin/python scripts/gnm_rendered.py --baseline --workers 2
.venv/bin/python scripts/gnm_rendered.py --fixed --development --workers 2
.venv/bin/python scripts/gnm_rendered.py --fixed --workers 2
.venv/bin/python scripts/gnm_rendered_tape.py --download --workers 2
.venv/bin/python scripts/gnm_rendered_tape.py --fixed --workers 2
# 「查邊界」使用上方 NHR、NOMO 渲染與掃描標註。可加 --limit 2 另存 boundary_smoke.json
.venv/bin/python scripts/gnm_boundary_eval.py --workers 3
.venv/bin/python scripts/gnm_camera_eval.py --workers 2
.venv/bin/python scripts/gnm_alignment_eval.py --workers 2

# 頭腳缺漏提醒。分別需要 BodyM testA / testB、COMFI、NOMO 配準網格
.venv/bin/python scripts/gnm_coverage_eval.py --workers 2
.venv/bin/python scripts/gnm_coverage_photos.py
# 轉檔研究另用上方 unique、extra、COMFI、FFmpeg。可用 --limit 2 另存小樣本。
.venv/bin/python scripts/gnm_photo_changes.py --workers 2
# 橫拍驗證。MADS 約 498 MB，另一項沿用上方 COMFI、NOMO 彩色投影和標註
# 兩者可用 --limit 2 小量測試，分別另存 mads_smoke.json 和 landscape_smoke.json
.venv/bin/python scripts/gnm_mads.py --download --workers 2
.venv/bin/python scripts/gnm_landscape_eval.py --workers 2
# 俯仰相機對照。前兩項沿用上述資料，可加 --limit 2 先跑小組，結果另存 *_smoke.json
.venv/bin/python scripts/gnm_perspective_eval.py --workers 2
.venv/bin/python scripts/gnm_perspective_photos.py --workers 2
# 需接受 MIT / Adobe 研究資料使用條件，已有本機輸入可省略 --download
.venv/bin/python scripts/gnm_perspective_studio.py --download
.venv/bin/python scripts/gnm_coverage_controls.py --workers 2

# 側面細修。使用上方下載的 NOMO 原始與配準掃描、Texel 兩組、BodyM 及 HSRD-100
.venv/bin/python scripts/gnm_envelope_eval.py raw --workers 2
.venv/bin/python scripts/gnm_envelope_eval.py registered --workers 2
.venv/bin/python scripts/gnm_envelope_eval.py texel --workers 2
.venv/bin/python scripts/gnm_turn_profile.py
.venv/bin/python scripts/gnm_refine_eval.py --workers 2
.venv/bin/python scripts/gnm_refine_simulation.py --workers 2
.venv/bin/python scripts/gnm_envelope_case.py
.venv/bin/python scripts/gnm_report.py
.venv/bin/python scripts/gnm_guide.py
```

`gnm_report.py` 及 `gnm_guide.py` 依賴上述完整彙總檔。產物位於 `outputs/evaluation/photo/`，可直接在本機開啟。工作台預設停用研究頁面。要在本機查看已產生的報告，請以 `.venv/bin/python scripts/gnm_web.py --research-pages` 啟動。部分互動頁只在符合內建 SHA-256 時才由 Web 服務提供。使用新版檢視器重建的 COMFI 與 HSRD-100 報告包含長度標註，會與已封存版本的摘要不同，請直接在本機開啟 HTML。保留原報告時，請在獨立副本中重建。

## 瀏覽器驗收

先啟動 `.venv/bin/python scripts/gnm_web.py`。以下測試使用 Node.js、已安裝的 `playwright-core` 和現有 Chromium。設定 `CHROMIUM_EXECUTABLE` 為瀏覽器的絕對路徑，若 Node.js 無法解析該模組，另設 `PLAYWRIGHT_CORE` 指向模組目錄。服務使用非預設埠時，設定 `PORT`。

```bash
node tests/web_smoke.cjs
NOGPU=1 node tests/web_smoke.cjs
node tests/real_smoke.cjs
node tests/samples_smoke.cjs
node tests/privacy_smoke.cjs
.venv/bin/python scripts/gnm_demo.py
node tests/language_smoke.cjs
```

`language_smoke.cjs` 會在離線狀態開啟公開 Demo，再以預設工作台檢查語言切換、長度標註、量尺與清除功能。`privacy_smoke.cjs` 另檢查清除時會移除 3D 量測點與 SVG 圖層。`samples_smoke.cjs` 使用預設工作台，檢查從範例切換到個人照片時，較晚回傳的範例結果不會覆蓋新輸入。

若要驗收離線檢視器與量尺，先依 README 的 CLI 範例建立 `bodym_demo`，完成本頁的快速驗證，再執行下列指令。

```bash
.venv/bin/python scripts/gnm_photo_fit.py \
  --front examples/bodym/front.png --side examples/bodym/side.png \
  --height-cm 174 --name bodym_height
node tests/example_smoke.cjs
node tests/ruler_smoke.cjs
node tests/tape_smoke.cjs
node tests/gaps_smoke.cjs
node tests/retake_smoke.cjs
```

`tests/` 中的 `report_smoke.cjs`、`guide_smoke.cjs`、`profiles_smoke.cjs`、`comfi_smoke.cjs`、`scan_smoke.cjs` 和 `envelope_smoke.cjs` 驗收各自的研究頁面，需先產生對應檔案。

## 早期實驗腳本

`scripts/gnm_fit5.py` 先產生 `outputs/fit/gnm_fit_p.npy`，再用 `scripts/gnm_render.py` 繪圖。`gnm_body_types.py` 與 `gnm_proportions.py` 將範例寫入 `outputs/samples/`，`gnm_photo_eval.py` 將合成剪影對照寫入 `outputs/evaluation/`。
