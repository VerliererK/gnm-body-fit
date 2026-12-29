# GNM Body Fit

**[Open the browser app](https://verliererk.github.io/gnm-body-fit/?lang=en)** · [Quick start](#quick-start) · [Python studio](#python-studio) · [繁體中文](README.zh-TW.md)

Build a personal 3D body model from **height, a front photo and a 90° side photo**. Weight is optional. The app runs locally and fits Google GNM Body V4 to the visible outline of close-fitting clothing. It prioritizes chest, waist and hip circumferences and also estimates limb dimensions and body proportions.

The result is a static A-pose mesh with a generic head and a plain surface. The fit follows the clothing outline without inferring details underneath.

Open the browser app on a phone or computer to take photos, choose images or try a public example. Background removal, silhouette checks, 3D fitting and measurements all run on your device.

> **Non-commercial research only.** The bundled calibration models use [BodyM](https://registry.opendata.aws/bodym/) under [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). Use adult photos with permission. Check important measurements with a tape at the same height.

## Quick start

1. Open the [English app](https://verliererk.github.io/gnm-body-fit/?lang=en). Select **Try a sample** to fit the public BodyM silhouettes. Use the adjacent arrow to try background removal on COMFI photos.
2. For your own photos, enter barefoot height in cm. Weight in kg is optional. Open the [photo guide](https://verliererk.github.io/gnm-body-fit/?lang=en#guide) and set the phone level at waist height about 3–4 m away.
3. For a hands-free session, choose **Take both** → **Open camera** → **Start pair**. Face the camera and turn 90° in place after two quick beeps. You can also take individual shots or choose existing images. Select **Inspect** to check the photos before accepting. Then review both masks against the originals.
4. Select **Build 3D model**. Under **Show on model**, choose **Height** or **Arm length** and follow the dashed lines to the measurement points. Open **Outlines** to zoom in, compare the original photos or **Move the tape** to a different height. Download GLB, OBJ, CSV or JSON before clearing the session.

First use downloads about 106 MB for photos or 56 MB for binary or transparent inputs. Live tips use about 21 MB on first use, sharing about 15 MB with photo processing. **Offline access** lets you download all public assets (about 114 MB) over Wi-Fi. Large files download in parts of up to 7 MiB. You can pause and resume, and updates reuse verified parts that have not changed. Wait for confirmation before disconnecting. The browser may evict caches under storage pressure or when clearing site data. When an update is available, save the results you want to keep, close all GNM Body Fit tabs and reopen the site.

GitHub Pages serves static files. The app keeps your photos, inputs and model in this tab without uploading or caching them. Reloading loses the session. Keep any downloads private.

Camera capture and background removal need a recent browser with WebAssembly SIMD. Without SIMD you can still fit black-and-white silhouettes, transparent cutouts and the BodyM example. Try JPEG or PNG if your browser cannot open HEIC.

![The local Python studio showing two COMFI photos, a fitted mesh and measurement lines](docs/real-en.png)

*The [COMFI demo](examples/comfi/sample.json) uses two public frames with additional face blur. Its near-side view comes from a walking sequence. The reference values cover four limb segments.*

## Features

- Choose **Check pose** to compare a silhouette with an illustrated pose. Focus on arms and waist, torso or feet. Follow the links on capture warnings to review the pose or camera setup.
- Review the front and side masks against the originals. Pinch to zoom up to 8× and brush along visible edges. Undo, redo or restore the original mask.
- Select any of the **19 measurements** to see its location. The viewer shows 11 circumferences and eight lengths and heights. Height appears beside the body. Arm length follows the left shoulder, elbow and wrist. The readings stay the same as you rotate or zoom.
- Move a horizontal tape up the torso to see how circumference, width and depth change with height.
- Export GLB or OBJ and download CSV or JSON measurements. The Python studio also offers a full ZIP and a standalone offline viewer.

| Photo overlay | Horizontal tape |
| --- | --- |
| ![The projected torso outline and waist tape on the COMFI photos](docs/overlay-en.png) | ![The same waist level on the 3D model with a cross-section and tape controls](docs/tape-en.png) |

The green outline shows how the model fits each photo. The orange line marks the reference waist. At that same height, **105.9 cm** above the floor, the model estimates a circumference of **78.3 cm**. COMFI provides no measured waist for comparison.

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

### Standalone demo

After setup, run `.venv/bin/python scripts/gnm_demo.py` and open `outputs/samples/demo/index.html` in a browser. This bilingual file contains a precomputed model from one public BodyM example. You can rotate the model, inspect the measurements and move the tape offline. Use the browser app or local studio to fit your own photos.

## Taking the photos

Before your first session, open the [photo guide](https://verliererk.github.io/gnm-body-fit/?lang=en#guide) and select **12 s demo**. Follow the footprints to rehearse the turn. The guide starts muted. Select **Sound** to hear the countdown, turn and finish signals. If the device supports capture and you have no photos selected, choose **Set up pair** at the end. Camera access starts only after you select **Open camera**. You can also select **Take both** → **Practice for 12 s · Camera off**. Both versions let you pause, resume or replay without camera access or a model download.

For help with the angle, open **Line up a 90° turn**. Use tile seams or flat tape to mark a cross between your feet. Aim one line at the camera. After turning, point your toes along the other line and look straight ahead at a spot at eye level.

With **Take both**, mark your spot on the floor and keep the phone in one place. Turn in place after two quick beeps or when you see **Turn 90°**. One long beep means both photos are ready. If a local voice is available, select **Add on-device voice guidance**. A helper can also take individual shots.

- **Steady** is the default. Each pose starts its own three-second countdown once you are steady. The app can guide you back to your spot if you move too far while turning.
- If the camera has trouble recognising your pose, choose **Timer**. Select **Start timer** to take the front photo in 10 seconds and the side photo 8 seconds later. Check your position and margins first. This mode skips pose checks and auto-cropping.

Before accepting, select **Inspect** on either photo. Check the space above your head, gaps at your waist, shoulder and hip rotation, and heel alignment. Pinch and drag to look closer, or retake just that photo. The back arrow returns to the review with your original shots. Closing the review discards the pair.

If you see **Add light**, **Avoid glare** or **Check lens**, check for obstructions and adjust the lighting or background. **Steady** checks your pose again when the image clears. With **Timer**, the review screen identifies which view to retake.

If you look small at your mark, face the camera and stand still in the centre. **Steady** can crop both shots by the same amount. Cropping cannot add detail or correct perspective. Check that your head, hands and feet are clear and fully visible. To keep the full frame, uncheck **Auto-crop the centre if you look small** before opening the camera.

**Live tips** marks visible joints and the frame on your device. Amber highlights show where to adjust first. In the front view, follow any yellow arrows beside your wrists or ankles with a small movement, then hold still. With **Steady**, holding the pose for about a second starts a three-second countdown. Moving or stepping out of the frame can restart the wait. Turn on **Beep** to keep looking ahead in the side view. Check the final pose yourself, as joint estimates cannot confirm exact angles. You can retake the photo or use a regular timer.

- Wear close-fitting clothes, remove shoes and tie back long hair. Stand naturally and breathe normally.
- Keep the camera level at waist height, about 3–4 m away. On supported phones, tap **Level** to check tilt before shooting. Use the standard lens, even lighting and a contrasting background. Leave space above the head and below both feet.
- **Front** — square your shoulders and hips to the camera. Place your feet side by side, hip-width apart. Hold arms about 25–35° away from your sides so the waist stays visible.
- **Side** — turn shoulders and hips together by 90° in either direction. Align your feet and relax your arms. Retake the shot if the torso twists or the outline is obscured.

The Python studio accepts JPEG, HEIC/HEIF, PNG, WebP and AVIF. Browser image support varies by device. Both accept transparent images and binary silhouettes.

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

1. **Extract silhouettes.** [PP-MattingV2](scripts/gnm_photos.py) separates the person from the background. Binary masks and transparent images skip this step.
2. **Estimate dimensions.** The app samples each silhouette at 200 heights. A [regression model](scripts/gnm_predict.py) trained on BodyM silhouettes and simulated bodies estimates target measurements using height and, when available, weight.
3. **Fit the mesh.** A [Gauss–Newton solver](scripts/gnm_solver.py) adjusts GNM body shape and skeletal proportions to match both projected outlines and the target dimensions. The pose stays fixed.
4. **Measure the result.** The app computes circumferences on the final mesh. For the torso, it wraps a convex hull around each horizontal section, excluding the arms, to approximate a taut tape. See the [measurement definitions](models/README.md) (Traditional Chinese).

## Accuracy and validation

On **BodyM Test-B**, adding weight reduced mean absolute error (MAE) from **3.16 to 2.34 cm**. The share of captures with all three measurements within ±3 cm rose from **36.2% to 48.1%**.

| BodyM split | People | Image pairs | Inputs alongside both silhouettes | MAE | All three within ±3 cm |
| --- | ---: | ---: | --- | ---: | ---: |
| Test-A | 87 | 1,684 | Height | 2.12 cm | 50.7% |
| Test-A | 87 | 1,684 | Height + weight | 1.47 cm | 72.7% |
| Test-B | 400 | 1,160 | Height | 3.16 cm | 36.2% |
| Test-B | 400 | 1,160 | Height + weight | 2.34 cm | 48.1% |

MAE averages the absolute errors for chest, reference waist and hips. A capture passes the ±3 cm threshold only if **each** error is at most 3 cm. Both metrics average repeated captures per person first, giving everyone equal weight.

[BodyM](https://adversarialbodysim.github.io/) supplies silhouettes from controlled lab photos (Test-A) and more varied camera angles and lighting (Test-B). Both splits bypass automatic segmentation. The [reference measurements](https://arxiv.org/abs/2210.05667) follow predefined vertex paths on 3D scans registered to SMPL and posed in a standard A-pose. These results do not establish how closely phone photos will match a tailor’s tape. See the [separate photo and tape evaluations](docs/validation.md#如何解讀).

## Sources of error and limitations

**Where the tape sits matters.** In a separate [NOMO](https://doi.org/10.5281/zenodo.3735905) analysis, we kept each fitted mesh fixed and measured again at the waist height recorded by the scanner. Waist MAE fell from 4.71 to 3.37 cm in the natural-waist group and from 2.38 to 1.64 cm in the maximum-waist group. This comparison used extra reference data unavailable during normal fitting.

| Source | Effect on the estimate |
| --- | --- |
| Measurement definition | The app reports a lower reference section (`waist`) and the narrowest section in a search region (`natural_waist`). BodyM does not publish individual waist heights or the exact vertex path. |
| Posture | The fixed A-pose cannot reproduce individual pelvic tilt or spinal curvature. The fit may attribute posture differences to body shape. |
| Camera and silhouette | Camera tilt, a partial turn, loose fabric or an arm covering the waist can change the apparent torso width or depth. |
| Two-view geometry | Different cross-sections can share the same width and depth. GNM limits the possible shapes to those its model can represent. |

## Development and attribution

See [building and testing the browser app](docs/browser.md) and [WASM parity](wasm/README.md) for instructions. Numerical differences between the implementations are separate from errors against real measurements.

```bash
PYTHONPATH=scripts .venv/bin/python -m unittest discover -s tests -v
```

The repository includes [example inputs](examples/), [tests](tests/) and [research scripts](scripts/). Generated reports, personal exports, full datasets and upstream model downloads stay local. Tests that compare against optional research reports skip when those files are absent. See [validation and reproduction](docs/validation.md) for evaluation commands.

[Third-party notices](models/licenses/NOTICE.md) cover Google GNM, PP-MattingV2, Amazon Science BodyM, COMFI and HSRD-100. The upstream model licenses and the terms for the bundled research assets apply separately.
