# GNM Body Fit

**[線上互動 Demo](https://verliererk.github.io/gnm-body-fit/?lang=zh-TW)** · [快速開始](#快速開始) · [English](README.md)

用**身高、正面照和 90° 側面照**建立個人的 3D 身形，唯一選填資料是體重。程式在本機執行，以 Google GNM Body V4 擬合貼身衣物的可見輪廓，優先估計胸圍、腰圍與臀圍，兼顧四肢尺寸和全身比例。

輸出為標準 A 姿勢、通用頭部、素色表面的靜態網格。模型沿著衣物外輪廓擬合，不推測衣物下的細節。

線上 Demo 可旋轉預先建立的 BodyM 範例模型，並移動水平皮尺量測軀幹。使用自己的照片建模時，請啟動本機工作台。

> **僅供非商業研究。** 隨附的校正模型使用 [BodyM](https://registry.opendata.aws/bodym/) 資料，適用 [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/)。請使用本人或已取得授權的成人照片。重要尺寸請在相同高度用皮尺複核。

![本機工作台顯示 COMFI 正側面照片、3D 身形與量測線](docs/real.png)

*[COMFI 實拍範例](examples/comfi/sample.json)使用兩張公開影格，另將臉部加強模糊。近側面影像取自行走片段，參考標註涵蓋四段肢體長度。*

## 主要功能

- 對照正側面原圖檢查去背結果，直接修正剪影。
- 查看 **19 項尺寸**，包含 11 個圍度。上下移動水平皮尺，觀察不同高度的軀幹周長、寬度與厚度。
- 匯出 GLB 或 OBJ 模型、CSV 或 JSON 尺寸資料，並用離線 3D 檢視器重新查看結果。

| 輪廓比對 | 水平皮尺 |
| --- | --- |
| ![COMFI 正側面照片疊上模型軀幹輪廓與腰圍量測線](docs/overlay.png) | ![3D 模型上相同高度的腰圍量測線、橫截面與皮尺控制項](docs/tape.png) |

綠線顯示模型軀幹與照片的貼合程度，橘線標出參考腰圍的位置。在相同的離地高度 **105.9 cm**，模型估算的腰圍為 **78.3 cm**。COMFI 沒有提供實測腰圍可供比對。

## 快速開始

準備 Python 3.12、[uv](https://docs.astral.sh/uv/)、Git 與瀏覽器。在專案根目錄以 POSIX shell 執行。

```bash
uv sync --locked
.venv/bin/python scripts/gnm_web.py --prepare
.venv/bin/python scripts/gnm_web.py
```

首次安裝需要網路。`--prepare` 會下載缺少的 GNM Body V4 與 PP-MattingV2 權重並驗證檔案，合計約 115 MB。準備完成後可在 CPU 離線推論。

1. 開啟[繁體中文工作台](http://127.0.0.1:8765/)或[英文工作台](http://127.0.0.1:8765/?lang=en)。右上角可切換語言，保留目前模型。按「真人實拍」試用照片去背、「真人剪影」比較有無體重的結果，或按「彩色投影」試用掃描衍生的影像。
2. 按「清除」，輸入赤腳身高（cm）。知道近期體重（kg）可一併填入。選取正、側面各一張照片，按「修正剪影」對照原圖檢查邊界。
3. 按「建立 3D 模型」。旋轉模型、切換到「輪廓」查看疊圖，或用「水平皮尺」量取指定離地高度的軀幹周長。
4. 下載 GLB 或「完整 ZIP」。解壓後開啟 `viewer.html` 即可用繁體中文離線查看。按 `Ctrl+C` 停止服務。

伺服器只監聽本機 loopback，上傳的照片在記憶體中處理。下載檔與 CLI 輸出包含敏感的身形資料，請妥善保存，個人照片建議放在專案目錄外。

### 離線互動 Demo

完成安裝後，執行 `.venv/bin/python scripts/gnm_demo.py`，用瀏覽器開啟 `outputs/samples/demo/index.html`。這份中英文單檔內含由一組公開 BodyM 剪影預先建立的模型，可離線旋轉、查看尺寸和移動皮尺。使用自己的照片建模需要啟動本機工作台。

## 拍攝方式

- 穿貼身衣褲、赤腳、收好長髮。自然站直，正常呼吸。
- 相機固定在腰部高度，鏡頭水平，距離約 3–4 m。用一般鏡頭、均勻光線和有反差的背景，頭頂和腳底都要留白。
- **正面**　雙腳與髖同寬，手臂向外約 25–35°，讓腰部兩側和背景分開。
- **側面**　肩膀和髖部一起向左或右轉滿 90°，雙腳前後對齊，雙臂放鬆。若軀幹扭轉或輪廓被遮住，請重新拍攝。

建議使用 JPEG、HEIC/HEIF、PNG、WebP 或 AVIF 原圖，也支援透明背景圖與黑白剪影。

## 命令列

```bash
.venv/bin/python scripts/gnm_photo_fit.py \
  --front examples/bodym/front.png --side examples/bodym/side.png \
  --height-cm 174 --weight-kg 56.7 --name bodym_demo
```

將路徑與數值換成自己的資料。省略 `--weight-kg` 即可只填身高。省略 `--name` 會依時間命名，已有同名目錄時會停止以保留舊檔。執行 `--help` 可查看指定遮罩、透視校正與側面細修等選項。

上述範例會在 `outputs/fit/bodym_demo/` 產生十個檔案。

| 檔案 | 內容 |
| --- | --- |
| `model.glb`、`model.obj`、`viewer.html` | 公尺制、Y 軸朝上的網格，以及離線互動檢視器 |
| `measurements.csv`、`measurements.json` | 19 項尺寸（cm），含 11 個圍度。JSON 另含診斷資訊 |
| `sections.json`、`torso.csv`、`torso.json` | 量測線與每隔 0.5 cm 的軀幹截面 |
| `overlay.png`、`parameters.npz` | 剪影疊圖與可重建網格的參數 |

## 運作原理

1. **擷取剪影**　[PP-MattingV2](scripts/gnm_photos.py) 將人物從背景中分離。若輸入黑白剪影或透明背景圖，程式會跳過自動去背。
2. **估計尺寸**　程式在每張剪影的 200 個高度取樣，結合身高與選填體重，由使用 BodyM 剪影和模擬體型訓練的[迴歸模型](scripts/gnm_predict.py)估計目標尺寸。
3. **擬合網格**　[Gauss–Newton 求解器](scripts/gnm_solver.py)固定姿勢，調整 GNM 體型與骨骼比例，讓正側面投影符合剪影，並讓網格尺寸接近目標值。
4. **量取圍度**　程式從最終網格計算圍度。量軀幹時，先從水平截面排除雙臂，再以凸包周長模擬拉緊的皮尺。詳見[模型與量測定義](models/README.md)。

## 尺寸誤差

在 **BodyM Test-B** 中，加填體重後，三圍平均絕對誤差（MAE）從 **3.16 cm 降至 2.34 cm**，三項同時落在 ±3 cm 內的比例從 **36.2% 提升至 48.1%**。

| BodyM 測試集 | 人數 | 影像對數 | 雙剪影以外的輸入 | 三圍 MAE | 三圍同時達標（±3 cm） |
| --- | ---: | ---: | --- | ---: | ---: |
| Test-A | 87 | 1,684 | 身高 | 2.12 cm | 50.7% |
| Test-A | 87 | 1,684 | 身高＋體重 | 1.47 cm | 72.7% |
| Test-B | 400 | 1,160 | 身高 | 3.16 cm | 36.2% |
| Test-B | 400 | 1,160 | 身高＋體重 | 2.34 cm | 48.1% |

三圍 MAE 取胸圍、參考腰圍與臀圍的絕對誤差平均。達標率則要求同一對影像的**每一項**誤差都不超過 3 cm。兩個指標都先平均同一人的多次拍攝結果，再讓每人等權計入。

[BodyM](https://adversarialbodysim.github.io/) 提供的真人剪影分別來自受控實驗室（Test-A）和鏡頭角度與光線較多變的環境（Test-B）。兩組都跳過自動去背。[原研究](https://arxiv.org/abs/2210.05667)將真人掃描配準至 SMPL，轉為標準 A 姿勢後沿預定的網格頂點路徑計算參考尺寸。這些成績無法直接推論手機實拍與裁縫皮尺實測的差距。另見[實拍與皮尺驗證](docs/validation.md#如何解讀)。

## 誤差來源與限制

**皮尺放在哪個高度，會影響比對結果。** 在另一組 [NOMO](https://doi.org/10.5281/zenodo.3735905) 掃描分析中，我們保持每個人的擬合網格不變，只改在掃描儀記錄的腰高重新量測。自然腰圍組的 MAE 從 4.71 降至 3.37 cm，最大腰圍組從 2.38 降至 1.64 cm。這項比較額外使用了日常建模時未知的參考高度。

| 誤差來源 | 對估計結果的影響 |
| --- | --- |
| 量測定義 | 程式分別回報位置較低的參考腰圍（`waist`）和搜尋範圍內的最細腰圍（`natural_waist`）。BodyM 未公開個別腰高或確切的頂點路徑。 |
| 站姿 | 固定的 A 姿勢無法重現個人的骨盆傾斜或脊椎彎曲程度，模型可能將部分姿勢差異解讀成體型差異。 |
| 鏡頭與剪影 | 鏡頭傾斜、側身未轉滿 90°、衣物寬鬆或手臂遮腰，都可能改變影像中的軀幹寬度或厚度。 |
| 雙視角的限制 | 寬度和厚度相同的截面仍可能有不同周長，擬合結果也受限於 GNM 能表達的體型範圍。 |

## 開發與授權

```bash
PYTHONPATH=scripts .venv/bin/python -m unittest discover -s tests -v
```

專案保留[示範輸入](examples/)、[測試程式](tests/)與[研究腳本](scripts/)。生成報告、個人匯出檔、完整資料集及上游模型快取都留在本機。需要比對研究報告的測試會在缺檔時跳過。執行方式見[驗證與重現指南](docs/validation.md)。

Google GNM、PP-MattingV2、Amazon Science BodyM、COMFI 和 HSRD-100 的授權與出處見[第三方聲明](models/licenses/NOTICE.md)。上游模型與隨附研究素材各有適用的授權條款。
