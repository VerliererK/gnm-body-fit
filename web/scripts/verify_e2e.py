"""End-to-end Chromium verification for GNM Body Fit PWA.

Covers:
1. Full offline shell + SHA-256 model readiness, followed by isolated shell-only
   missing file (engine/fit.mjs deleted + 503) -> NOT ready -> restored 200 -> ready again.
2. Real two-build SW-only update safety (Round 3 P1):
   - Runs an actual second Vite build with ONLY web/public/sw.js changed (all other
     shell files identical), verifies BUILD_REVISION changed, serves 503 during SW-only
     update install, clears HTTP cache via CDP, goes offline, closes tab, opens fresh tab,
     and verifies V1 still boots AND completes an offline 19-dim BodyM solve cleanly.
3. Wrong-revision HTML rejection during ENSURE_SHELL repair & V1 -> V2 recovery (Round 3 P2-1):
   - Deletes index.html from V1's shell cache, switches server to V2 (renamed entry JS
     returning 503 so V2 SW fails install), clicks Download/Repair while V1 SW is active.
   - Asserts V1 SW rejects V2's HTML via SHA-256 digest mismatch and does NOT report ready.
   - Restores V2 entry JS to 200, completes V2 update, clears HTTP cache via CDP, goes
     offline, closes tab, opens fresh tab -> V2 boots cleanly offline with 0 failed requests.
4. Offline media: voice MP3 (200) and rehearsal MP4 Range (206 Partial Content).
5. Strict 19-measurement numerical parity against Python (scripts/gnm_wasm_parity.py
   tolerances: <= 0.1 cm for chest/waist/hip, <= 0.2 cm for all other 16 dimensions)
   for BOTH BodyM (174 cm / 56.7 kg) and COMFI (177 cm / 62 kg), with 0 missing keys.
6. COMFI 'shape' warning visibility and 3D <-> Overlay Free Horizontal Tape sync.
"""

import hashlib
import http.server
import json
import mimetypes
import os
import re
import shutil
import socketserver
import subprocess
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

REPO = Path(__file__).resolve().parents[2]
WEB = REPO / "web"
DIST = WEB / "dist"
VENV_PYTHON = REPO / ".venv" / "bin" / "python"

# Matches scripts/gnm_wasm_parity.py L17-19
PRIMARY = ("chest", "waist", "hip")
PRIMARY_CM = 0.1
OTHER_CM = 0.2


class RangeHandler(http.server.BaseHTTPRequestHandler):
    root: Path = DIST
    fail_path: str | None = None

    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        path_only = self.path.split("?", 1)[0]
        if self.fail_path and path_only == self.fail_path:
            self.send_response(503)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        rel = "index.html" if path_only == "/" else path_only.lstrip("/")
        root_dir = self.root.resolve()
        fp = (root_dir / rel).resolve()
        if not str(fp).startswith(str(root_dir)) or not fp.is_file():
            self.send_response(404)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        data = fp.read_bytes()
        ctype, _ = mimetypes.guess_type(fp.name)
        if fp.suffix == ".mjs":
            ctype = "application/javascript; charset=utf-8"
        elif fp.suffix == ".wasm":
            ctype = "application/wasm"
        elif fp.suffix == ".webmanifest":
            ctype = "application/manifest+json; charset=utf-8"
        ctype = ctype or "application/octet-stream"

        rng = self.headers.get("Range")
        if rng:
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m:
                start = int(m.group(1)) if m.group(1) else 0
                end = min(int(m.group(2)), len(data) - 1) if m.group(2) else len(data) - 1
                chunk = data[start : end + 1]
                self.send_response(206)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
                self.send_header("Content-Length", str(len(chunk)))
                self.end_headers()
                self.wfile.write(chunk)
                return

        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def start_server():
    httpd = socketserver.TCPServer(("127.0.0.1", 0), RangeHandler)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    return httpd, port


