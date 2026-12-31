# GNM Body Fit

## 溝通

- 使用繁體中文（zh-TW），保留 code、identifiers、CLI commands 和 technical terms 的原文。

## Python 與依賴管理

- 專案工作使用專案內的 `.venv`，從根目錄執行 `.venv/bin/python scripts/<script>.py`。需要建立環境或新增依賴時使用 `uv venv` 或 `uv add`。
- 禁止使用全域 Python 執行專案，也禁止透過 `pip install` 或 `pip install --user` 安裝到全域或使用者環境。
- 一次性腳本或工具使用 `uv run --with <pkg> ...`，例如 `uv run --with requests python script.py`。
- 正式推論與部署環境維持輕量，避免引入 TensorFlow、PyTorch 等大型訓練框架。
- 研究、實驗與訓練可按需使用 PyTorch、JAX 等套件。大型依賴須放在專案內的獨立虛擬環境或選用依賴群組，與正式推論環境隔離。
- 優先選用可匯出為 ONNX、NumPy 或 WebAssembly 的模型，保留裝置端離線推論能力。
- 保留 `pyproject.toml` 中 `google-gnm` 的 `[[tool.uv.dependency-metadata]]` 設定，避免自動引入非必要依賴。

## 專案結構與驗證

- 腳本放在 `scripts/`。透過 `gnm_paths.output_dir()` 取得輸出目錄，依用途使用 `fit`、`samples` 或 `evaluation`。執行方式見 [README.md](README.md)。
- `gnm_render.py` 需要 `gnm_fit5.py` 產生的 `outputs/fit/gnm_fit_p.npy`。GNM 在本機沒有模型快取時會下載模型資料。
- 腳本會覆寫同名輸出。若只需驗證程式，將 `scripts/` 複製到暫存目錄，使用原專案的 `.venv/bin/python` 執行副本。只切換工作目錄無法隔離輸出。

## 測試原則

- 優先測試核心功能、數值正確性與已知 bug，避免重複及不必要的防禦性測試。
- 功能移除或棄用時，同步清理相關測試。

## 研究約束

- 研究以受試者穿著緊身衣為目標情境；涉及衣物變化的實驗另行設計，避免同時引入過多變因。

## Playwright

- 禁止執行 `playwright install` 或下載 bundled browsers。
