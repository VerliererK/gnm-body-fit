"""End-to-end Chromium verification for GNM Body Fit PWA (offline cold-start, Range 206, COMFI 62 kg, Overlay sync)."""

import http.server
import json
import mimetypes
import os
import re
import socketserver
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

REPO = Path(__file__).resolve().parents[2]
DIST = REPO / "web" / "dist"


class RangeHandler(http.server.BaseHTTPRequestHandler):
    fail_path: str | None = None

    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        path_only = self.path.split("?", 1)[0]
        if self.fail_path and path_only == self.fail_path:
            self.send_response(503)
            self.end_headers()
            return
        rel = "index.html" if path_only == "/" else path_only.lstrip("/")
        fp = (DIST / rel).resolve()
        if not str(fp).startswith(str(DIST.resolve())) or not fp.is_file():
            self.send_response(404)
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


def run_all():
    assert (DIST / "shell-manifest.json").exists(), "Build web/dist first"
    manifest = json.loads((DIST / "shell-manifest.json").read_text())
    rehearsal_rel = next(f for f in manifest["files"] if "rehearsal-" in f)
    print(f"[Manifest] revision={manifest['revision']}, files={len(manifest['files'])}, rehearsal={rehearsal_rel}")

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

            # ---- TEST 1: Missing required shell asset MUST NOT report offline ready ----
            RangeHandler.fail_path = "/engine/fit.mjs"
            ctx_fail = browser.new_context(viewport={"width": 1280, "height": 800}, locale="zh-TW")
            page_fail = ctx_fail.new_page()
            page_fail.goto(f"{base}/?lang=zh-TW", wait_until="networkidle")
            page_fail.wait_for_timeout(1200)
            page_fail.locator("button[aria-label='離線資產']").click()
            page_fail.wait_for_timeout(1200)
            modal_text = page_fail.locator("[role='dialog']").inner_text()
            assert "可完全斷網建立 3D 模型" not in modal_text, f"Must NOT report ready when fit.mjs fails! Got: {modal_text}"
            print("[PASS 1] Required shell asset 503 prevents offline ready state")
            ctx_fail.close()
            RangeHandler.fail_path = None

            # ---- TEST 2: Clean install -> Download offline assets -> Go 100% offline -> Close tab -> Cold reopen -> Voice + Range 206 + First COMFI matting & WASM solve (177 cm / 62 kg) + shape warning + Overlay Free Tape sync ----
            ctx = browser.new_context(viewport={"width": 1280, "height": 800}, locale="zh-TW", accept_downloads=True)
            page = ctx.new_page()
            page.goto(f"{base}/?lang=zh-TW", wait_until="networkidle")
            page.wait_for_timeout(1500)
            page.locator("button[aria-label='離線資產']").click()
            page.get_by_role("button", name="下載全部離線資產").click()
            page.wait_for_selector("text=所有公開模型已通過 SHA-256 驗證並快取於本機", timeout=120000)
            print("[PASS 2a] Offline shell + SHA-256 model chunks downloaded & verified ready")

            # Go 100% OFFLINE, close original tab completely, open fresh tab!
            ctx.set_offline(True)
            page.close()

            cold = ctx.new_page()
            failed_reqs = []
            page_errs = []
            cold.on("requestfailed", lambda r: failed_reqs.append(f"{r.url}: {r.failure}"))
            cold.on("pageerror", lambda e: page_errs.append(str(e)))
            cold.goto(f"{base}/?lang=zh-TW", wait_until="load")
            cold.wait_for_selector("canvas", timeout=15000)
            cold.wait_for_timeout(1000)
            assert not failed_reqs, f"Offline cold-start had failed requests: {failed_reqs}"
            assert not page_errs, f"Offline cold-start had page errors: {page_errs}"
            print("[PASS 2b] Offline cold-start in new tab succeeded with 0 failed requests")

            # Verify offline voice MP3 (200) and offline MUSE MP4 Range request (206 Partial Content)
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
            print(f"[PASS 2c] Offline media verified: MP3={media_check['mp3Status']} ({media_check['mp3Len']}B), MP4={media_check['mp4Status']} ({media_check['mp4Range']})")

            # Trigger COMFI auto-model completely OFFLINE (first-time matting + Rust WASM solve!)
            cold.get_by_role("button", name="試跑實拍去背範例").click()
            cold.wait_for_selector("button:has-text('自由皮尺')", timeout=90000)
            cold.wait_for_timeout(800)

            # Verify COMFI 177 cm / 62 kg numerical accuracy & visible shape warning!
            body_text = cold.locator("body").inner_text()
            assert "輪廓與訓練資料差異較大" in body_text, "Expected 'shape' warning to be displayed for COMFI!"
            # Check exported JSON for exact 177 cm / 62 kg and chest/waist/hip values
            cold.get_by_role("button", name="分享 / 匯出").click()
            cold.wait_for_timeout(500)
            with cold.expect_download() as dl_info:
                cold.get_by_role("button", name="JSON").click()
            dl_path = dl_info.value.path()
            exported = json.loads(Path(dl_path).read_text())
            assert exported["inputs"]["height_cm"] == 177, exported["inputs"]
            assert exported["inputs"]["weight_kg"] == 62, exported["inputs"]
            chest = exported["measurements_cm"]["chest"]
            waist = exported["measurements_cm"]["waist"]
            hip = exported["measurements_cm"]["hip"]
            # Compare against Python 62 kg reference (97.77 / 78.27 / 96.96 cm)
            assert abs(chest - 97.77) < 1.5, f"chest={chest} expected ~97.77"
            assert abs(waist - 78.27) < 1.5, f"waist={waist} expected ~78.27"
            assert abs(hip - 96.96) < 1.5, f"hip={hip} expected ~96.96"
            print(f"[PASS 2d] Offline COMFI auto-solve verified: 177cm/62kg, chest={chest:.2f}, waist={waist:.2f}, hip={hip:.2f}, shape warning shown")
            cold.keyboard.press("Escape")
            cold.wait_for_timeout(300)

            # Verify Free Horizontal Tape stays synced in Overlay mode AND round-trips back to 3D!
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
            print("[PASS 2e] Free horizontal tape stayed synchronized across 3D -> Overlay (95cm -> 120cm) -> 3D")

            # Also verify manual COMFI sample load populates 177 cm / 62 kg in CaptureScreen
            cold.get_by_role("button", name="返回").click()
            cold.wait_for_timeout(400)
            cold.get_by_role("button", name="載入 COMFI 實拍").click()
            cold.wait_for_selector("button:has-text('修正剪影')", timeout=90000)
            cold.wait_for_timeout(400)
            cap_text = cold.locator("body").inner_text()
            assert "177" in cap_text and "62" in cap_text, f"Expected 177 cm / 62 kg summary in CaptureScreen, got: {cap_text[:300]}"
            cold.get_by_role("button", name="建立 3D 身形").click()
            cold.wait_for_selector("button:has-text('自由皮尺')", timeout=90000)
            cold.wait_for_timeout(500)
            cold.get_by_role("button", name="分享 / 匯出").click()
            cold.wait_for_timeout(400)
            with cold.expect_download() as dl2_info:
                cold.get_by_role("button", name="JSON").click()
            exported2 = json.loads(Path(dl2_info.value.path()).read_text())
            assert exported2["inputs"]["height_cm"] == 177 and exported2["inputs"]["weight_kg"] == 62, exported2["inputs"]
            print(f"[PASS 2f] Manual COMFI sample load & build offline verified: 177cm/62kg (chest={exported2['measurements_cm']['chest']:.2f})")

            ctx.close()
            browser.close()
    finally:
        httpd.shutdown()
    print("ALL CHROMIUM E2E VERIFICATIONS PASSED!")


if __name__ == "__main__":
    run_all()