def compute_python_references() -> dict:
    """Compute exact 19-measurement Python references for BodyM and COMFI via .venv."""
    assert VENV_PYTHON.is_file(), f"Missing repo virtualenv at {VENV_PYTHON}"
    code = r"""
import json
from pathlib import Path
from gnm_photos import read_view
from gnm_pipeline import reconstruct

out = {}
for name in ("bodym", "comfi"):
    d = Path("examples") / name
    info = json.loads((d / "sample.json").read_text())
    views = [read_view(d / "front.png"), read_view(d / "side.png")]
    res = reconstruct(*views, info["height_cm"], info["weight_kg"])
    out[name] = {
        "height_cm": float(info["height_cm"]),
        "weight_kg": float(info["weight_kg"]),
        "measurements_cm": {k: float(v) * 100.0 for k, v in res.fit.measurements.items()},
    }
print(json.dumps(out))
"""
    env = dict(os.environ, PYTHONPATH=str(REPO / "scripts"))
    proc = subprocess.run(
        [str(VENV_PYTHON), "-c", code],
        cwd=str(REPO),
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    refs = json.loads(proc.stdout)
    for name in ("bodym", "comfi"):
        assert len(refs[name]["measurements_cm"]) == 19, f"Expected 19 Python dims for {name}"
    return refs


def assert_19_dim_parity(label: str, exported: dict, ref: dict) -> dict:
    """Assert exact 19-key presence and project parity tolerances (0.1 cm primary / 0.2 cm other)."""
    assert exported["inputs"]["height_cm"] == ref["height_cm"], (
        f"{label}: height mismatch {exported['inputs']['height_cm']} != {ref['height_cm']}"
    )
    assert exported["inputs"]["weight_kg"] == ref["weight_kg"], (
        f"{label}: weight mismatch {exported['inputs']['weight_kg']} != {ref['weight_kg']}"
    )
    actual = exported["measurements_cm"]
    expected = ref["measurements_cm"]
    missing = sorted(set(expected.keys()) - set(actual.keys()))
    extra = sorted(set(actual.keys()) - set(expected.keys()))
    assert not missing and not extra, f"{label}: key mismatch missing={missing}, extra={extra}"
    assert len(actual) == 19, f"{label}: expected 19 dims, got {len(actual)}"

    max_primary = (-1.0, "")
    max_other = (-1.0, "")
    failures = []
    for k, exp_v in expected.items():
        act_v = float(actual[k])
        err = abs(act_v - exp_v)
        limit = PRIMARY_CM if k in PRIMARY else OTHER_CM
        if k in PRIMARY and err > max_primary[0]:
            max_primary = (err, k)
        if k not in PRIMARY and err > max_other[0]:
            max_other = (err, k)
        if err > limit:
            failures.append(f"{k}: pwa={act_v:.4f} py={exp_v:.4f} diff={err:.4f} > {limit}")
    assert not failures, f"{label} parity failure(s):\n  " + "\n  ".join(failures)
    overall = max_primary if max_primary[0] >= max_other[0] else max_other
    print(
        f"[PARITY PASS] {label}: 19/19 dims present, 0 missing | "
        f"primary max={max_primary[0]:.4f} cm ({max_primary[1]}, tol {PRIMARY_CM}) | "
        f"other max={max_other[0]:.4f} cm ({max_other[1]}, tol {OTHER_CM}) | "
        f"overall max={overall[0]:.4f} cm ({overall[1]})"
    )
    return {
        "primary_max_cm": max_primary[0],
        "primary_max_key": max_primary[1],
        "other_max_cm": max_other[0],
        "other_max_key": max_other[1],
        "overall_max_cm": overall[0],
        "overall_max_key": overall[1],
    }


def build_real_sw_only_update(v1_manifest: dict, out_dir: Path) -> str:
    """Run an actual Vite build with ONLY web/public/sw.js changed, restoring sw.js immediately."""
    sw_src_path = WEB / "public" / "sw.js"
    original_bytes = sw_src_path.read_bytes()
    try:
        sw_src_path.write_bytes(original_bytes + b"\n// sw-only-update-e2e-probe\n")
        subprocess.run(
            ["npx", "vite", "build", "--outDir", str(out_dir)],
            cwd=str(WEB),
            capture_output=True,
            text=True,
            check=True,
        )
    finally:
        sw_src_path.write_bytes(original_bytes)

    sw_only_manifest = json.loads((out_dir / "shell-manifest.json").read_text())
    assert sw_only_manifest["files"] == v1_manifest["files"], "SW-only build changed shell file list!"
    assert sw_only_manifest["hashes"] == v1_manifest["hashes"], "SW-only build changed non-SW shell asset hashes!"
    assert sw_only_manifest["revision"] != v1_manifest["revision"], (
        "SW-only build MUST produce a distinct BUILD_REVISION!"
    )
    return sw_only_manifest["revision"]


def build_synthetic_v2(v1_dir: Path, v2_dir: Path) -> tuple[str, str, str]:
    """Copy V1 dist to V2 with a renamed entry JS bundle, recomputed SHA-256 hashes, and new SW revision."""
    shutil.copytree(v1_dir, v2_dir)
    manifest = json.loads((v2_dir / "shell-manifest.json").read_text())
    v1_entry = next(f for f in manifest["files"] if re.match(r"^\./assets/index-[^/]+\.js$", f))
    v2_entry = "./assets/index-v2test.js"
    v2_rev = "v2testrev00000001"

    old_js = v2_dir / v1_entry.lstrip("./")
    new_js = v2_dir / v2_entry.lstrip("./")
    old_js.rename(new_js)

    # Update index.html
    html_path = v2_dir / "index.html"
    html_text = html_path.read_text()
    assert v1_entry in html_text, f"Expected {v1_entry} in index.html"
    html_path.write_text(html_text.replace(v1_entry, v2_entry))

    # Recompute hashes for updated files
    hashes = dict(manifest["hashes"])
    js_hash = hashes.pop(v1_entry)
    hashes[v2_entry] = js_hash
    hashes["./index.html"] = hashlib.sha256(html_path.read_bytes()).hexdigest()

    # Update shell-manifest.json
    manifest["revision"] = v2_rev
    manifest["files"] = [v2_entry if f == v1_entry else f for f in manifest["files"]]
    manifest["hashes"] = hashes
    (v2_dir / "shell-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")

    # Update sw.js with new revision, renamed entry JS, and updated per-file SHA-256 hashes
    sw_path = v2_dir / "sw.js"
    sw_text = sw_path.read_text()
    sw_text = re.sub(
        r'const BUILD_REVISION = "[^"]+";',
        f'const BUILD_REVISION = "{v2_rev}";',
        sw_text,
        count=1,
    )
    sw_text = re.sub(
        r"const BUILD_SHELL_FILES = \[[^\n]+\];",
        f"const BUILD_SHELL_FILES = {json.dumps(manifest['files'])};",
        sw_text,
        count=1,
    )
    sw_text = re.sub(
        r"const BUILD_SHELL_HASHES = \{[^\n]+\};",
        f"const BUILD_SHELL_HASHES = {json.dumps(hashes)};",
        sw_text,
        count=1,
    )
    sw_path.write_text(sw_text)
    return v1_entry, v2_entry, v2_rev


def clear_http_cache(ctx, page):
    """Clear normal browser HTTP cache via CDP while preserving Cache Storage & Service Workers."""
    cdp = ctx.new_cdp_session(page)
    cdp.send("Network.enable")
    cdp.send("Network.clearBrowserCache")
    cdp.detach()


def inspect_sw_shell(page) -> dict:
    return page.evaluate(
        """async () => {
          const reg = await navigator.serviceWorker.getRegistration('./');
          const worker = reg && reg.active;
          if (!worker) return { error: 'no-active-worker' };
          return await new Promise((resolve) => {
            const ch = new MessageChannel();
            ch.port1.onmessage = (e) => resolve(e.data);
            worker.postMessage({ type: 'INSPECT_SHELL' }, [ch.port2]);
          });
        }"""
    )


def export_json(page) -> dict:
    page.get_by_role("button", name="分享 / 匯出").click()
    page.wait_for_timeout(400)
    with page.expect_download() as dl_info:
        page.get_by_role("button", name="JSON").click()
    data = json.loads(Path(dl_info.value.path()).read_text())
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    return data


def run_all():
    assert (DIST / "shell-manifest.json").exists(), "Build web/dist first"
    v1_manifest = json.loads((DIST / "shell-manifest.json").read_text())
    v1_rev = v1_manifest["revision"]
    assert "hashes" in v1_manifest and len(v1_manifest["hashes"]) == len(v1_manifest["files"])
    rehearsal_rel = next(f for f in v1_manifest["files"] if "rehearsal-" in f)
    print(f"[Manifest] V1 revision={v1_rev}, files={len(v1_manifest['files'])}, rehearsal={rehearsal_rel}")

    print("[Python] Computing 19-measurement references for BodyM & COMFI...")
    py_refs = compute_python_references()

    with tempfile.TemporaryDirectory(prefix="gnm-e2e-") as tmpdir:
        tmp = Path(tmpdir)
        sw_only_dir = tmp / "dist_sw_only"
        sw_only_rev = build_real_sw_only_update(v1_manifest, sw_only_dir)
        print(f"[Real SW-Only Build] V1 rev={v1_rev} -> SW-only rev={sw_only_rev} (all non-SW shell hashes identical)")

        v2_dir = tmp / "dist_v2"
        v1_entry, v2_entry, v2_rev = build_synthetic_v2(DIST, v2_dir)
        print(f"[Synthetic V2] v1_entry={v1_entry} -> v2_entry={v2_entry}, rev={v2_rev}")

        RangeHandler.root = DIST
        RangeHandler.fail_path = None
        httpd, port = start_server()
        base = f"http://127.0.0.1:{port}"
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(
                    executable_path="/usr/bin/google-chrome",
                    headless=True,
                    args=[
                        "--use-gl=angle",
                        "--use-angle=swiftshader-webgl",
                        "--enable-webgl",
                        "--ignore-gpu-blocklist",
                        "--no-sandbox",
                    ],
                )

                ctx = browser.new_context(
                    viewport={"width": 1280, "height": 800},
                    locale="zh-TW",
                    accept_downloads=True,
                )
                page = ctx.new_page()
                page.goto(f"{base}/?lang=zh-TW", wait_until="networkidle")
                page.wait_for_timeout(1500)

                # ---- TEST 1: Full V1 offline download -> Isolated shell-only missing file (503) -> Recovery (200) ----
                page.locator("button[aria-label='離線資產']").click()
                page.get_by_role("button", name="下載全部離線資產").click()
                page.wait_for_selector("text=所有公開模型已通過 SHA-256 驗證並快取於本機", timeout=120000)
                print("[PASS 1a] V1 full offline readiness achieved (shell + SHA-256 models)")
                page.keyboard.press("Escape")
                page.wait_for_timeout(300)

                # Delete ONLY ./engine/fit.mjs from the versioned shell cache (models remain 100% cached!)
                deleted = page.evaluate(
                    """async () => {
                      const keys = await caches.keys();
                      const shellKey = keys.find((k) => k.includes(':shell:'));
                      if (!shellKey) return false;
                      const cache = await caches.open(shellKey);
                      const target = new URL('./engine/fit.mjs', window.location.href).href;
                      return await cache.delete(target);
                    }"""
                )
                assert deleted is True, "Failed to delete ./engine/fit.mjs from shell cache"

                RangeHandler.fail_path = "/engine/fit.mjs"
                page.locator("button[aria-label='離線資產']").click()
                page.wait_for_selector("text=AI 模型已驗證完成，尚需補齊應用程式離線殼層檔案", timeout=15000)
                modal_text = page.locator("[role='dialog']").inner_text()
                assert "所有公開模型已通過 SHA-256 驗證並快取於本機" not in modal_text
                page.get_by_role("button", name="下載全部離線資產").click()
                page.wait_for_selector("text=下載中斷，請檢查網路後繼續", timeout=15000)
                assert "所有公開模型已通過 SHA-256 驗證並快取於本機" not in page.locator("[role='dialog']").inner_text()
                print("[PASS 1b] Isolated shell-only missing engine/fit.mjs (503) accurately reports NOT ready while models stay cached")

                RangeHandler.fail_path = None
                page.get_by_role("button", name="繼續下載").click()
                page.wait_for_selector("text=所有公開模型已通過 SHA-256 驗證並快取於本機", timeout=30000)
                print("[PASS 1c] Restoring engine/fit.mjs (200) and retrying restores full offline ready state")
                page.keyboard.press("Escape")
                page.wait_for_timeout(300)

                # ---- TEST 2 (Round 3 P1): Real two-build SW-only update failing with 503 preserves active V1 cache & offline modeling ----
                RangeHandler.root = sw_only_dir
                RangeHandler.fail_path = "/engine/fit.mjs"
                page.evaluate(
                    """async () => {
                      const reg = await navigator.serviceWorker.getRegistration('./');
                      if (reg) await reg.update().catch(() => {});
                    }"""
                )
                page.wait_for_timeout(1200)
                page.goto(f"{base}/?lang=zh-TW", wait_until="load")
                page.wait_for_timeout(1200)

                sw_after_sw_only_fail = inspect_sw_shell(page)
                caches_after_sw_only_fail = page.evaluate("() => caches.keys()")
                assert sw_after_sw_only_fail.get("revision") == v1_rev and sw_after_sw_only_fail.get("ready") is True, (
                    sw_after_sw_only_fail
                )
                assert any(v1_rev in k for k in caches_after_sw_only_fail), (
                    f"Active V1 cache was deleted on SW-only failed update! {caches_after_sw_only_fail}"
                )
                assert not any(sw_only_rev in k for k in caches_after_sw_only_fail), (
                    f"Partial SW-only cache leaked: {caches_after_sw_only_fail}"
                )

                # Clear normal HTTP cache, go offline, close tab, open fresh tab -> V1 must boot AND complete offline modeling!
                clear_http_cache(ctx, page)
                ctx.set_offline(True)
                page.close()

                sw_v1_offline = ctx.new_page()
                failed_sw_v1 = []
                errs_sw_v1 = []
                sw_v1_offline.on("requestfailed", lambda r: failed_sw_v1.append(f"{r.url}: {r.failure}"))
                sw_v1_offline.on("pageerror", lambda e: errs_sw_v1.append(str(e)))
                sw_v1_offline.goto(f"{base}/?lang=zh-TW", wait_until="load")
                sw_v1_offline.wait_for_selector("canvas", timeout=15000)
                sw_v1_offline.wait_for_timeout(600)
                assert not failed_sw_v1, f"V1 offline after failed SW-only update had failed requests: {failed_sw_v1}"
                assert not errs_sw_v1, f"V1 offline after failed SW-only update had page errors: {errs_sw_v1}"
                # Verify offline modeling still works end-to-end on preserved V1
                sw_v1_offline.get_by_role("button", name="建立我的 3D 身形").click()
                sw_v1_offline.wait_for_timeout(300)
                sw_v1_offline.get_by_role("button", name="載入 BodyM 剪影").click()
                sw_v1_offline.wait_for_selector("button:has-text('修正剪影')", timeout=90000)
                sw_v1_offline.get_by_role("button", name="建立 3D 身形").click()
                sw_v1_offline.wait_for_selector("button:has-text('自由皮尺')", timeout=90000)
                exported_sw_v1_bodym = export_json(sw_v1_offline)
                assert_19_dim_parity("BodyM (V1 offline after SW-only 503)", exported_sw_v1_bodym, py_refs["bodym"])
                print("[PASS 2] Real two-build SW-only 503 failure preserved active V1 cache, offline boot, and full 19-dim BodyM modeling")

                # Return to home & back online for Test 3
                ctx.set_offline(False)
                sw_v1_offline.goto(f"{base}/?lang=zh-TW", wait_until="load")
                sw_v1_offline.wait_for_timeout(800)

                # ---- TEST 3 (Round 3 P2-1 + Round 2 P1): V1 missing index.html + V2 broken (503) -> ENSURE_SHELL MUST reject wrong-revision HTML -> Heal V2 -> V2 boots offline ----
                deleted_html = sw_v1_offline.evaluate(
                    """async () => {
                      const keys = await caches.keys();
                      const shellKey = keys.find((k) => k.includes(':shell:'));
                      if (!shellKey) return false;
                      const cache = await caches.open(shellKey);
                      const target = new URL('./index.html', window.location.href).href;
                      return await cache.delete(target);
                    }"""
                )
                assert deleted_html is True, "Failed to delete ./index.html from V1 shell cache"

                RangeHandler.root = v2_dir
                RangeHandler.fail_path = "/assets/index-v2test.js"
                sw_v1_offline.evaluate(
                    """async () => {
                      const reg = await navigator.serviceWorker.getRegistration('./');
                      if (reg) await reg.update().catch(() => {});
                    }"""
                )
                sw_v1_offline.wait_for_timeout(1200)

                # Open Offline Modal -> V1 SW detects missing index.html; clicking Download invokes ENSURE_SHELL
                # Server returns V2's index.html (HTTP 200) -> V1 SW MUST reject it via SHA-256 mismatch!
                sw_v1_offline.locator("button[aria-label='離線資產']").click()
                sw_v1_offline.wait_for_selector("text=AI 模型已驗證完成，尚需補齊應用程式離線殼層檔案", timeout=15000)
                sw_v1_offline.get_by_role("button", name="下載全部離線資產").click()
                sw_v1_offline.wait_for_selector("text=下載中斷，請檢查網路後繼續", timeout=15000)
                modal_mismatch = sw_v1_offline.locator("[role='dialog']").inner_text()
                assert "所有公開模型已通過 SHA-256 驗證並快取於本機" not in modal_mismatch, (
                    f"V1 MUST NOT report ready after fetching mismatched V2 HTML! Got: {modal_mismatch}"
                )
                sw_after_mismatch = inspect_sw_shell(sw_v1_offline)
                assert sw_after_mismatch.get("revision") == v1_rev and sw_after_mismatch.get("ready") is False, (
                    sw_after_mismatch
                )
                # Also verify V1's cache did NOT store V2's index.html
                cached_html_in_v1 = sw_v1_offline.evaluate(
                    """async (v1Rev) => {
                      const keys = await caches.keys();
                      const shellKey = keys.find((k) => k.endsWith(':shell:' + v1Rev));
                      if (!shellKey) return null;
                      const cache = await caches.open(shellKey);
                      const hit = await cache.match(new URL('./index.html', window.location.href).href);
                      return hit ? await hit.text() : null;
                    }""",
                    v1_rev,
                )
                assert cached_html_in_v1 is None, "V2 HTML was mistakenly cached into V1's shell cache!"
                print("[PASS 3a] ENSURE_SHELL rejected wrong-revision V2 HTML via SHA-256 digest mismatch and refused ready state")
                sw_v1_offline.keyboard.press("Escape")
                sw_v1_offline.wait_for_timeout(300)

                # Heal V2 (200), update SW -> wait for V2 activation -> clear HTTP cache -> offline cold-start V2!
                RangeHandler.fail_path = None
                sw_v1_offline.evaluate(
                    """async (targetRev) => {
                      const reg = await navigator.serviceWorker.getRegistration('./');
                      if (!reg) throw new Error('missing registration');
                      await reg.update();
                      const deadline = Date.now() + 20000;
                      while (Date.now() < deadline) {
                        const worker = reg.active;
                        if (worker) {
                          const info = await new Promise((resolve) => {
                            const ch = new MessageChannel();
                            ch.port1.onmessage = (e) => resolve(e.data);
                            worker.postMessage({ type: 'INSPECT_SHELL' }, [ch.port2]);
                          });
                          if (info && info.revision === targetRev && info.ready) return info;
                        }
                        await new Promise((r) => setTimeout(r, 200));
                      }
                      throw new Error('Timed out waiting for V2 SW activation');
                    }""",
                    v2_rev,
                )

                clear_http_cache(ctx, sw_v1_offline)
                ctx.set_offline(True)
                sw_v1_offline.close()

                cold = ctx.new_page()
                failed_v2 = []
                errs_v2 = []
                cold.on("requestfailed", lambda r: failed_v2.append(f"{r.url}: {r.failure}"))
                cold.on("pageerror", lambda e: errs_v2.append(str(e)))
                cold.goto(f"{base}/?lang=zh-TW", wait_until="load")
                cold.wait_for_selector("canvas", timeout=15000)
                cold.wait_for_timeout(1000)
                v2_script_src = cold.locator('script[type="module"]').first.get_attribute("src")
                caches_after_v2 = cold.evaluate("() => caches.keys()")
                assert not failed_v2, f"V2 offline cold-start had failed requests: {failed_v2}"
                assert not errs_v2, f"V2 offline cold-start had page errors: {errs_v2}"
                assert v2_script_src == v2_entry, f"Expected V2 entry {v2_entry}, got {v2_script_src}"
                assert any(v2_rev in k for k in caches_after_v2) and not any(v1_rev in k for k in caches_after_v2), (
                    f"Expected only V2 shell cache to remain: {caches_after_v2}"
                )
                print(f"[PASS 3b] Recovered V2 update activated and booted offline with cleared HTTP cache ({v2_script_src})")

                # ---- TEST 4: Offline media (MP3 200 + MP4 Range 206) ----
                media_check = cold.evaluate(
                    """async (rehearsalRel) => {
                      const mp3 = await fetch('./audio/zh-TW/face_front.mp3');
                      const mp3Buf = await mp3.arrayBuffer();
                      const mp4 = await fetch(rehearsalRel, { headers: { Range: 'bytes=0-1023' } });
                      const mp4Buf = await mp4.arrayBuffer();
                      return {
                        mp3Status: mp3.status,
                        mp3Len: mp3Buf.byteLength,
                        mp4Status: mp4.status,
                        mp4Range: mp4.headers.get('content-range'),
                        mp4Len: mp4Buf.byteLength,
                      };
                    }""",
                    rehearsal_rel,
                )
                assert media_check["mp3Status"] == 200 and media_check["mp3Len"] > 10000, media_check
                assert media_check["mp4Status"] == 206 and media_check["mp4Len"] == 1024 and media_check["mp4Range"], media_check
                print(
                    f"[PASS 4] Offline media verified: MP3={media_check['mp3Status']} ({media_check['mp3Len']}B), "
                    f"MP4={media_check['mp4Status']} ({media_check['mp4Range']})"
                )

                # ---- TEST 5: Offline COMFI auto-solve -> strict 19-dim parity + shape warning + Free Tape sync ----
                cold.get_by_role("button", name="試跑實拍去背範例").click()
                cold.wait_for_selector("button:has-text('自由皮尺')", timeout=90000)
                cold.wait_for_timeout(800)

                body_text = cold.locator("body").inner_text()
                assert "輪廓與訓練資料差異較大" in body_text, "Expected 'shape' warning to be displayed for COMFI!"
                exported_comfi_auto = export_json(cold)
                assert_19_dim_parity("COMFI (auto offline)", exported_comfi_auto, py_refs["comfi"])

                cold.get_by_role("button", name="自由皮尺").click()
                cold.wait_for_timeout(400)
                cold.get_by_role("button", name="輪廓對照").click()
                cold.wait_for_timeout(400)
                slider = cold.locator("input[type='range']").first
                slider.fill("95.0")
                slider.dispatch_event("input")
                cold.wait_for_timeout(300)
                region_95 = cold.locator("[role='region'][aria-label='自由皮尺']").inner_text()
                slider.fill("120.0")
                slider.dispatch_event("input")
                cold.wait_for_timeout(300)
                region_120 = cold.locator("[role='region'][aria-label='自由皮尺']").inner_text()
                assert "95.0" in region_95 and "120.0" in region_120, (region_95, region_120)
                assert region_95 != region_120, "Free tape reading did not update in Overlay mode!"
                cold.get_by_role("button", name="3D 模型").click()
                cold.wait_for_timeout(400)
                region_3d = cold.locator("[role='region'][aria-label='自由皮尺']").inner_text()
                assert "120.0" in region_3d, f"Height lost after returning to 3D: {region_3d}"
                print("[PASS 5] COMFI shape warning + 3D <-> Overlay Free Tape sync (95cm -> 120cm -> 3D) verified")

                # ---- TEST 6: Offline BodyM + manual COMFI -> strict 19-dim parity ----
                cold.get_by_role("button", name="返回").click()
                cold.wait_for_timeout(400)
                cold.get_by_role("button", name="載入 BodyM 剪影").click()
                cold.wait_for_selector("button:has-text('修正剪影')", timeout=90000)
                cold.wait_for_timeout(400)
                bodym_cap = cold.locator("body").inner_text()
                assert "174" in bodym_cap and "56.7" in bodym_cap
                cold.get_by_role("button", name="建立 3D 身形").click()
                cold.wait_for_selector("button:has-text('自由皮尺')", timeout=90000)
                cold.wait_for_timeout(500)
                exported_bodym = export_json(cold)
                assert_19_dim_parity("BodyM (V2 offline)", exported_bodym, py_refs["bodym"])

                cold.get_by_role("button", name="返回").click()
                cold.wait_for_timeout(400)
                cold.get_by_role("button", name="載入 COMFI 實拍").click()
                cold.wait_for_selector("button:has-text('修正剪影')", timeout=90000)
                cold.wait_for_timeout(400)
                comfi_cap = cold.locator("body").inner_text()
                assert "177" in comfi_cap and "62" in comfi_cap
                cold.get_by_role("button", name="建立 3D 身形").click()
                cold.wait_for_selector("button:has-text('自由皮尺')", timeout=90000)
                cold.wait_for_timeout(500)
                exported_comfi_manual = export_json(cold)
                assert_19_dim_parity("COMFI (V2 manual offline)", exported_comfi_manual, py_refs["comfi"])

                ctx.close()
                browser.close()
        finally:
            httpd.shutdown()
    print("ALL CHROMIUM E2E VERIFICATIONS PASSED!")


if __name__ == "__main__":
    run_all()
