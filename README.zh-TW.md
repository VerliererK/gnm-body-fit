# GNM Body Fit

用兩張全身照和身高，在手機或電腦上建立 **3D 身形，估算 19 項尺寸**。

**[開啟 PWA](https://verliererk.github.io/gnm-body-fit/?lang=zh-TW)** · [使用指南](docs/guide.zh-TW.md) · [English](README.md)

[![側面拍攝教學、BodyM 立體模型，以及正側面剪影上的參考腰圍](docs/pwa-zh-TW.png)](docs/pwa-zh-TW.png)

## 核心特色

- 🔒 **裝置端運算**　照片與身形資料留在目前分頁，不會上傳。
- 📴 **離線建模**　先下載離線資產，沒有網路也能拍照和建立模型。
- 📏 **19 項尺寸**　查看胸圍、參考腰圍、臀圍與四肢長度，也能移動自由皮尺，量取軀幹不同高度的圍度。
- 🧍 **Google GNM Body V4**　根據正面與側面剪影擬合 3D 網格。
- ⚡ **Rust 與 WebAssembly**　在瀏覽器內執行身形擬合演算法。
- 📦 **檔案匯出**　下載 GLB、OBJ 模型，CSV、JSON 尺寸資料，或可隱藏數字的 PNG 圖卡。

## 快速開始

1. **先試範例**　按「檢視完整 19 項尺寸」，就能旋轉模型、比對輪廓，無須開啟相機。
2. **量自己的身形**　按「建立我的 3D 身形」，填入赤腳身高，再拍攝或選取正面和 90° 側面照。體重可留空。
3. **檢查與匯出**　確認剪影後建立模型。重新整理前，從「分享 / 匯出」儲存檔案。

[拍攝方式](docs/guide.zh-TW.md#拍攝方式) · [離線使用](docs/guide.zh-TW.md#離線使用)

## 精度報告

在 **BodyM Test-B** 測試中，加填體重後，胸圍、參考腰圍和臀圍的平均絕對誤差（MAE）**降低約 26%**。

| 正側面剪影以外的輸入 | 三圍 MAE | 三圍皆在 ±3 cm 內 |
| --- | ---: | ---: |
| 身高 | 3.16 cm | 36.2% |
| 身高＋體重 | **2.34 cm** | **48.1%** |

測試涵蓋 **400 人、1,160 組正側面剪影**。兩項指標都先算出每個人的平均結果，再取全體平均。最後一欄只計入胸圍、參考腰圍和臀圍三項誤差都不超過 3 cm 的拍攝結果。

測試直接使用資料集提供的剪影，跳過自動去背。手機實拍結果還會受衣物、站姿和鏡頭角度影響，重要尺寸請用皮尺確認。

[完整結果與限制](docs/guide.zh-TW.md#尺寸誤差) · [實拍與皮尺驗證](docs/validation.md#如何解讀)

## 運作原理

```mermaid
flowchart LR
    A["正面照與側面照"] --> B["PP-MattingV2<br/>去背取剪影"]
    B --> C["估計尺寸"]
    H["身高與體重<br/>(體重選填)"] --> C
    C --> D["擬合 GNM 網格"]
    D --> E["3D 身形與<br/>19 項尺寸"]
```

[擬合原理](docs/guide.zh-TW.md#運作原理) · [Python 工作台](docs/guide.zh-TW.md#python-工作台) · [命令列](docs/guide.zh-TW.md#命令列) · [PWA 建置](docs/browser.md) · [WASM 數值驗證](wasm/README.md)

## 授權與隱私

**限非商業研究**　校正模型使用 [BodyM](https://registry.opendata.aws/bodym/) 資料，適用 [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/)。僅使用經本人同意的成人照片，請妥善保管匯出檔案。詳見[第三方授權聲明](models/licenses/NOTICE.md)。
