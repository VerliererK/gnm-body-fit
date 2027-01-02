# GNM Body Fit

**[Open the PWA](https://verliererk.github.io/gnm-body-fit/?lang=en)** · [User guide](docs/guide.md) · [繁體中文](README.zh-TW.md)

Turn two full-body photos and your height into a **3D model and 19 estimated measurements**. Photos stay on your device. Download the offline assets once to use the app without a connection.

[![Voice-guided side pose, the BodyM 3D model and the same waist measurement on both silhouettes](docs/pwa-en.png)](docs/pwa-en.png)

## Quick start

1. **Try the demo.** Select **Explore all 19 measurements** to rotate the example and compare silhouettes. No camera needed.
2. **Measure yourself.** Choose **Create my 3D model**. Enter barefoot height, then take or select a front and a 90° side photo. Weight is optional.
3. **Check and export.** Review the masks, build the model and open **Share & Export**. Save your model, measurements or PNG card before reloading.

**Accuracy.** With height and weight, mean absolute error across chest, reference waist and hips was **2.34 cm** on BodyM Test-B silhouettes. Phone photos can differ. Check important measurements with a tape.

**Non-commercial research only.** Use adult photos with permission. The calibration uses [BodyM](https://registry.opendata.aws/bodym/) under [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/).

[Photo tips](docs/guide.md#taking-the-photos) · [Offline setup](docs/guide.md#offline-use) · [Python studio](docs/guide.md#python-studio) · [CLI](docs/guide.md#command-line) · [Validation](docs/guide.md#accuracy-and-validation) · [Build](docs/browser.md) · [Notices](models/licenses/NOTICE.md)
