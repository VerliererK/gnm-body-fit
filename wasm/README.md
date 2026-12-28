# Phase 2A · 在本機比對 Python 與 WASM 網格

這一步從 [Python 求解器](../scripts/gnm_solver.py) 已決定身高的 `fit.x` 開始。Rust 在 WASM 中生成固定 A 姿勢的頂點與關節，找出最低頂點，對兩者套用同一個 Y 平移。三角形沿用 GNM Body V4 的完整拓撲。剪影處理、尺寸預測、Gauss–Newton 擬合與量測仍由 Python 執行。既有工作台和線上 Demo 都不載入這個模組。

## 重跑

從專案根目錄執行。使用[現有 Python 環境](../README.zh-TW.md#快速開始)、Rust 1.88 以上、`wasm32-unknown-unknown` target 和 Node.js 22 以上。確認 `cargo`、`rustc`、`node` 都在 `PATH`。Rust crate 無第三方相依，使用 `--locked --offline` 編譯。Python 會按[專案規則](../models/README.md)尋找與驗證 GNM 權重，缺少時會下載。

```bash
rustup target list --installed
# 若缺少 target，執行 rustup target add wasm32-unknown-unknown
.venv/bin/python scripts/gnm_wasm.py
```

預設在 Node.js 的 WebAssembly runtime 跑純量版。加上 `--browser` 會再跑同一份 binary 與參數，使用已安裝的 `playwright-core` 和 Chromium。設 `CHROMIUM_EXECUTABLE` 為瀏覽器的絕對路徑，若 Node.js 無法解析套件，另設 `PLAYWRIGHT_CORE` 指向模組目錄。瀏覽器的 loopback 請求由 Playwright 攔截，僅提供本機測試檔，不需啟動工作台。加上 `--simd` 時 runtime 須支援 `simd128`。

```bash
.venv/bin/python scripts/gnm_wasm.py --browser
.venv/bin/python scripts/gnm_wasm.py --browser --simd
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
| `parameters.json` | 四組 115 維參數、模型 SHA-256、座標約定、關節名稱與公開輸入來源 |
| `reference.npz` | Python 基準。公開案例直接取 `fit.vertices`、`fit.joints` |
| `node.npz`、選用的 `chromium.npz` | 從各自的 WASM memory 讀回的實際陣列 |
| `report.json` | 各案例的誤差、拓撲檢查、計時、大小、版本與摘要 |

`bodym` 使用 [BodyM 第一組公開剪影](../examples/bodym/sample.json)、174 cm 和 56.7 kg，`bodym_height` 省略體重。Python 只讀通過摘要驗證的 `sample.json`、`front.png`、`side.png`，不讀掃描標註。`zero` 是全零向量，`synthetic` 以固定 seed 2026 產生。模型資產、生成網格與評估報告保留在 Git 以外。BodyM 範例與校正限非商業研究，授權見[第三方聲明](../models/licenses/NOTICE.md)。

[模型](../scripts/gnm_model.py) 的 `fit.x` 依序含 15 個 skeletal PCA 與 100 個 body 係數。SVD 方向可能因環境而異，請配對同一次輸出的基底與參數。工作台 `parameters.npz` 的 352 維 `identity` 由 `fit.x @ b.mapping` 得到，無法直接傳給這個介面。相機參數和體重不參與這一步。

```js
import { loadBody } from './wasm/mesh.mjs';

// wasm 和 model 為 Uint8Array，inputs 為解析後的 parameters.json。
const body = await loadBody(wasm, model, inputs.model_sha256);
const { vertices, joints } = body.generate(inputs.parameters.bodym);
const faces = body.faces;
```

模組沒有 host imports。JS 用 Web Crypto 核對摘要，WASM 檢查格式、有限值與索引範圍。頂點和關節都是 `Float64Array` 的 XYZ 三元組，以 m 為單位，+Y 向上、+Z 向前。下次 `generate` 會重用記憶體，要保留前一次結果請先 `.slice()`。三角形為從 0 起算的 `Uint16Array`。三份 NPZ 都用 `faces` 存索引，每個案例鍵的前 37,105 列是頂點，後 64 列是關節。用 `np.load(..., allow_pickle=False)` 讀取。

`model.bin` 使用 little-endian 與 C 順序。開頭是 `GNM4` 及五個 `u32`，依序為版本 1、參數數量 P、頂點數 V、關節數 J、三角形數 F。後續陣列按 [Rust Model](src/lib.rs) 排列。

| 欄位 | 型別 | 形狀 |
| --- | --- | --- |
| `base` | f32，GNM 原始模板可無損表示 | V × 3 |
| `jac_v` | f32 | V × 3 × P |
| `joints` | f64 | J × 3 |
| `jac_j` | f64 | J × 3 × P |
| `faces` | u16 | F × 3 |

## 如何解讀結果

- 對同索引的點直接計算 3D 歐氏距離，不重新對齊。分別記錄最大值、RMS、p95 和最大值的索引。三角形 74,000 筆須逐項同序。頂點、關節的最大位移、身高差及最低點距地面的絕對值各須 ≤ 0.003 mm。這是本階段參照 [Python 數值測試](../tests/test_numerics.py) 所選的工程容差。
- `python_measurement_abs_mm` 是 Python 的 `gnm_measure.measure` 分別量兩份網格所得的 19 項差值，用來觀察誤差傳遞。這些數字不能表示真人尺寸誤差，也不能驗證尚未移植的 WASM 量測程式。
- Python 限單執行緒 BLAS。兩邊都輪流使用四組參數，暖機 5 次後計時 30 次，報告 median 和 p95。計時涵蓋網格、關節與落地，WASM 含參數寫入。排除檔案讀取、擬合、序列化與量測。`init_ms` 另計 WASM 編譯實例化、模型摘要、複製與檢查，`first_ms` 是首次生成。`memory_bytes` 僅計 WASM linear memory，瀏覽器載入資產時還有額外用量。
