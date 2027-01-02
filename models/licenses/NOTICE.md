# 第三方模型與資料

## 上游模型

程式在本機執行推論。Git 儲存庫未收錄以下兩個上游權重。首次執行 `--prepare` 會按固定版本下載缺少的檔案，驗證檔案大小與 SHA-256。詳見[權重位置與載入順序](../README.md)。

- [Google GNM](https://github.com/google/GNM/tree/69a73d4e70c0daacdb2af9e71cc8e52260868781) 與 [GNM Body V4 權重](https://huggingface.co/google/gnm-v4/tree/8d61589a34a9d2edbaf29a36bf280421f3aab632)，Google，Apache-2.0。詳見 [GNM-LICENSE.txt](GNM-LICENSE.txt)，包含 Salvador Medina 的 MIT 授權聲明。Google 模型卡要求學術研究引用 Ploumpis 等人，[*GNM Head: A Generative aNthropometric Model of the human head*](https://arxiv.org/abs/2607.23687)。本專案使用 Body 變體。
- [PP-MattingV2](https://github.com/PaddlePaddle/PaddleSeg/tree/develop/Matting) 由 PaddleSeg 團隊提供。[t04glovern 轉換的 ONNX](https://huggingface.co/t04glovern/ppmattingv2-human-onnx/tree/4bf7a0e78b8bd81d1c3e6560a1471d91251374c1) 採用 Apache-2.0。詳見 [PP-MattingV2-LICENSE.txt](PP-MattingV2-LICENSE.txt)。

## 瀏覽器版發行內容

相機的即時引導採用 Google MediaPipe Pose，由 [OpenCV Zoo](https://github.com/opencv/opencv_zoo/tree/48b10fa505aeb51fbd127fc60a5c660040e823b7/models/pose_estimation_mediapipe) 提供 ONNX 版本 `pose_estimation_mediapipe_2023mar.onnx`（SHA-256：`9d89c599319a18fb7d2e28451a883476164543182bafca5f09eb2cf767ed2f3f`）和該目錄的 [Apache-2.0 授權](https://github.com/opencv/opencv_zoo/blob/48b10fa505aeb51fbd127fc60a5c660040e823b7/models/pose_estimation_mediapipe/LICENSE)，網站上的授權檔名為 `MediaPipe-Pose-LICENSE.txt`。此模型僅供預覽提示，不參與尺寸估算。

[GitHub Pages](https://verliererk.github.io/gnm-body-fit/) 的預設建置包（`scripts/gnm_pages.py`）將 GNM Body V4 轉換為 115 維固定姿勢 `GNM4` v3（`jac_v` 以 IEEE-754 FP16 儲存，載入時展開為 FP32）及關節、拓撲與量測分區，並由本專案對 PP-MattingV2 與 MediaPipe Pose 執行 ONNX Runtime `ORT_ENABLE_BASIC` 圖最佳化（折疊 `BatchNormalization` 並將 `Constant` 轉為 initializer）與大型 `float32` 權重之標準 FP16 轉換（加掛 `Cast(to=FLOAT)` 節點以維持 FP32 推論），兩份修改後 ONNX 的 `doc_string` 與 `metadata_props` 內均載明修改聲明（Apache-2.0 §4(b)）。若以 `--fp32` 建置，則改採 `GNM4` v2（FP32）並原樣提供兩份未修改的上游 ONNX。建置包另含轉為瀏覽器二進位格式的研究校正權重，授權文字與來源隨網站提供。BodyM 相關權重與範例限非商業研究。

瀏覽器版使用 [Microsoft ONNX Runtime Web 1.31.1](https://github.com/microsoft/onnxruntime/tree/v1.31.1)，MIT 授權。建置包從已核對摘要的 npm 發行檔取得 WASM 執行環境，並附上 [MIT 授權](https://github.com/microsoft/onnxruntime/blob/v1.31.1/LICENSE) 和 [第三方聲明](https://github.com/microsoft/onnxruntime/blob/v1.31.1/ThirdPartyNotices.txt)，檔名分別為 `onnxruntime-LICENSE.txt` 和 `onnxruntime-ThirdPartyNotices.txt`。

## 隨附的研究權重與範例

- [BodyM](https://registry.opendata.aws/bodym/) 的真人剪影、身高、體重及掃描標註由 Amazon Science 提供，採用 [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/)。研究校正權重 `bodym_v3.npz` 由這批資料與另行模擬的 GNM 樣本訓練。頭腳缺漏提醒 `coverage_v1.npz` 使用 train 剪影、GNM 模擬與這兩類剪影的截短版本。相機俯仰提醒及選用校正 `perspective_v1.npz` 以 GNM 合成投影訓練，並使用 BodyM train 的正側面剪影做正則化。這三份權重均隨專案提供，適用上述非商業授權。`examples/bodym/` 隨附同一位受試者的前兩組 BodyM Test-B 示範剪影，第一組 photo ID 為 `d151534ec2286935a58485f594f95464`，第二組為 `8659001c5f3d675871b418c374b886d0`。四張 PNG 未修改，身高與體重擷取自公開欄位。`reference.csv` 使用本機代號與重新命名的欄位，數值四捨五入至小數點後六位。請將校正權重與示範內容限於非商業研究使用。引用 Ruiz 等人，[*Human Body Measurement Estimation with Adversarial Augmentation*](https://arxiv.org/abs/2210.05667)。
- [COMFI](https://doi.org/10.5281/zenodo.17223909) 由 Kahina Chalabi、Maxime Sabbah、Nicolas Gouget、Mohamed Adjel、Guilhem Saurel、Krzysztof Wojciechowski、Bruno Watier 與 Vincent Bonnet（2025）依 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 提供。`examples/comfi/` 中的兩張 PNG 取自 2112 號第 2 號相機的 Static 第 43 幀與 CircularWalking 第 636 幀。兩幀均保留完整畫面，臉部局部加強 Gaussian blur，移除 metadata 後轉存 PNG。`sample.json` 列來源與身高、體重，`reference.json` 擷取左側 Vicon 關節距離中位數。`scripts/comfi_manifest.json` 是重現用的影格索引與摘要。`docs/` 內的 `real`、`overlay`、`tape` 及其 `-en` 版本 PNG 為此案例的中英文工作台截圖，部分畫面裁切至量測區域，含使用 BodyM 研究校正重建的模型。相關量法見[資料集論文](https://doi.org/10.1177/02783649261468361)。
- [HSRD-100](https://huggingface.co/datasets/digitalrealitylab/HSRD-100) 由 [Digital Reality Lab](https://www.digitalrealitylab.com/) 依 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 提供。`examples/hsrd/` 中的兩張 JPEG 由本專案從 HSR0042-Body-045 的 LOD1 掃描、貼圖與頂點色投影產生。示範採用該案例的身高與體重，未調整掃描形狀。

## 另行取得的研究資料

[重現研究](../../docs/validation.md)會依實驗使用下列來源。各項原始資料、個人模型與生成報告不隨專案發佈。請在下載及使用前查閱各資料來源的授權條件。

- [UniqueData](https://huggingface.co/datasets/UniqueData/body-measurements-dataset) 和 [ud-biometrics](https://huggingface.co/datasets/ud-biometrics/body-measurements-image-dataset) 提供實拍雙照和尺寸標註，適用 [CC BY-NC-ND 4.0](https://creativecommons.org/licenses/by-nc-nd/4.0/)。驗證指南僅列彙總指標。
- [Human Segmentation MADS Dataset, 1192 images](https://www.kaggle.com/datasets/tapakah68/segmentation-full-body-mads-dataset) v6，KUCEV ROMAN（2023），[CC BY-ND 4.0](https://creativecommons.org/licenses/by-nd/4.0/)。上游影片來自 [CityU VISAL MADS](https://visal.cs.cityu.edu.hk/research/mads)，Weichen Zhang、Zhiguang Liu、Liuyang Zhou、Howard Leung、Antoni B. Chan，*Martial Arts, Dancing and Sports Dataset*，Image and Vision Computing 61, 22–39（2017）。
- [NHR](https://wuminye.github.io/NHR/datasets.html)，Wu、Wang、Hu 與 Yu，*Multi-View Neural Human Rendering*，CVPR 2020，依 [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) 釋出。
- [Texel BodyScan Dataset](https://github.com/m-krivov/Texel-BodyScan-Dataset)，TEXEL LLC 與 Lomonosov Moscow State University，依 [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/) 釋出。
- [SINTEF](https://doi.org/10.82923/h5fd-s294)，Kirkhus 等人，[Capturing Realistic Human Body 3D Data](https://doi.org/10.15221/26.26)，[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)。本機研究從點雲投影剪影，與裁縫實測數值對照。
- [NOMO-3d-400](https://doi.org/10.5281/zenodo.3735905) 和 [Silhouette Body Measurement Benchmarks](https://doi.org/10.5281/zenodo.5172126) 來自相互重疊的 NOMO 資料。遵循作者的科學研究條件。引用 Yan, S., Wirta, J. & Kämäräinen, J. [*Anthropometric clothing measurements from 3D body scans*](https://doi.org/10.1007/s00138-019-01054-4). Machine Vision and Applications 31, 7 (2020)。
- [MIT / Adobe 研究資料](https://people.csail.mit.edu/drdaniel/mesh_animation/)，Daniel Vlasic, Ilya Baran, Wojciech Matusik, Jovan Popović，[*Articulated Mesh Animation from Multi-View Silhouettes*](https://people.csail.mit.edu/drdaniel/research/vlasic-2008-ama.pdf)，ACM TOG 27(3), 2008。

上游作者未為本工具或量測精度背書。

## 上游原始權重檔的 SHA-256

| 檔案 | SHA-256 |
| --- | --- |
| `models/pretrained/v4_0/gnm_body.npz` | `262c7a3ff1a3b28926b3b251324a58c465eace7a8d1950c9da28f41db3556353` |
| `models/pretrained/ppmattingv2-human-512.onnx` | `dd92d01d9696352ad5036f7f9a4c8515cb7de552f2580e29b3556cf5b9f04cc5` |
