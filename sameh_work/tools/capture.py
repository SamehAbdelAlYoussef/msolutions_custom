"""A full height picture of a public page, made with a local Chrome."""
import base64
import io
import json
import logging
import os
import shutil
import subprocess
import tempfile
import time
import urllib.request

from PIL import Image, ImageChops

try:
    import websocket
except ImportError:
    websocket = None

_logger = logging.getLogger(__name__)
WIDTH, VIEW, MAX_HEIGHT = 1440, 900, 7000
NAMES = ("google-chrome-stable", "google-chrome", "chromium", "chromium-browser", "chrome")
PLACES = (r"C:\Program Files\Google\Chrome\Application\chrome.exe", "/snap/bin/chromium", "/opt/google/chrome/chrome")
PRIVATE = ("localhost", "*.localhost", "*.local", "*.internal", "0.*", "127.*", "10.*", "192.168.*", "169.254.*", "[*",
           *("172.%d.*" % i for i in range(16, 32)))
# Odoo pages scroll inside #wrapwrap, so the document looks one screen high: let it grow.
# Load what waits for the visitor to scroll, then go back up. Cookie bars hide the page.
PREPARE = """(async()=>{const c=document.createElement('style');
c.textContent='html,body,#wrapwrap{height:auto!important;max-height:none!important;overflow:visible!important}';document.head.append(c);
const s=document.scrollingElement,w=t=>new Promise(r=>setTimeout(r,t));
for(let y=0;y<Math.min(s.scrollHeight,%d);y+=700){scrollTo({top:y,behavior:'instant'});await w(180)}
scrollTo({top:0,behavior:'instant'});
document.querySelectorAll('#website_cookies_bar,[id*="cookie-banner"],[class*="cookie-banner"],[id*="cookie-notice"]').forEach(e=>e.remove());
await w(900);return s.scrollHeight})()""" % MAX_HEIGHT

# A website that checks for robots shows this instead of its page. That is its choice: no picture.
CHECKING = "/just a moment|security verification|attention required|verify you are human/i.test(document.title+' '+document.body.innerText.slice(0,600))"


def find_chrome(path=None):
    """The configured program, or the usual ones. None: no Chrome here."""
    if path:
        return path if os.path.isfile(path) else None
    return next(filter(None, map(shutil.which, NAMES)), None) or next(filter(os.path.isfile, PLACES), None)


def can_capture(path=None):
    return bool(websocket and find_chrome(path))


def _trim(image):
    """Cut an empty end: sections that never filled themselves."""
    small = image.resize((64, image.height), Image.BOX)
    last = small.crop((0, image.height - 1, 64, image.height)).resize((64, image.height), Image.NEAREST)
    box = ImageChops.difference(small, last).convert("L").point(lambda value: 255 if value > 6 else 0).getbbox()
    bottom = min(image.height, (box[3] if box else 0) + 120)
    return image.crop((0, 0, image.width, max(VIEW, bottom)))


def capture(url, path=None, timeout=75):
    """WebP bytes, or None with the reason in the log."""
    chrome = find_chrome(path)
    if not (chrome and websocket):
        return None
    deadline = time.monotonic() + timeout
    profile = tempfile.mkdtemp(prefix="sw_preview_")
    command = [chrome, "--headless=new", "--remote-debugging-port=0", "--remote-allow-origins=*", "--user-data-dir=" + profile,
               "--window-size=%d,%d" % (WIDTH, VIEW), "--hide-scrollbars", "--mute-audio", "--no-first-run", "--disable-extensions",
               "--host-resolver-rules=" + ",".join("MAP %s ~NOTFOUND" % name for name in PRIVATE if not name.startswith("["))]
    if getattr(os, "geteuid", lambda: 1)() == 0:
        command.append("--no-sandbox")
    process = subprocess.Popen(command + ["about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        port_file = os.path.join(profile, "DevToolsActivePort")
        while not (os.path.exists(port_file) and os.path.getsize(port_file)):
            if time.monotonic() > deadline or process.poll() is not None:
                raise TimeoutError("Chrome did not start")
            time.sleep(0.2)
        with open(port_file) as handle:
            port = int(handle.readline())
        with urllib.request.urlopen("http://127.0.0.1:%d/json" % port, timeout=10) as answer:
            page = next(item for item in json.load(answer) if item["type"] == "page")
        connection = websocket.create_connection(page["webSocketDebuggerUrl"], timeout=45)
        number = 0

        def call(method, **params):
            nonlocal number
            number += 1
            connection.send(json.dumps({"id": number, "method": method, "params": params}))
            while time.monotonic() < deadline:
                message = json.loads(connection.recv())
                if message.get("id") == number:
                    if "error" in message:
                        raise RuntimeError(message["error"].get("message"))
                    return message["result"]
            raise TimeoutError(method)

        def run(code):
            return call("Runtime.evaluate", expression=code, returnByValue=True, awaitPromise=True)["result"].get("value")

        call("Page.enable")
        call("Browser.setDownloadBehavior", behavior="deny")
        call("Emulation.setDeviceMetricsOverride", width=WIDTH, height=VIEW, deviceScaleFactor=1, mobile=False)
        # Sections that fade in while scrolling would stay invisible.
        call("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "reduce"}])
        if call("Page.navigate", url=url).get("errorText"):
            raise RuntimeError("page did not open")
        loaded = min(deadline, time.monotonic() + 25)
        while run("document.readyState") != "complete" and time.monotonic() < loaded:
            time.sleep(0.4)
        time.sleep(2)
        try:
            height = run(PREPARE)
        except RuntimeError:  # the page sent itself elsewhere meanwhile, to a language for example
            time.sleep(4)
            height = run(PREPARE)
        if run(CHECKING):
            raise RuntimeError("the website checks for robots")
        height = max(VIEW, min(int(height or VIEW), MAX_HEIGHT))
        shot = call("Page.captureScreenshot", format="png", captureBeyondViewport=True,
                    clip={"x": 0, "y": 0, "width": WIDTH, "height": height, "scale": 1})
        connection.close()
        image = Image.open(io.BytesIO(base64.b64decode(shot["data"]))).convert("RGB")
        image = _trim(image)
        image = image.resize((1200, round(image.height * 1200 / image.width)), Image.LANCZOS)
        out = io.BytesIO()
        image.save(out, "WEBP", quality=72, method=5)
        return out.getvalue()
    except Exception as error:  # noqa: BLE001 a preview is never worth a failed job
        _logger.warning("Preview of %s not made: %s", url, error)
        return None
    finally:
        process.terminate()
        try:
            process.wait(10)
        except subprocess.TimeoutExpired:
            process.kill()
        shutil.rmtree(profile, ignore_errors=True)
