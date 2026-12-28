# GNM Body Fit

## 溝通

- 使用繁體中文（zh-TW），保留 code、identifiers、CLI commands 和 technical terms 的原文。

## Python 與依賴管理

- 專案工作使用專案內的 `.venv`，從根目錄執行 `.venv/bin/python scripts/<script>.py`。需要建立環境或新增依賴時使用 `uv venv` 或 `uv add`。
- 禁止使用全域 Python 執行專案，也禁止透過 `pip install` 或 `pip install --user` 安裝到全域或使用者環境。
- 一次性腳本或工具使用 `uv run --with <pkg> ...`，例如 `uv run --with requests python script.py`。
- 不安裝 TensorFlow 或其他超大型第三方套件。保留 `pyproject.toml` 中針對 `google-gnm` 的 `[[tool.uv.dependency-metadata]]` 設定，避免間接引入大型依賴。

## 專案結構與驗證

- 腳本放在 `scripts/`。透過 `gnm_paths.output_dir()` 取得輸出目錄，依用途使用 `fit`、`samples` 或 `evaluation`。執行方式見 [README.md](README.md)。
- `gnm_render.py` 需要 `gnm_fit5.py` 產生的 `outputs/fit/gnm_fit_p.npy`。GNM 在本機沒有模型快取時會下載模型資料。
- 腳本會覆寫同名輸出。若只需驗證程式，將 `scripts/` 複製到暫存目錄，使用原專案的 `.venv/bin/python` 執行副本。只切換工作目錄無法隔離輸出。

## Playwright

- 禁止執行 `playwright install` 或下載 bundled browsers。

## Claude

- 使用者要求與 Claude 討論、諮詢、Review、交叉驗證、續問或委派任務時，自動使用 `claude-collab` Skill。
- 呼叫 Claude CLI 時不指定模型，忽略模型名稱與非致命警告，耐心等待回應。
