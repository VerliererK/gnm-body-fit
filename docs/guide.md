# GNM Body Fit user and research guide

[Open the PWA](https://verliererk.github.io/gnm-body-fit/?lang=en) · [Overview](../README.md) · [繁體中文](guide.zh-TW.md)

[Taking the photos](#taking-the-photos) · [Offline use](#offline-use) · [Python studio](#python-studio) · [Command line](#command-line) · [How it works](#how-it-works) · [Accuracy](#accuracy-and-validation)

## Taking the photos

Wear close-fitting clothing, remove shoes and tie up long hair. Set the phone level at waist height, about 3–4 m away. Use even lighting and a contrasting background. Leave space around your head, hands and feet.

1. Choose **Create my 3D model**. Enter barefoot height in cm and optionally weight in kg. Select **Next**.
2. Choose **Take photos solo** to rehearse with the 12-second voice demo. Camera access starts when you choose **Ready — open camera**. For existing photos or help from a friend, choose **Choose from album or shoot one by one**.
3. Select **Start timed pair**. You have 10 seconds to face the camera, feet hip-width apart, arms slightly out so both sides of the waist are visible. Wait for the front shutter before turning.
4. You have 8 seconds for the side view. Turn shoulders and hips together by 90° in place. Align your feet, relax your arms and look ahead. If you used **Take photo now** for the front, the side timer continues from there. Cancel the countdown before switching cameras.
5. Check the view order and silhouettes. Use **Refine mask** to zoom with the + and − buttons, pan, restore or erase pixels, then select **Apply mask**. Retake cropped photos. Select **Build 3D model** when ready.

Select a measurement and switch between **3D Model** and **Overlay** to check its location. Use **Free tape** to measure the torso at another height. The mesh has a fixed A-pose and a generic head. Its shape follows the visible clothing outline.

**Share & Export** offers GLB, OBJ, CSV, JSON and a PNG card with an option to hide numbers. Supported browsers can share files directly. Keep exports private.

## Offline use

The homepage includes a precomputed BodyM example. To process photos offline, open **Offline** over Wi-Fi and choose **Download offline assets** (about 114 MB). Wait for verification. Downloads reuse verified parts. Your browser may evict cached files under storage pressure.

On iPhone, choose **Add to Home Screen** in Safari’s Share menu. On Android, use the browser’s install command. Check offline readiness again from the installed app. Camera capture and background removal require WebAssembly SIMD. If your browser cannot open HEIC, try JPEG or PNG.

The PWA keeps inputs and results in this tab. Height and weight you entered stay available when you return to the start screen. Before switching users, save any exports and clear the session from **Offline**. Reloading ends the session.

## Python studio

Use Python 3.12, [uv](https://docs.astral.sh/uv/), Git and a browser. Run these commands from the project root in a POSIX shell.

```bash
uv sync --locked
.venv/bin/python scripts/gnm_web.py --prepare
.venv/bin/python scripts/gnm_web.py
```

The first setup needs internet access. The preparation step downloads and verifies GNM Body V4 and PP-MattingV2 (about 115 MB total) if missing. Once cached, inference works offline on CPU.

1. Open the studio in [English](http://127.0.0.1:8765/?lang=en) or [Traditional Chinese](http://127.0.0.1:8765/). Switch languages at the top right without losing your fit. Try **Photos**, **Silhouettes** or **Scan**.
2. Select **Clear** to remove the sample. Enter barefoot height in cm and, if known, recent weight in kg. Select the front and side photos. Use **Edit mask** to check the silhouettes against the originals.
3. Select **Build 3D model**. Rotate the model, inspect the **Overlay**, or use **Horizontal tape** to measure the torso at a chosen height.
4. Download the GLB or select **Full ZIP** and open `viewer.html` after extraction. The personal offline viewer uses Traditional Chinese. Stop the server with `Ctrl+C`.

The server listens on loopback and processes uploads in memory. Downloads and CLI outputs contain sensitive body data. Keep them private and store your photos outside the repository.

![The local Python studio showing two COMFI photos, a fitted mesh and measurement lines](real-en.png)

*The [COMFI demo](../examples/comfi/sample.json) uses two public frames with additional face blur. Its near-side view comes from a walking sequence. The reference values cover four limb segments.*

| Photo overlay | Horizontal tape |
| --- | --- |
| ![The projected torso outline and waist tape on the COMFI photos](overlay-en.png) | ![The same waist level on the 3D model with a cross-section and tape controls](tape-en.png) |

The green outline shows how the model fits each photo. The orange line marks the reference waist. At that same height, **105.9 cm** above the floor, the model estimates a circumference of **78.3 cm**. COMFI provides no measured waist for comparison.

### Standalone demo

After setup, run `.venv/bin/python scripts/gnm_demo.py` and open `outputs/samples/demo/index.html` in a browser. This bilingual file contains a precomputed model from one public BodyM example. You can rotate the model, inspect the measurements and move the tape offline. Use the browser app or local studio to fit your own photos.

## Command line

```bash
.venv/bin/python scripts/gnm_photo_fit.py \
  --front examples/bodym/front.png --side examples/bodym/side.png \
  --height-cm 174 --weight-kg 56.7 --name bodym_demo
```

Replace the paths and values with your own. Omit `--weight-kg` to use height alone. Omit `--name` for a timestamped directory. An existing name is never overwritten. Run with `--help` for options including mask input, perspective correction and side contour refinement.

The example writes ten files to `outputs/fit/bodym_demo/`.

| Files | Contents |
| --- | --- |
| `model.glb`, `model.obj`, `viewer.html` | Mesh in meters, Y up, and a standalone interactive viewer |
| `measurements.csv`, `measurements.json` | 19 dimensions in cm, including 11 circumferences. JSON also includes diagnostics |
| `sections.json`, `torso.csv`, `torso.json` | 11 circumference paths and torso slices at 0.5 cm intervals |
| `overlay.png`, `parameters.npz` | Silhouette comparison and parameters for reconstructing the mesh |

## How it works

1. **Extract silhouettes.** [PP-MattingV2](../scripts/gnm_photos.py) separates the person from the background. Binary masks and transparent images skip this step.
2. **Estimate dimensions.** The app samples each silhouette at 200 heights. A [regression model](../scripts/gnm_predict.py) trained on BodyM silhouettes and simulated bodies estimates target measurements using height and, when available, weight.
3. **Fit the mesh.** A [Gauss–Newton solver](../scripts/gnm_solver.py) adjusts GNM body shape and skeletal proportions to match both projected outlines and the target dimensions. The pose stays fixed.
4. **Measure the result.** The app computes circumferences on the final mesh. For the torso, it wraps a convex hull around each horizontal section, excluding the arms, to approximate a taut tape. See the [measurement definitions](../models/README.md) (Traditional Chinese).

## Accuracy and validation

On **BodyM Test-B**, adding weight reduced mean absolute error (MAE) from **3.16 to 2.34 cm**. The share of captures with all three measurements within ±3 cm rose from **36.2% to 48.1%**.

| BodyM split | People | Image pairs | Inputs alongside both silhouettes | MAE | All three within ±3 cm |
| --- | ---: | ---: | --- | ---: | ---: |
| Test-A | 87 | 1,684 | Height | 2.12 cm | 50.7% |
| Test-A | 87 | 1,684 | Height + weight | 1.47 cm | 72.7% |
| Test-B | 400 | 1,160 | Height | 3.16 cm | 36.2% |
| Test-B | 400 | 1,160 | Height + weight | 2.34 cm | 48.1% |

MAE averages the absolute errors for chest, reference waist and hips. A capture passes the ±3 cm threshold only if **each** error is at most 3 cm. Both metrics average repeated captures per person first, giving everyone equal weight.

[BodyM](https://adversarialbodysim.github.io/) supplies silhouettes from controlled lab photos (Test-A) and more varied camera angles and lighting (Test-B). Both splits bypass automatic segmentation. The [reference measurements](https://arxiv.org/abs/2210.05667) follow predefined vertex paths on 3D scans registered to SMPL and posed in a standard A-pose. These results do not establish how closely phone photos will match a tailor’s tape. See the [separate photo and tape evaluations](validation.md#如何解讀).

## Sources of error and limitations

**Where the tape sits matters.** In a separate [NOMO](https://doi.org/10.5281/zenodo.3735905) analysis, we kept each fitted mesh fixed and measured again at the waist height recorded by the scanner. Waist MAE fell from 4.71 to 3.37 cm in the natural-waist group and from 2.38 to 1.64 cm in the maximum-waist group. This comparison used extra reference data unavailable during normal fitting.

| Source | Effect on the estimate |
| --- | --- |
| Measurement definition | The app reports a lower reference section (`waist`) and the narrowest section in a search region (`natural_waist`). BodyM does not publish individual waist heights or the exact vertex path. |
| Posture | The fixed A-pose cannot reproduce individual pelvic tilt or spinal curvature. The fit may attribute posture differences to body shape. |
| Camera and silhouette | Camera tilt, a partial turn, loose fabric or an arm covering the waist can change the apparent torso width or depth. |
| Two-view geometry | Different cross-sections can share the same width and depth. GNM limits the possible shapes to those its model can represent. |

## Development and attribution

See [building and testing the browser app](browser.md) and [WASM parity](../wasm/README.md) for instructions. Numerical differences between the implementations are separate from errors against real measurements.

```bash
PYTHONPATH=scripts .venv/bin/python -m unittest discover -s tests -v
```

The repository includes [example inputs](../examples/), [tests](../tests/) and [research scripts](../scripts/). Generated reports, personal exports, full datasets and upstream model downloads stay local. Tests that compare against optional research reports skip when those files are absent. See [validation and reproduction](validation.md) for evaluation commands.

[Third-party notices](../models/licenses/NOTICE.md) cover Google GNM, PP-MattingV2, Amazon Science BodyM, COMFI and HSRD-100. The upstream model licenses and the terms for the bundled research assets apply separately.
