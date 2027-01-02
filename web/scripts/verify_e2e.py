"""End-to-end Chromium verification for GNM Body Fit PWA.

Covers:
1. Full offline shell + SHA-256 model readiness, followed by isolated shell-only
   missing file (engine/fit.mjs deleted + 503) -> NOT ready -> restored 200 -> ready again.
2. Real two-build SW-only update safety (Round 3 P1 + Round 4 P2 + Round 5 P3):
   - Builds the SW-only update using an isolated temporary publicDir & Vite config
     (NEVER mutating web/public/sw.js or any file in the working tree).
   - Verifies a stalled /sw.js exceeds timeout promptly with reason='update-timeout'
     (never hanging on reg.update(), and never confused with 'no-updatefound').
   - Verifies serving unchanged V1 sw.js fails cleanly with reason='no-updatefound'.
   - Serves SW-only build with 503 on /engine/fit.mjs, observes updatefound -> redundant,
     confirms per-case HTTP 503 count >= 1 on /engine/fit.mjs, clears HTTP cache via CDP,
     goes offline, closes tab, opens fresh tab, and verifies V1 still boots AND completes
     an offline 19-dim BodyM solve cleanly.
3. Intact V1 navigation guard + missing-HTML ENSURE_SHELL SHA-256 rejection + V2 recovery
   (Round 2 P1 + Round 3 P2-1 + Round 4 P2 + Round 5 P2):
   - Test 3a (Intact V1): BEFORE deleting V1 index.html, switch server to renamed-entry V2
     returning 503 on /assets/index-v2test.js -> observe updatefound -> redundant + 503 >= 1
     -> navigate online -> clear HTTP cache -> go offline -> open fresh tab -> verify V1
     still boots with v1_entry and 0 failed requests.
   - Test 3b (Missing V1 HTML): Delete index.html from V1 cache; self-test helper rejects
     bad payloads (wrong rev, ready=True, no-active-worker, empty error, hash-mismatch);
     offline ENSURE_SHELL explicitly asserts V1 rev, ready=False, non-empty non-hash error;
     online repair confirms HTTP 200 on V2 /index.html and exact SHA-256 Hash mismatch error.
   - Test 3c (V2 recovery): Restore V2 entry JS to 200, complete V2 update, clear HTTP cache,
     go offline, close tab, open fresh tab -> V2 boots cleanly with v2_entry and 0 failures.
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
import time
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


class ThreadedHTTPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class RangeHandler(http.server.BaseHTTPRequestHandler):
    root: Path = DIST
    fail_path: str | None = None
    delay_path: str | None = None
    delay_seconds: float = 0.0
    _lock = threading.Lock()
    _requests: list[tuple[str, int]] = []

    @classmethod
    def reset_requests(cls):
        with cls._lock:
            cls._requests.clear()

    @classmethod
    def record_request(cls, path: str, status: int):
        with cls._lock:
            cls._requests.append((path, status))

    @classmethod
    def count_requests(cls, path: str, status: int) -> int:
        with cls._lock:
            return sum(1 for p, s in cls._requests if p == path and s == status)

    @classmethod
    def snapshot_requests(cls) -> list[tuple[str, int]]:
        with cls._lock:
            return list(cls._requests)

    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        path_only = self.path.split("?", 1)[0]
        if self.delay_path and path_only == self.delay_path and self.delay_seconds > 0:
            time.sleep(self.delay_seconds)
        if self.fail_path and path_only == self.fail_path:
            self.record_request(path_only, 503)
            self.send_response(503)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        rel = "index.html" if path_only == "/" else path_only.lstrip("/")
        root_dir = self.root.resolve()
        fp = (root_dir / rel).resolve()
        if not str(fp).startswith(str(root_dir)) or not fp.is_file():
            self.record_request(path_only, 404)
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
                self.record_request(path_only, 206)
                self.send_response(206)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
                self.send_header("Content-Length", str(len(chunk)))
                self.end_headers()
                self.wfile.write(chunk)
                return

        self.record_request(path_only, 200)
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def start_server():
    httpd = ThreadedHTTPServer(("127.0.0.1", 0), RangeHandler)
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


def build_real_sw_only_update(v1_manifest: dict, tmp_root: Path, out_dir: Path) -> str:
    """Run an actual Vite build with ONLY a temporary copy of sw.js changed.

    Uses an isolated publicDir + temporary Vite config inside tmp_root so the working
    tree (web/public/sw.js) is NEVER modified—safe against concurrent edits or SIGKILL.
    """
    src_public = WEB / "public"
    src_sw = src_public / "sw.js"
    sw_mtime_before = src_sw.stat().st_mtime_ns
    sw_bytes_before = src_sw.read_bytes()

    isolated_public = tmp_root / "public_sw_only"
    isolated_public.mkdir(parents=True, exist_ok=True)
    for entry in src_public.iterdir():
        target = isolated_public / entry.name
        if entry.name == "sw.js":
            target.write_bytes(sw_bytes_before + b"\n// sw-only-update-e2e-probe\n")
        else:
            os.symlink(entry.resolve(), target)

    tmp_config = tmp_root / "vite.sw_only.config.mts"
    tmp_config.write_text(
        f"import base from {json.dumps(str((WEB / 'vite.config.ts').resolve()))};\n"
        f"export default {{\n"
        f"  ...base,\n"
        f"  root: {json.dumps(str(WEB.resolve()))},\n"
        f"  publicDir: {json.dumps(str(isolated_public.resolve()))},\n"
        f"}};\n"
    )

    subprocess.run(
        [
            "npx",
            "vite",
            "build",
            "--config",
            str(tmp_config),
            "--outDir",
            str(out_dir),
            "--emptyOutDir",
        ],
        cwd=str(WEB),
        capture_output=True,
        text=True,
        check=True,
    )

    # Prove working-tree web/public/sw.js was never touched
    assert src_sw.stat().st_mtime_ns == sw_mtime_before, "Working-tree sw.js mtime changed!"
    assert src_sw.read_bytes() == sw_bytes_before, "Working-tree sw.js contents changed!"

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


def send_sw_message(page, msg_type: str) -> dict:
    return page.evaluate(
        """async (msgType) => {
          const reg = await navigator.serviceWorker.getRegistration('./');
          const worker = reg && reg.active;
          if (!worker) return { error: 'no-active-worker' };
          return await new Promise((resolve) => {
            const ch = new MessageChannel();
            ch.port1.onmessage = (e) => resolve(e.data);
            worker.postMessage({ type: msgType }, [ch.port2]);
          });
        }""",
        msg_type,
    )


def inspect_sw_shell(page) -> dict:
    return send_sw_message(page, "INSPECT_SHELL")


def ensure_sw_shell(page) -> dict:
    return send_sw_message(page, "ENSURE_SHELL")


def trigger_failed_sw_update(page, timeout_ms: int = 15000) -> dict:
    """Attach updatefound BEFORE reg.update(), bound BOTH reg.update() and worker state
    transitions under ONE single deadline, and distinguish 'update-timeout' (stalled
    reg.update()) from 'no-updatefound' (reg.update() completed with no new worker).
    """
    result = page.evaluate(
        """async (timeoutMs) => {
          const reg = await navigator.serviceWorker.getRegistration('./');
          if (!reg) return { ok: false, reason: 'no-registration' };

          const observedStates = [];
          let updateFound = false;
          let updateSettled = false;
          let settled = false;

          return await new Promise((resolve) => {
            const finish = (payload) => {
              if (settled) return;
              settled = true;
              clearTimeout(timer);
              reg.removeEventListener('updatefound', onFound);
              resolve(payload);
            };

            const timer = setTimeout(() => {
              if (!updateSettled) {
                finish({ ok: false, reason: 'update-timeout', updateFound, states: observedStates });
              } else if (!updateFound) {
                finish({ ok: false, reason: 'no-updatefound', updateFound, states: observedStates });
              } else {
                finish({ ok: false, reason: 'redundant-timeout', updateFound, states: observedStates });
              }
            }, timeoutMs);

            const track = (worker) => {
              if (!worker) {
                finish({ ok: false, reason: 'no-installing-worker', updateFound, states: observedStates });
                return;
              }
              observedStates.push(worker.state);
              if (worker.state === 'redundant') {
                finish({ ok: true, updateFound, finalState: 'redundant', states: observedStates });
                return;
              }
              worker.addEventListener('statechange', () => {
                observedStates.push(worker.state);
                if (worker.state === 'redundant') {
                  finish({ ok: true, updateFound, finalState: 'redundant', states: observedStates });
                } else if (worker.state === 'activated') {
                  finish({ ok: false, reason: 'unexpected-activation', updateFound, finalState: 'activated', states: observedStates });
                }
              });
            };

            const onFound = () => {
              updateFound = true;
              track(reg.installing);
            };

            reg.addEventListener('updatefound', onFound, { once: true });

            // Run reg.update() inside the SAME deadline so a stalled /sw.js never hangs past timeoutMs
            Promise.resolve()
              .then(() => reg.update())
              .then(
                () => {
                  updateSettled = true;
                },
                (err) => {
                  updateSettled = true;
                  finish({ ok: false, reason: 'update-rejected', error: String(err), updateFound, states: observedStates });
                },
              );
          });
        }""",
        timeout_ms,
    )
    if not result.get("ok"):
        raise RuntimeError(f"Expected failed SW install (updatefound -> redundant), got: {result}")
    return result


def assert_hash_mismatch_error(resp: dict, expected_rev: str, expected_path: str):
    """Verify ENSURE_SHELL explicitly rejected a file via SHA-256 digest mismatch (not a generic network error)."""
    err = str(resp.get("error") or "")
    assert resp.get("revision") == expected_rev, f"Unexpected revision: {resp}"
    assert resp.get("ready") is False, f"Expected ready=False, got: {resp}"
    assert "Hash mismatch" in err and expected_path in err, (
        f"Expected SHA-256 Hash mismatch for '{expected_path}', got: {resp}"
    )


def assert_offline_repair_error(resp: dict, expected_rev: str):
    """Directly assert an offline ENSURE_SHELL response: from expected_rev, ready=False,
    has a non-empty download/network error, and is NOT a SHA-256 Hash mismatch.
    """
    assert resp.get("revision") == expected_rev, f"Expected revision {expected_rev}, got: {resp}"
    assert resp.get("ready") is False, f"Offline repair MUST report ready=False, got: {resp}"
    err = str(resp.get("error") or "").strip()
    assert err, f"Offline repair MUST report a non-empty error, got: {resp}"
    assert "Hash mismatch" not in err, f"Offline repair unexpectedly reported Hash mismatch: {resp}"


def verify_offline_assertion_self_checks(expected_rev: str):
    """Prove assert_offline_repair_error rejects wrong rev, ready=True, no-active-worker, missing error, and hash-mismatch."""
    bad_payloads = [
        ("wrong-revision", {"revision": "wrong-rev", "ready": False, "error": "Failed to fetch"}),
        ("false-ready", {"revision": expected_rev, "ready": True, "error": "Failed to fetch"}),
        ("no-active-worker", {"error": "no-active-worker"}),
        ("missing-error", {"revision": expected_rev, "ready": False}),
        ("empty-error", {"revision": expected_rev, "ready": False, "error": "   "}),
        ("hash-mismatch", {"revision": expected_rev, "ready": False, "error": "Hash mismatch for index.html"}),
    ]
    for label, payload in bad_payloads:
        rejected = False
        try:
            assert_offline_repair_error(payload, expected_rev)
        except AssertionError:
            rejected = True
        assert rejected, f"assert_offline_repair_error MUST reject {label}: {payload}"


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

    verify_offline_assertion_self_checks(v1_rev)
    print("[Self-Check] assert_offline_repair_error rejects wrong-rev, ready=True, no-active-worker, empty-error, and hash-mismatch")

    print("[Python] Computing 19-measurement references for BodyM & COMFI...")
    py_refs = compute_python_references()

    with tempfile.TemporaryDirectory(prefix="gnm-e2e-") as tmpdir:
        tmp = Path(tmpdir)
        sw_only_dir = tmp / "dist_sw_only"
        sw_only_rev = build_real_sw_only_update(v1_manifest, tmp, sw_only_dir)
        print(
            f"[Real SW-Only Build] V1 rev={v1_rev} -> SW-only rev={sw_only_rev} "
            f"(isolated publicDir, working tree untouched, all non-SW shell hashes identical)"
        )

        v2_dir = tmp / "dist_v2"
        v1_entry, v2_entry, v2_rev = build_synthetic_v2(DIST, v2_dir)
        print(f"[Synthetic V2] v1_entry={v1_entry} -> v2_entry={v2_entry}, rev={v2_rev}")

        RangeHandler.root = DIST
        RangeHandler.fail_path = None
        RangeHandler.delay_path = None
        RangeHandler.delay_seconds = 0.0
        RangeHandler.reset_requests()
        httpd, port = start_server()
        base = f"http://127.0.0.1:{port}"
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(
                    executable_path=os.environ.get("CHROMIUM_EXECUTABLE", "/usr/bin/google-chrome"),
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
                # The previous Pages app cached model parts at the site root.
                # Seed one part there and verify that the PWA needs no second download.
                legacy_part = page.evaluate("""async () => {
                    const { assets } = await import('./engine/assets.mjs');
                    const part = assets.calibration.url;
                    const root = new URL('./', location.href);
                    const cache = await caches.open('gnm-body-fit:' + root.pathname + ':models');
                    const response = await fetch('./engine/' + part);
                    if (!response.ok) throw new Error('Missing calibration asset');
                    await cache.put(new URL(part, root), response);
                    return part;
                }""")
                RangeHandler.reset_requests()
                page.locator("button[aria-label='離線資產']").click()
                page.get_by_role("button", name="下載全部離線資產").click()
                page.wait_for_selector("text=所有公開模型已通過 SHA-256 驗證並快取於本機", timeout=120000)
                assert not any(path.endswith('/' + legacy_part) for path, _ in RangeHandler.snapshot_requests()), (
                    "The PWA downloaded a verified model part already cached by the original Pages app"
                )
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

                RangeHandler.reset_requests()
                RangeHandler.fail_path = "/engine/fit.mjs"
                page.locator("button[aria-label='離線資產']").click()
                page.wait_for_selector("text=AI 模型已驗證完成，尚需補齊應用程式離線殼層檔案", timeout=15000)
                modal_text = page.locator("[role='dialog']").inner_text()
                assert "所有公開模型已通過 SHA-256 驗證並快取於本機" not in modal_text
                page.get_by_role("button", name="下載全部離線資產").click()
                page.wait_for_selector("text=下載中斷，請檢查網路後繼續", timeout=15000)
                assert "所有公開模型已通過 SHA-256 驗證並快取於本機" not in page.locator("[role='dialog']").inner_text()
                assert RangeHandler.count_requests("/engine/fit.mjs", 503) >= 1, (
                    f"Expected 503 on /engine/fit.mjs in Test 1b, got: {RangeHandler.snapshot_requests()}"
                )
                print("[PASS 1b] Isolated shell-only missing engine/fit.mjs (503) accurately reports NOT ready while models stay cached")

                RangeHandler.reset_requests()
                RangeHandler.fail_path = None
                page.get_by_role("button", name="繼續下載").click()
                page.wait_for_selector("text=所有公開模型已通過 SHA-256 驗證並快取於本機", timeout=30000)
                assert RangeHandler.count_requests("/engine/fit.mjs", 200) >= 1
                print("[PASS 1c] Restoring engine/fit.mjs (200) and retrying restores full offline ready state")
                page.keyboard.press("Escape")
                page.wait_for_timeout(300)

                # ---- TEST 2 (Round 3 P1 + Round 4 P2 + Round 5 P3): Real two-build SW-only update failing with 503 ----
                # 2a-1: Timeout proof — stalling /sw.js longer than timeout_ms MUST return promptly with 'update-timeout' (NOT 'no-updatefound')
                RangeHandler.delay_path = "/sw.js"
                RangeHandler.delay_seconds = 1.5
                t0 = time.monotonic()
                timed_out_properly = False
                try:
                    trigger_failed_sw_update(page, timeout_ms=400)
                except RuntimeError as exc:
                    elapsed = time.monotonic() - t0
                    assert elapsed < 1.2, f"trigger_failed_sw_update hung past deadline ({elapsed:.2f}s): {exc}"
                    assert "update-timeout" in str(exc) and "no-updatefound" not in str(exc), (
                        f"Expected 'update-timeout' for stalled /sw.js, got: {exc}"
                    )
                    timed_out_properly = True
                finally:
                    RangeHandler.delay_path = None
                    RangeHandler.delay_seconds = 0.0
                assert timed_out_properly, "Stalled /sw.js MUST trigger update-timeout!"
                # Let the background delayed /sw.js thread finish cleanly before next check
                page.wait_for_timeout(1300)

                # 2a-2: Negative proof — serving unchanged V1 sw.js normally MUST fail with 'no-updatefound'
                unchanged_failed = False
                try:
                    trigger_failed_sw_update(page, timeout_ms=1500)
                except RuntimeError as exc:
                    assert "no-updatefound" in str(exc), f"Unexpected error for unchanged sw.js: {exc}"
                    unchanged_failed = True
                assert unchanged_failed, "trigger_failed_sw_update MUST fail when server keeps serving unchanged V1 sw.js!"
                print("[PASS 2a] Timeout & negative checks verified: stalled /sw.js -> 'update-timeout' promptly; unchanged V1 sw.js -> 'no-updatefound'")

                # 2b: Switch to real SW-only build with isolated per-case counter & 503 on /engine/fit.mjs
                RangeHandler.reset_requests()
                RangeHandler.root = sw_only_dir
                RangeHandler.fail_path = "/engine/fit.mjs"

                sw_only_update = trigger_failed_sw_update(page, timeout_ms=15000)
                fit_503_count = RangeHandler.count_requests("/engine/fit.mjs", 503)
                sw_200_count = RangeHandler.count_requests("/sw.js", 200)
                assert sw_200_count >= 1, f"Expected new sw.js fetch, got: {RangeHandler.snapshot_requests()}"
                assert fit_503_count >= 1, (
                    f"Expected /engine/fit.mjs 503 during SW-only install, got: {RangeHandler.snapshot_requests()}"
                )

                page.goto(f"{base}/?lang=zh-TW", wait_until="load")
                page.wait_for_timeout(800)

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
                sw_v1_offline.get_by_role("button", name="建立我的 3D 身形").click()
                sw_v1_offline.wait_for_timeout(300)
                sw_v1_offline.get_by_role("button", name="載入 BodyM 剪影").click()
                sw_v1_offline.wait_for_selector("button:has-text('修正剪影')", timeout=90000)
                sw_v1_offline.get_by_role("button", name="建立 3D 身形").click()
                sw_v1_offline.wait_for_selector("button:has-text('自由皮尺')", timeout=90000)
                exported_sw_v1_bodym = export_json(sw_v1_offline)
                assert_19_dim_parity("BodyM (V1 offline after SW-only 503)", exported_sw_v1_bodym, py_refs["bodym"])
                print(
                    f"[PASS 2b] Real two-build SW-only install observed updatefound->redundant "
                    f"(states={sw_only_update['states']}, fit.mjs 503s={fit_503_count}), "
                    f"preserved V1 cache, offline boot, and full 19-dim BodyM modeling"
                )

                # ---- TEST 3a (Round 2 P1 + Round 5 P2-1): Intact V1 + Renamed-Entry V2 (503) + Online Navigation -> V1 still boots offline with v1_entry ----
                ctx.set_offline(False)
                RangeHandler.reset_requests()
                RangeHandler.root = v2_dir
                RangeHandler.fail_path = "/assets/index-v2test.js"

                sw_v1_offline.goto(f"{base}/?lang=zh-TW", wait_until="load")
                sw_v1_offline.wait_for_timeout(600)

                v2_intact_fail = trigger_failed_sw_update(sw_v1_offline, timeout_ms=15000)
                v2_intact_503s = RangeHandler.count_requests("/assets/index-v2test.js", 503)
                assert v2_intact_503s >= 1, (
                    f"Expected 503 on /assets/index-v2test.js in Test 3a, got: {RangeHandler.snapshot_requests()}"
                )

                # Online navigation while renamed-entry V2 is broken MUST NOT overwrite intact V1's cached index.html
                sw_v1_offline.goto(f"{base}/?lang=zh-TW", wait_until="load")
                sw_v1_offline.wait_for_timeout(600)
                sw_intact_state = inspect_sw_shell(sw_v1_offline)
                assert sw_intact_state.get("revision") == v1_rev and sw_intact_state.get("ready") is True, sw_intact_state

                clear_http_cache(ctx, sw_v1_offline)
                ctx.set_offline(True)
                sw_v1_offline.close()

                v1_intact_offline = ctx.new_page()
                failed_v1_intact = []
                errs_v1_intact = []
                v1_intact_offline.on("requestfailed", lambda r: failed_v1_intact.append(f"{r.url}: {r.failure}"))
                v1_intact_offline.on("pageerror", lambda e: errs_v1_intact.append(str(e)))
                v1_intact_offline.goto(f"{base}/?lang=zh-TW", wait_until="load")
                v1_intact_offline.wait_for_selector("canvas", timeout=15000)
                v1_intact_offline.wait_for_timeout(600)
                v1_intact_src = v1_intact_offline.locator('script[type="module"]').first.get_attribute("src")
                assert not failed_v1_intact, f"Intact V1 offline after renamed V2 503 had failed requests: {failed_v1_intact}"
                assert not errs_v1_intact, f"Intact V1 offline after renamed V2 503 had page errors: {errs_v1_intact}"
                assert v1_intact_src == v1_entry, f"Expected intact V1 entry {v1_entry}, got {v1_intact_src}"
                print(
                    f"[PASS 3a] Intact V1 preserved after renamed-entry V2 503 + online navigation "
                    f"(states={v2_intact_fail['states']}, js 503s={v2_intact_503s}, offline entry={v1_intact_src})"
                )

                # ---- TEST 3b (Round 3 P2-1 + Round 5 P2-2): Missing V1 index.html -> Offline error check & Online ENSURE_SHELL SHA-256 rejection ----
                deleted_html = v1_intact_offline.evaluate(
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

                # Direct assertion on offline ENSURE_SHELL response (still offline!):
                # must come from V1, ready=False, non-empty download error, and NOT 'Hash mismatch'
                offline_repair_resp = ensure_sw_shell(v1_intact_offline)
                assert_offline_repair_error(offline_repair_resp, v1_rev)

                # Go back online (still serving broken V2 with 503 on /assets/index-v2test.js and HTTP 200 on V2 /index.html)
                ctx.set_offline(False)
                RangeHandler.reset_requests()
                v1_intact_offline.locator("button[aria-label='離線資產']").click()
                v1_intact_offline.wait_for_selector("text=AI 模型已驗證完成，尚需補齊應用程式離線殼層檔案", timeout=15000)
                v1_intact_offline.get_by_role("button", name="下載全部離線資產").click()
                v1_intact_offline.wait_for_selector("text=下載中斷，請檢查網路後繼續", timeout=15000)
                modal_mismatch = v1_intact_offline.locator("[role='dialog']").inner_text()
                assert "所有公開模型已通過 SHA-256 驗證並快取於本機" not in modal_mismatch, (
                    f"V1 MUST NOT report ready after fetching mismatched V2 HTML! Got: {modal_mismatch}"
                )
                html_200_count = RangeHandler.count_requests("/index.html", 200)
                assert html_200_count >= 1, (
                    f"Expected V1 repair to fetch HTTP 200 V2 /index.html, got: {RangeHandler.snapshot_requests()}"
                )

                direct_mismatch_resp = ensure_sw_shell(v1_intact_offline)
                assert_hash_mismatch_error(direct_mismatch_resp, v1_rev, "index.html")

                sw_after_mismatch = inspect_sw_shell(v1_intact_offline)
                assert sw_after_mismatch.get("revision") == v1_rev and sw_after_mismatch.get("ready") is False, (
                    sw_after_mismatch
                )
                cached_html_in_v1 = v1_intact_offline.evaluate(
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
                print(
                    f"[PASS 3b] Offline ENSURE_SHELL returned non-hash error ({offline_repair_resp['error']}); "
                    f"online V1 ENSURE_SHELL fetched HTTP 200 V2 /index.html ({html_200_count}x) and rejected it with: "
                    f"{direct_mismatch_resp['error']}"
                )
                v1_intact_offline.keyboard.press("Escape")
                v1_intact_offline.wait_for_timeout(300)

                # ---- TEST 3c: Heal V2 (200) -> Activate V2 -> Clear HTTP cache -> V2 cold-starts offline cleanly ----
                RangeHandler.reset_requests()
                RangeHandler.fail_path = None
                v1_intact_offline.evaluate(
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

                clear_http_cache(ctx, v1_intact_offline)
                ctx.set_offline(True)
                v1_intact_offline.close()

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
                print(f"[PASS 3c] Recovered V2 update activated and booted offline with cleared HTTP cache ({v2_script_src})")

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
