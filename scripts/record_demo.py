"""Record the guided demo from a real run: video, GIF, screenshots and the static replay.

Starts its own server, clicks through every step, and saves the replies the page received.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

import imageio_ffmpeg
from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
MEDIA, REPLAY = ROOT / "docs" / "media", ROOT / "docs" / "demo"
SIZE = {"width": 1280, "height": 1000}
SECONDS_PER_STEP = (7, 12, 10, 10, 10, 9, 10)


@contextmanager
def demo_server():
    process = subprocess.Popen([sys.executable, str(ROOT / "scripts" / "demo.py"), "--no-open"],
                               stdout=subprocess.PIPE, text=True)
    try:
        line = process.stdout.readline()
        if "http" not in line:
            raise RuntimeError("the demo did not start")
        yield line.split()[3]
    finally:
        process.terminate()
        process.wait(timeout=10)


def next_step(page: Page) -> None:
    number = int(page.inner_text("#step-count").split()[1])
    page.click("#next")
    page.wait_for_function(f"document.querySelector('#step-count').textContent.startsWith('Step {number % 7 + 1} ')")


def open_page(page: Page, url: str) -> None:
    page.goto(url)
    page.wait_for_selector("#next:enabled")


def convert(video: Path) -> None:
    ffmpeg = [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(video)]
    subprocess.run([*ffmpeg, "-c:v", "libx264", "-crf", "26", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                    str(MEDIA / "demo.mp4")], check=True)
    # The GIF runs at three times the speed of the video.
    colours = "split[a][b];[a]palettegen=max_colors=48[p];[b][p]paletteuse=dither=none:diff_mode=rectangle"
    subprocess.run([*ffmpeg, "-vf", f"setpts=PTS/3,fps=4,scale=960:-1:flags=lanczos,{colours}",
                    str(MEDIA / "demo.gif")], check=True)


def write_replay(calls: list[dict]) -> None:
    shutil.rmtree(REPLAY, ignore_errors=True)
    shutil.copytree(ROOT / "rag" / "web", REPLAY / "web")
    (REPLAY / "web" / "index.html").unlink()
    (REPLAY / "web" / "evidence.json").unlink()
    app_script = '<script src="web/app.js"'
    page = (ROOT / "rag" / "web" / "index.html").read_text()
    page = page.replace(app_script, f'<script src="replay.js"></script>\n{app_script}')
    (REPLAY / "index.html").write_text(page.replace("<title>", "<title>Recorded run. "))
    for call in calls:
        if "demo/tokens" in call["key"]:
            call["body"] = {}
    evidence = json.loads((ROOT / "rag" / "web" / "evidence.json").read_text())
    (REPLAY / "replay.js").write_text(
        "// Saved by scripts/record_demo.py from a real run. Do not edit.\n"
        f"window.EVIDENCE = {json.dumps(evidence)};\nwindow.REPLAY = {json.dumps(calls)};\n")
    (ROOT / "docs" / ".nojekyll").touch()


def main() -> None:
    MEDIA.mkdir(parents=True, exist_ok=True)
    with demo_server() as url, sync_playwright() as playwright, tempfile.TemporaryDirectory() as folder:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport=SIZE, record_video_dir=folder, record_video_size=SIZE)
        page = context.new_page()
        open_page(page, url)
        for step, seconds in enumerate(SECONDS_PER_STEP):
            if step:
                next_step(page)
            page.wait_for_timeout(seconds * 1000)
        write_replay(page.evaluate("window.CALLS"))
        context.close()
        convert(Path(page.video.path()))

        page = browser.new_page(viewport={"width": 1366, "height": 900})
        open_page(page, url)
        next_step(page)
        page.screenshot(path=MEDIA / "side-by-side.png")
        phone = browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
        open_page(phone, url)
        next_step(phone)
        phone.screenshot(path=MEDIA / "phone.png")
        browser.close()
    for file in sorted(MEDIA.iterdir()):
        print(file.relative_to(ROOT), f"{file.stat().st_size / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
