# GNM Body Fit

Turn two full-body photos and your height into a **3D body model and 19 estimated measurements** on your phone or computer.

**[Open the PWA](https://verliererk.github.io/gnm-body-fit/?lang=en)** · [User guide](docs/guide.md) · [繁體中文](README.zh-TW.md)

[![Voice-guided side pose, the BodyM 3D model and the same waist measurement on both silhouettes](docs/pwa-en.png)](docs/pwa-en.png)

## Highlights

- 🔒 **On-device processing** keeps your photos and body measurements in the current tab.
- 📴 **Offline mode** lets you capture photos and build models after a one-time asset download.
- 📏 **19 measurements** include chest, reference waist, hips and limb lengths. Move the tape to explore other torso heights.
- 🧍 **Google GNM Body V4** fits a 3D mesh to your front and side silhouettes.
- ⚡ **Rust and WebAssembly** run the fitting algorithm in your browser.
- 📦 **Exports** include GLB and OBJ models, CSV and JSON measurements, and a PNG card with optional numbers.

## Quick start

1. **Try the demo.** Select **Explore all 19 measurements** to rotate the example and compare silhouettes. No camera needed.
2. **Measure yourself.** Choose **Create my 3D model**. Enter barefoot height, then take or select a front and a 90° side photo. Weight is optional.
3. **Check and export.** Review the masks, build the model and open **Share & Export**. Save your files before reloading.

[Photo tips](docs/guide.md#taking-the-photos) · [Offline setup](docs/guide.md#offline-use)

## Accuracy

On **BodyM Test-B**, adding weight reduced mean absolute error (MAE) across chest, reference waist and hips by **about 26%**.

| Inputs with both silhouettes | MAE | All three within ±3 cm |
| --- | ---: | ---: |
| Height | 3.16 cm | 36.2% |
| Height + weight | **2.34 cm** | **48.1%** |

The test used **1,160 silhouette pairs from 400 people**. We averaged repeated captures for each person first, giving everyone equal weight. A capture meets the ±3 cm threshold only if all three measurements do.

The benchmark used supplied silhouettes and skipped automatic background removal. Clothing, pose and camera angle can affect phone results. Check important measurements with a tape.

[Full results and limitations](docs/guide.md#accuracy-and-validation) · [Photo and tape evaluations](docs/validation.md#如何解讀)

## How it works

```mermaid
flowchart LR
    A["Front and side<br/>photos"] --> B["PP-MattingV2<br/>silhouettes"]
    B --> C["Estimate<br/>dimensions"]
    H["Height and<br/>optional weight"] --> C
    C --> D["Fit GNM<br/>mesh"]
    D --> E["3D model and<br/>19 measurements"]
```

[How the fit works](docs/guide.md#how-it-works) · [Python studio](docs/guide.md#python-studio) · [CLI](docs/guide.md#command-line) · [Build the PWA](docs/browser.md) · [WASM parity](wasm/README.md)

## License and privacy

**Non-commercial research only.** The calibration uses [BodyM](https://registry.opendata.aws/bodym/) under [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). Use adult photos with permission and keep exports private. See [third-party notices](models/licenses/NOTICE.md).
