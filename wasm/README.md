# Phase 2A · 從剪影擬合到網格量測

使用同一組固定 A 姿勢的 GNM Body V4 基底，分兩條路徑驗證 Rust 編譯成的 WASM。

1. 給定 [Python 求解器](../scripts/gnm_solver.py) 的 `fit.x`，生成頂點和關節、對齊地面、量 19 項尺寸，並將 11 條皮尺路徑與 Python 對照。
2. 只給定正側面二值剪影、身高與選填體重，由 WASM 重新取 200 列輪廓、選擇完整或精簡版特徵、取得 BodyM v3 目標值，執行最多 9 步 Gauss–Newton 擬合，再從完成的網格取尺寸。這條路徑不讀第一步的參數或 Python 參考解。

這裡檢查的是在**相同剪影**下兩份實作的數值差異。照片解碼與去背的差異、實拍與真人皮尺的差距需要分開評估。

## 重跑

從專案根目錄執行。使用[現有 Python 環境](../README.zh-TW.md#python-工作台)、Rust 1.88 以上、`wasm32-unknown-unknown` target 和 Node.js 22 以上。確認 `cargo`、`rustc`、`node` 都在 `PATH`。Rust crate 無第三方相依，使用 `--locked --offline` 編譯。Python 會按[專案規則](../models/README.md)尋找與驗證 GNM 權重，缺少時會下載。

```bash
rustup target list --installed
# 若缺少 target，執行 rustup target add wasm32-unknown-unknown
.venv/bin/python scripts/gnm_wasm.py
```

預設在 Node.js 的 WebAssembly runtime 跑純量版。加上 `--browser` 會再跑同一份 binary 與參數，使用已安裝的 `playwright-core` 和 Chromium。設 `CHROMIUM_EXECUTABLE` 為瀏覽器的絕對路徑，若 Node.js 無法解析套件，另設 `PLAYWRIGHT_CORE` 指向模組目錄。瀏覽器的 loopback 請求由 Playwright 攔截，僅提供本機測試檔，不需啟動工作台。加上 `--simd` 時 runtime 須支援 `simd128`。

```bash
.venv/bin/python scripts/gnm_wasm.py --browser
.venv/bin/python scripts/gnm_wasm.py --browser --simd --extended
.venv/bin/python scripts/gnm_wasm.py --simd --stress 128
```

每次通過會在 `outputs/evaluation/wasm/mesh_<時間戳>/` 留下獨立結果。失敗時以非零狀態結束。相關測試可分開執行，最後一行使用最近一次成功的結果。

```bash
PYTHONPATH=scripts .venv/bin/python -m unittest discover -s tests -p test_wasm.py -v
cargo test --manifest-path wasm/Cargo.toml --locked --offline
node tests/wasm_smoke.mjs "$(printf '%s\n' outputs/evaluation/wasm/mesh_* | sort | tail -1)"
```

## 資料與介面

| 檔案 | 內容 |
| --- | --- |
| `gnm_mesh.wasm`、`model.bin` | Rust release 模組與共用基底。模型不含案例的 `fit.x` 或擬合後座標 |
| `calibration.bin` | 由隨附 BodyM v3 權重無損轉成固定順序的 f32 陣列，欄位見 [export](../scripts/gnm_wasm_assets.py) 和 [predict.rs](src/predict.rs) |
| `masks.bin` | 各組正面、側面遮罩連續排列。每像素一個 byte，背景 0、人物 1 |
| `parameters.json` | 四組 115 維參數、模型 SHA-256、座標約定、關節名稱與公開輸入來源 |
| `reference.npz` | Python 基準。公開案例直接取 `fit.vertices`、`fit.joints` |
| `fit_reference.json`、`fit_reference.npz` | Python 從同一份遮罩擬合的參數、尺寸、診斷與座標 |
| `node.npz`、選用的 `chromium.npz` | 從各自的 WASM memory 讀回的實際陣列 |
| `report.json` | 各案例的誤差、拓撲檢查、計時、大小、版本與摘要 |

`bodym` 使用 [BodyM 第一組公開剪影](../examples/bodym/sample.json)、174 cm 和 56.7 kg，`bodym_height` 省略體重。Python 只讀通過摘要驗證的 `sample.json`、`front.png`、`side.png`，不讀掃描標註。`zero` 是全零向量，`synthetic` 以固定 seed 2026 產生。模型資產、生成網格與評估報告保留在 Git 以外。BodyM 範例與校正限非商業研究，授權見[第三方聲明](../models/licenses/NOTICE.md)。

預設另做 2 次完整擬合。`--extended` 包括同一個人的第二組剪影、左右翻轉的側面、4 組[模擬拍攝](../scripts/gnm_simulation.py)及第一組的純幾何模式，均比較有、無體重，共 16 次。所有輸入的長寬、位移與任務順序見 `parameters.json` 的 `pairs`。

額外的 `--stress N` 在 Node.js 以連續的 N 個 seed，分批跑正常引導、近拍、低機位、手臂貼身四種情境，分別輸入身高和身高加模擬體重。每種身形共 8 次擬合。預設從 791071 開始，`--stress 1 --seed 791165` 可重跑一個曾接近求解器收斂門檻的案例。程式將逐筆結果保存在 `stress_fits.json`，彙總寫入 `report.json` 的 `stress`。批次的中間遮罩及網格驗證後即釋放，避免佔用數 GB 的空間。模擬體重由封閉網格體積換算，只供測試輸入。

[模型](../scripts/gnm_model.py) 的 `fit.x` 依序含 15 個 skeletal PCA 與 100 個 body 係數。SVD 方向可能因環境而異，請配對同一次輸出的基底與參數。工作台 `parameters.npz` 的 352 維 `identity` 由 `fit.x @ b.mapping` 得到，無法直接傳給這個介面。相機參數和體重不參與這一步。

```js
import { createEngine } from './wasm/mesh.mjs';

// wasm、coefficients、model、masks 為 Uint8Array，inputs 為解析後的 parameters.json。
const engine = await createEngine(wasm);
const pair = inputs.pairs[0];
for (const view of ['front', 'side']) {
    const { width, height, offset } = pair[view];
    const mask = masks.subarray(offset, offset + width * height);
    const profile = engine.setMask(view, width, height, mask);
    console.log(profile.flags);
}
const observations = engine.observe();
await engine.loadCalibration(coefficients, inputs.coefficients_sha256);
const body = await engine.loadModel(model, inputs.model_sha256);
const fitted = body.fit(pair.height_cm, pair.jobs[0].weight_kg);
console.log(fitted.values.waist * 100); // cm
const vertices = fitted.vertices.slice();
const front = fitted.projection?.views[0]; // image_rect、boundary、camera、lines
console.log(front?.lines.waist.near); // 正面參考腰圍的可見弧，單位 px
const { joints } = body.generate(inputs.parameters.bodym);
const { values, paths, bounds } = body.measure();
const rows = body.torsoProfile(bounds); // 0.5 cm 間距，維度為 cm，path_xz_m 為 m
```

瀏覽器版在專用 worker 中依序呼叫 `loadCalibration`、`loadModel`，可以提供 `{ byteLength, async readInto(view) }` 取代完整的 `Uint8Array`。回呼將檔案寫入指定的 `Uint8Array`，回傳實際寫入的 byte 數。載入期間不得呼叫會擴展記憶體的其他方法。寫入不足、摘要不符或格式檢查失敗時，載入會拒絕該檔案並允許重試。

模組沒有 host imports。JS 用 Web Crypto 核對摘要，WASM 檢查格式、有限值與索引範圍。頂點和關節都是 `Float64Array` 的 XYZ 三元組，以 m 為單位，+Y 向上、+Z 向前。`body.faces` 和 `body.torsoEdges` 使用從 0 起算的 `Uint16Array`。每次呼叫都可能重用或擴展 WASM memory，保留網格、關節或索引時先 `.slice()`。每個案例鍵的前 37,105 列是頂點，後 64 列是關節。用 `np.load(..., allow_pickle=False)` 讀取。

擬合後的 `projection` 與 [Python 投影](../scripts/gnm_projection.py) 共用 720 × 640 的座標系，左半為正面、右半為側面。`image_rect` 表示來源圖在畫布上的 `[x, y, width, height]`。`boundary` 是軀幹左右邊界，`lines` 將胸、參考腰、最細腰與臀圍各分為 `near`、`far` 兩段弧線。要投影自訂皮尺，將 `rows` 的截面還原成 `[x, height_cm / 100, z]` 點列後交給 `projectTape(path, view.camera)`。無法產生投影時仍能使用 3D 網格與量測結果。

網格位移的輸入係數、基底和輸出位移以 f32 表示。WASM 內積使用 f64 累加，最後一次捨入至 f32。不同 BLAS 的 reduction 順序會影響 Python 最低幾個有效位，當相鄰兩步的成本改善接近門檻時，有可能影響停止步數。報告記錄兩邊的迭代次數，並檢驗實際輸出差異。

`model.bin` 使用 little-endian 與 C 順序。開頭是 `GNM4` 及 11 個 `u32`，依序為版本 2、參數數量 P、頂點數 V、關節數 J、三角形數 F、皮膚頂點數、胯下頂點數和 4 組邊的數量。後續陣列按 [Rust Model](src/lib.rs) 排列。

| 欄位 | 型別 | 形狀 |
| --- | --- | --- |
| `base` | f32，GNM 原始模板可無損表示 | V × 3 |
| `jac_v` | f32 | V × 3 × P |
| `joints` | f64 | J × 3 |
| `jac_j` | f64 | J × 3 × P |
| `joint_ids`、`crotch`、`padding` | u16 | 12、21、3 |
| `torso`、`neck`、`leg`、`arm` | u16 端點索引對 | 14,884、23,610、7,698、8,174 對 |
| `faces` | u16 | F × 3 |

## 如何解讀結果

- 對同索引的點直接計算 3D 歐氏距離，不重新對齊。分別記錄最大值、RMS、p95 和最大值的索引。三角形 74,000 筆須逐項同序。頂點、關節的最大位移、身高差及最低點距地面的絕對值各須 ≤ 0.003 mm。這是本階段參照 [Python 數值測試](../tests/test_numerics.py) 所選的工程容差。
- `python_measurement_abs_mm` 是 Python 分別量兩份網格所得的 19 項差值。`wasm_measurement_abs_mm` 使用 WASM 量自己的網格，和 Python 基準比較。另核對每條皮尺的長度、兩個方向的頂點到線段距離和軀幹高度範圍，容差均為 0.003 mm。
- `fits` 記錄各組擬合的逐項差值，`fit` 為彙總。胸、參考腰、臀圍各需在 0.1 cm 以內，其他 16 項各需在 0.2 cm 以內。另核對輪廓、特徵、回歸目標、警示和回傳參數重建的座標。`fit_ms` 包含預測、求解、量測與讀取結果，另列的 `profile_ms` 是兩張遮罩的處理時間。
- `projection_px` 逐視角檢查來源圖位置與大小、軀幹左右邊界和四條量測線。每段弧線比較雙向頂點到線段的最大距離，避免把取樣點不同誤認為位置不同。各項在 720 × 640 畫布上容許 0.1 px 的工程差異。
- Python 限單執行緒 BLAS。兩邊都輪流使用四組參數，暖機 5 次後計時 30 次，報告 median 和 p95。計時涵蓋網格、關節與落地，WASM 含參數寫入。排除檔案讀取、擬合、序列化與量測。`init_ms` 另計 WASM 編譯實例化、模型摘要、複製與檢查，`first_ms` 是首次生成。`memory_bytes` 僅計 WASM linear memory，瀏覽器載入資產時還有額外用量。
