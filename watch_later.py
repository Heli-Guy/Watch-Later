#!/usr/bin/env python3
"""Watch Later - a small local web app around yt-dlp.

Runs on your Mac or Windows PC. Open it there at http://localhost:8765, or on your
iPhone (same Wi-Fi, or anywhere via Tailscale) at the address printed in
Terminal. Only uses the Python standard library (macOS's built-in python3 is
fine; on Windows install Python 3); the actual downloading is done by the `yt-dlp` program.
"""
import json
import mimetypes
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
import platform
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse

APP_DIR = os.path.dirname(os.path.abspath(__file__))
PORT = int(os.environ.get("YTDL_PORT", "8765"))
OUT_DIR = os.path.expanduser(os.environ.get("YTDL_OUT", "~/Downloads/Watch Later"))
CONFIG_PATH = os.path.expanduser("~/.watch-later.json")

IS_WIN = os.name == "nt"
IS_MAC = sys.platform == "darwin"
OS_NAME = "windows" if IS_WIN else ("mac" if IS_MAC else "linux")

# Make Homebrew / winget / Deno installs findable even when launched by double-click.
if IS_WIN:
    _extra = [os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Links"),
              os.path.expanduser("~/.deno/bin")]
else:
    _extra = ["/opt/homebrew/bin", "/usr/local/bin", os.path.expanduser("~/.deno/bin")]
for _p in _extra:
    if _p not in os.environ.get("PATH", "").split(os.pathsep):
        os.environ["PATH"] = _p + os.pathsep + os.environ.get("PATH", "")

YTDLP = shutil.which("yt-dlp")
FFMPEG = shutil.which("ffmpeg")
DENO = shutil.which("deno")
NODE = shutil.which("node")

COMMON = ["--no-playlist", "--color", "never"]
# Make yt-dlp talk UTF-8 to us on every platform (Windows defaults to cp1252).
CHILD_ENV = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")


def js_runtime_args():
    # yt-dlp uses Deno automatically; Node must be enabled explicitly.
    if DENO:
        return []
    if NODE:
        return ["--js-runtimes", "node"]
    return []


# ---------------------------------------------------------------- config ---
def load_config():
    try:
        with open(CONFIG_PATH) as f:
            cfg = json.load(f)
    except Exception:
        cfg = {}
    if not cfg.get("access_code"):
        cfg["access_code"] = "%06d" % secrets.randbelow(10 ** 6)
        try:
            with open(CONFIG_PATH, "w") as f:
                json.dump(cfg, f)
            os.chmod(CONFIG_PATH, 0o600)
        except Exception:
            pass
    return cfg


CONFIG = load_config()
ACCESS_CODE = str(CONFIG["access_code"])


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # no packet is sent
        return s.getsockname()[0]
    except Exception:
        return None
    finally:
        s.close()


def bonjour_name():
    if not IS_MAC:
        n = socket.gethostname().split(".")[0]
        return (n + ".local") if n else None
    try:
        n = subprocess.run(["scutil", "--get", "LocalHostName"], capture_output=True,
                           text=True, timeout=3).stdout.strip()
        return (n + ".local") if n else None
    except Exception:
        return None


def phone_urls():
    urls = []
    order = (lan_ip(), bonjour_name()) if IS_WIN else (bonjour_name(), lan_ip())
    for host in order:
        if host:
            urls.append("http://%s:%d" % (host, PORT))
    return urls


# --------------------------------------------------------------- helpers ---
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def clean(s):
    return ANSI.sub("", s).strip()


def last_error(text):
    lines = [clean(l) for l in (text or "").splitlines() if l.strip()]
    errs = [l for l in lines if l.startswith("ERROR:")]
    msg = (errs or lines or ["Unknown error"])[-1]
    msg = msg.replace("ERROR: ", "", 1)
    if "Sign in to confirm" in msg:
        msg += " (YouTube is rate-limiting this network; wait a while and try again.)"
    return msg


def fsize(f):
    return f.get("filesize") or f.get("filesize_approx") or 0


def codec_name(vc):
    vc = (vc or "").lower()
    for k, v in (("avc", "H.264"), ("vp09", "VP9"), ("vp9", "VP9"), ("av01", "AV1"),
                 ("hev1", "HEVC"), ("hvc1", "HEVC")):
        if vc.startswith(k):
            return v
    return vc.split(".")[0].upper() or "?"


def quality_tag(p):
    if p >= 2160:
        return "4K"
    if p >= 1440:
        return "2K"
    if p >= 1080:
        return "Full HD"
    if p >= 720:
        return "HD"
    return "SD"


def has_audio(f):
    return f.get("acodec") not in (None, "none")


def has_video(f):
    return f.get("vcodec") not in (None, "none")


# ------------------------------------------------------------ video info ---
def get_info(url):
    if not YTDLP:
        raise RuntimeError("yt-dlp is not installed. See the README for setup.")
    cmd = [YTDLP, "-J"] + COMMON + js_runtime_args() + ["--", url]
    r = subprocess.run(cmd, capture_output=True, timeout=180, encoding="utf-8",
                       errors="replace", env=CHILD_ENV)
    if r.returncode != 0 or not r.stdout.strip():
        raise RuntimeError(last_error(r.stderr or r.stdout))
    d = json.loads(r.stdout)
    if d.get("_type") == "playlist":
        entries = [e for e in (d.get("entries") or []) if e]
        if not entries:
            raise RuntimeError("That link is a playlist. Paste a link to a single video.")
        d = entries[0]
    if d.get("is_live"):
        raise RuntimeError("Live streams can't be downloaded while they're live.")

    fmts = [f for f in (d.get("formats") or []) if f.get("ext") != "mhtml"]
    audios = [f for f in fmts if has_audio(f) and not has_video(f)]
    abr = lambda f: f.get("abr") or f.get("tbr") or 0
    best_m4a = max((f for f in audios if f.get("ext") == "m4a"), key=abr, default=None)
    best_audio = max(audios, key=abr, default=None)
    merge_audio = best_m4a or best_audio

    by_h = {}
    for f in fmts:
        h = f.get("height")
        if not h or not has_video(f):
            continue
        if not FFMPEG and not has_audio(f):
            continue  # without ffmpeg only combined streams work
        by_h.setdefault(h, []).append(f)

    video = []
    for h in sorted(by_h, reverse=True):
        cands = by_h[h]
        avc = [f for f in cands if str(f.get("vcodec", "")).startswith("avc")]
        pool = avc or cands
        pick = max(pool, key=lambda f: (f.get("fps") or 0, f.get("tbr") or 0))
        size = fsize(pick)
        if not has_audio(pick) and merge_audio:
            size += fsize(merge_audio)
        w = pick.get("width") or h
        p = min(w, h)  # vertical videos (Shorts) are labelled by the short side
        fps = max((f.get("fps") or 0) for f in cands)
        video.append({"height": h, "p": p, "tag": quality_tag(p), "fps": round(fps),
                      "codec": "H.264" if avc else codec_name(pick.get("vcodec")),
                      "size": size})

    audio = []
    if best_m4a:
        audio.append({"id": "m4a", "label": "M4A", "note": "AAC · %d kbps · original" % round(abr(best_m4a)),
                      "size": fsize(best_m4a)})
    if best_audio and FFMPEG:
        audio.append({"id": "mp3", "label": "MP3", "note": "Best quality · plays everywhere",
                      "size": fsize(best_audio)})

    subs = []
    for k, v in (d.get("subtitles") or {}).items():
        if k == "live_chat" or not v:
            continue
        subs.append({"lang": k, "name": v[0].get("name") or k, "auto": False})
    auto = d.get("automatic_captions") or {}
    for k in [k for k in auto if k.endswith("-orig")]:
        subs.append({"lang": k, "name": (auto[k][0].get("name") or k) + " (auto-generated)", "auto": True})

    return {
        "url": d.get("webpage_url") or url,
        "title": d.get("title") or "",
        "channel": d.get("channel") or d.get("uploader") or "",
        "thumbnail": d.get("thumbnail") or "",
        "description": d.get("description") or "",
        "duration": d.get("duration") or 0,
        "views": d.get("view_count"),
        "likes": d.get("like_count"),
        "comments": d.get("comment_count"),
        "video": video, "audio": audio, "subs": subs,
    }


# ------------------------------------------------------------- downloads ---
JOBS = {}


class Job(object):
    def __init__(self, kind):
        self.id = uuid.uuid4().hex[:12]
        self.kind = kind
        self.status = "running"
        self.stage = "Starting…"
        self.percent = 0.0
        self.speed = ""
        self.eta = ""
        self.error = ""
        self.filepath = ""
        self.proc = None
        self.started = time.time()
        self._last = 0.0
        self._part = 0

    def public(self):
        return {"id": self.id, "status": self.status, "stage": self.stage,
                "percent": round(self.percent, 1), "speed": self.speed, "eta": self.eta,
                "error": self.error,
                "filename": os.path.basename(self.filepath) if self.filepath else ""}


def build_cmd(url, kind, value, auto=False):
    cmd = [YTDLP] + COMMON + js_runtime_args() + [
        "--newline", "--progress", "--no-simulate", "--no-mtime",
        "--progress-template",
        "download:[PROG]%(progress._percent_str)s|%(progress._speed_str)s|%(progress._eta_str)s",
        "--progress-template", "postprocess:[PP]%(progress.postprocessor)s|%(progress.status)s",
        "--print", "after_move:[FILE]%(filepath)s",
        "-P", OUT_DIR,
    ]
    if FFMPEG:
        cmd += ["--ffmpeg-location", FFMPEG]
    if kind == "video":
        h = int(value)
        if FFMPEG:
            fmt = ("bv[height={h}][vcodec^=avc1]+ba[ext=m4a]/bv[height={h}]+ba[ext=m4a]"
                   "/bv[height={h}]+ba/b[height={h}]").format(h=h)
            cmd += ["-f", fmt, "--merge-output-format", "mp4", "--remux-video", "mp4",
                    "--embed-metadata"]
        else:
            cmd += ["-f", "b[height=%d]" % h]
        cmd += ["-o", "%(title)s [%(height)sp].%(ext)s"]
    elif kind == "audio":
        if value == "mp3":
            cmd += ["-f", "ba", "-x", "--audio-format", "mp3", "--audio-quality", "0"]
        else:
            cmd += ["-f", "ba[ext=m4a]/ba", "-x", "--audio-format", "m4a"]
        cmd += ["--embed-metadata", "-o", "%(title)s.%(ext)s"]
    elif kind == "subs":
        if not re.match(r"^[A-Za-z0-9_\-]+$", value or ""):
            raise ValueError("Bad subtitle language")
        cmd += ["--skip-download", "--sub-langs", value,
                "--write-auto-subs" if auto else "--write-subs",
                "-o", "%(title)s.%(ext)s"]
        if FFMPEG:
            cmd += ["--convert-subs", "srt"]
    else:
        raise ValueError("Unknown download type")
    return cmd + ["--", url]


STAGES = {"video": ["Downloading video…", "Downloading audio…"],
          "audio": ["Downloading audio…"], "subs": ["Downloading subtitles…"]}


def pp_label(name):
    for key, label in (("Merger", "Merging video and audio…"), ("ExtractAudio", "Converting audio…"),
                       ("Remux", "Finishing up…"), ("Metadata", "Adding details…"),
                       ("Subtitles", "Converting subtitles…")):
        if key in name:
            return label
    return "Processing…"


def reveal(path):
    """Show a file (or the download folder) in Finder / File Explorer."""
    if IS_WIN:
        if path:
            subprocess.Popen('explorer /select,"%s"' % os.path.normpath(path))
        else:
            os.startfile(OUT_DIR)
    elif IS_MAC:
        subprocess.Popen(["open", "-R", path] if path else ["open", OUT_DIR])
    else:
        subprocess.Popen(["xdg-open", os.path.dirname(path) if path else OUT_DIR])


def newest_file_since(t0):
    best, best_t = "", 0
    try:
        for name in os.listdir(OUT_DIR):
            p = os.path.join(OUT_DIR, name)
            if not os.path.isfile(p) or name.endswith((".part", ".ytdl")) or name.startswith("."):
                continue
            mt = os.path.getmtime(p)
            if mt >= t0 - 2 and mt > best_t:
                best, best_t = p, mt
    except OSError:
        pass
    return best


def run_job(job, cmd):
    os.makedirs(OUT_DIR, exist_ok=True)
    stages = STAGES.get(job.kind, ["Downloading…"])
    try:
        job.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    bufsize=1, encoding="utf-8", errors="replace",
                                    env=CHILD_ENV)
    except Exception as e:
        job.status, job.error = "error", str(e)
        return
    job.stage = stages[0]
    log = []
    for raw in job.proc.stdout:
        line = clean(raw)
        if not line:
            continue
        log = (log + [line])[-40:]
        if line.startswith("[PROG]"):
            parts = [p.strip() for p in line[6:].split("|")]
            try:
                pct = float(parts[0].rstrip("%"))
            except ValueError:
                pct = None
            if pct is not None:
                if pct < job._last - 40:
                    job._part += 1
                job._last = job.percent = pct
                job.stage = stages[min(job._part, len(stages) - 1)]
            nice = lambda s: "" if s in ("", "N/A", "NA", "Unknown", "Unknown B/s") else s
            job.speed = nice(parts[1]) if len(parts) > 1 else ""
            job.eta = nice(parts[2]) if len(parts) > 2 else ""
        elif line.startswith("[PP]"):
            name, _, st = line[4:].partition("|")
            if st.strip() == "started":
                job.stage, job.speed, job.eta = pp_label(name), "", ""
        elif line.startswith("[FILE]"):
            job.filepath = line[6:].strip()
    rc = job.proc.wait()
    if job.status == "cancelled":
        return
    if rc == 0:
        if job.kind == "subs" or not (job.filepath and os.path.exists(job.filepath)):
            job.filepath = newest_file_since(job.started) or job.filepath
        job.status, job.stage, job.percent = "done", "Saved", 100.0
        job.speed = job.eta = ""
    else:
        job.status, job.error = "error", last_error("\n".join(log))


# ------------------------------------------------------------ web server ---
FAILED = {"count": 0, "until": 0.0}
HTTPD = None


def host_allowed(host_header):
    host = (host_header or "").rsplit(":", 1)[0].strip("[]").lower()
    if host in ("localhost", "127.0.0.1", "::1") or host.endswith((".local", ".ts.net")):
        return True
    return bool(re.match(r"^[0-9.]+$", host) or ":" in host)  # IP literals


class Handler(BaseHTTPRequestHandler):
    server_version = "WatchLater"
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    # -- auth ------------------------------------------------------------
    def is_local(self):
        return self.client_address[0] in ("127.0.0.1", "::1", "::ffff:127.0.0.1")

    def authed(self):
        if self.is_local():
            return True
        c = SimpleCookie()
        try:
            c.load(self.headers.get("Cookie", ""))
        except Exception:
            return False
        v = c.get("ytdl_code")
        return bool(v) and secrets.compare_digest(v.value, ACCESS_CODE)

    # -- responses -------------------------------------------------------
    def send_bytes(self, data, ctype, code=200, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, obj, code=200, extra=None):
        self.send_bytes(json.dumps(obj).encode(), "application/json", code, extra)

    def read_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            return {}

    def guard(self):
        if not host_allowed(self.headers.get("Host")):
            self.send_json({"error": "Bad host"}, 403)
            return False
        return True

    # -- GET -------------------------------------------------------------
    def do_GET(self):
        if not self.guard():
            return
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path in ("/", "/index.html"):
            return self.send_bytes(PAGE.encode("utf-8"), "text/html; charset=utf-8")
        if u.path == "/manifest.webmanifest":
            return self.send_json(MANIFEST)
        if u.path in ("/icon.png", "/apple-touch-icon.png"):
            try:
                with open(os.path.join(APP_DIR, "icon.png"), "rb") as f:
                    return self.send_bytes(f.read(), "image/png")
            except OSError:
                return self.send_json({"error": "no icon"}, 404)
        if u.path == "/api/status":
            local = self.is_local()
            return self.send_json({
                "authed": self.authed(), "local": local,
                "os": OS_NAME, "ytdlp": bool(YTDLP), "ffmpeg": bool(FFMPEG), "jsruntime": bool(DENO or NODE),
                "out_dir": OUT_DIR.replace(os.path.expanduser("~"), "~"),
                "phone_urls": phone_urls() if local else [],
                "code": ACCESS_CODE if local else None,
            })
        if not self.authed():
            return self.send_json({"error": "locked"}, 401)
        if u.path == "/api/job":
            job = JOBS.get((q.get("id") or [""])[0])
            if not job:
                return self.send_json({"error": "Unknown download"}, 404)
            return self.send_json(job.public())
        if u.path == "/api/file":
            return self.send_file((q.get("id") or [""])[0])
        return self.send_json({"error": "Not found"}, 404)

    def send_file(self, job_id):
        job = JOBS.get(job_id)
        path = job.filepath if job else ""
        real = os.path.realpath(path) if path else ""
        root = os.path.realpath(OUT_DIR) + os.sep
        if not real or not real.startswith(root) or not os.path.isfile(real):
            return self.send_json({"error": "File not found"}, 404)
        name = os.path.basename(real)
        ascii_name = re.sub(r'[^A-Za-z0-9 ._\-\[\]()]', "_", name)
        size = os.path.getsize(real)
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(size))
        self.send_header("Content-Disposition",
                         "attachment; filename=\"%s\"; filename*=UTF-8''%s" % (ascii_name, quote(name)))
        self.end_headers()
        try:
            with open(real, "rb") as f:
                shutil.copyfileobj(f, self.wfile, 1024 * 512)
        except (BrokenPipeError, ConnectionResetError):
            pass

    # -- POST ------------------------------------------------------------
    def do_POST(self):
        if not self.guard():
            return
        # A custom header can't be sent cross-site without a CORS preflight,
        # so other websites can't drive this app through your browser.
        if self.headers.get("X-Requested-With") != "ytdl":
            return self.send_json({"error": "Forbidden"}, 403)
        u = urlparse(self.path)
        body = self.read_json()

        if u.path == "/api/login":
            if time.time() < FAILED["until"]:
                return self.send_json({"error": "Too many wrong codes. Try again in a few minutes."}, 429)
            code = str(body.get("code", "")).strip()
            if code and secrets.compare_digest(code, ACCESS_CODE):
                FAILED["count"] = 0
                cookie = "ytdl_code=%s; Max-Age=31536000; Path=/; HttpOnly; SameSite=Strict" % ACCESS_CODE
                return self.send_json({"ok": True}, extra={"Set-Cookie": cookie})
            FAILED["count"] += 1
            if FAILED["count"] >= 10:
                FAILED["count"], FAILED["until"] = 0, time.time() + 300
            time.sleep(1)
            return self.send_json({"error": "Wrong code"}, 403)

        if not self.authed():
            return self.send_json({"error": "locked"}, 401)

        if u.path == "/api/info":
            url = str(body.get("url", "")).strip()
            if not re.match(r"^https?://", url):
                return self.send_json({"error": "Paste a full YouTube link (starting with https://)."}, 400)
            try:
                return self.send_json(get_info(url))
            except subprocess.TimeoutExpired:
                return self.send_json({"error": "YouTube took too long to answer. Try again."}, 504)
            except Exception as e:
                return self.send_json({"error": str(e)}, 400)

        if u.path == "/api/download":
            url = str(body.get("url", "")).strip()
            if not re.match(r"^https?://", url):
                return self.send_json({"error": "Bad link"}, 400)
            kind = str(body.get("kind", ""))
            try:
                cmd = build_cmd(url, kind, str(body.get("value", "")), bool(body.get("auto")))
            except (ValueError, TypeError) as e:
                return self.send_json({"error": str(e)}, 400)
            job = Job(kind)
            JOBS[job.id] = job
            threading.Thread(target=run_job, args=(job, cmd), daemon=True).start()
            return self.send_json({"id": job.id})

        if u.path == "/api/cancel":
            job = JOBS.get(str(body.get("id", "")))
            if job and job.proc and job.status == "running":
                job.status, job.stage = "cancelled", "Cancelled"
                job.proc.terminate()
            return self.send_json({"ok": True})

        # Actions only for the computer running the app
        if not self.is_local():
            return self.send_json({"error": "Only available on the computer running Watch Later"}, 403)
        if u.path == "/api/reveal":
            job = JOBS.get(str(body.get("id", "")))
            target = job.filepath if (job and job.filepath and os.path.exists(job.filepath)) else ""
            os.makedirs(OUT_DIR, exist_ok=True)
            reveal(target)
            return self.send_json({"ok": True})
        if u.path == "/api/quit":
            self.send_json({"ok": True})
            threading.Thread(target=HTTPD.shutdown, daemon=True).start()
            return
        return self.send_json({"error": "Not found"}, 404)


MANIFEST = {
    "name": "Watch Later", "short_name": "Watch Later", "start_url": "/",
    "display": "standalone", "background_color": "#1b1b1d", "theme_color": "#1b1b1d",
    "icons": [{"src": "/icon.png", "sizes": "512x512", "type": "image/png"}],
}

PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="Watch Later">
<meta name="theme-color" content="#1b1b1d">
<link rel="manifest" href="/manifest.webmanifest">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<link rel="icon" href="/icon.png">
<title>Watch Later</title>
<style>
:root{--bg:#1b1b1d;--card:#252528;--row:#2e2e32;--line:#38383d;--text:#f2f2f4;--muted:#a3a3ab;
--red:#c8202a;--red-h:#de2b35;--red-soft:#3d2326;--red-text:#ff7a82;--ok:#3ecf74}
*{box-sizing:border-box}
html,body{margin:0;background:var(--bg);color:var(--text);
font:16px/1.45 -apple-system,BlinkMacSystemFont,"SF Pro Text","Segoe UI",Roboto,sans-serif;-webkit-text-size-adjust:100%}
body{padding:env(safe-area-inset-top) 0 env(safe-area-inset-bottom)}
.wrap{max-width:920px;margin:0 auto;padding:28px 18px 60px}
h1{font-size:clamp(30px,6vw,54px);letter-spacing:-.03em;text-align:center;margin:8px 0 4px;font-weight:800}
.sub{text-align:center;color:var(--muted);margin:0 0 26px;font-size:17px}
.card{background:var(--card);border-radius:22px;padding:20px}
.bar{display:flex;gap:12px}
.field{flex:1;display:flex;align-items:center;gap:10px;background:var(--row);border-radius:14px;padding:0 14px;min-height:56px;min-width:0}
.field svg{flex:none;color:var(--muted)}
.field input{flex:1;min-width:0;background:none;border:0;outline:0;color:var(--text);font-size:17px;padding:14px 0}
.clear{background:none;border:0;color:var(--muted);font-size:15px;cursor:pointer;display:none;padding:8px 0;white-space:nowrap}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;border:0;border-radius:14px;cursor:pointer;
font-weight:650;font-size:17px;padding:0 22px;min-height:48px;color:#fff;background:var(--red);white-space:nowrap;text-decoration:none}
.btn:hover{background:var(--red-h)} .btn:disabled{opacity:.55;cursor:default}
.btn.big{min-height:56px;padding:0 30px;font-size:19px}
.btn.soft{background:var(--red-soft);color:var(--red-text)} .btn.soft:hover{background:#4a272b}
.btn.ghost{background:var(--row);color:var(--text)} .btn.ghost:hover{background:#37373c}
.btn.sm{min-height:38px;font-size:15px;padding:0 14px;border-radius:11px}
.hint{color:var(--muted);font-size:15px;margin:14px 2px 0}
.err{background:#3a1d20;color:#ffb3b8;border-radius:12px;padding:12px 14px;margin-top:14px;display:none}
.warn{background:#3a321b;color:#ffe2a3;border-radius:12px;padding:12px 14px;margin-bottom:14px;font-size:15px;display:none}
.loading{display:none;align-items:center;gap:12px;color:var(--muted);margin-top:18px}
.spin{width:20px;height:20px;border:3px solid #444;border-top-color:var(--red);border-radius:50%;animation:s .8s linear infinite}
@keyframes s{to{transform:rotate(360deg)}}
#result{display:none;margin-top:22px}
.media{display:flex;gap:22px}
.thumb{width:44%;flex:none;aspect-ratio:16/9;border-radius:14px;object-fit:cover;background:#111}
.meta{min-width:0;flex:1}
.chan{font-weight:600;color:var(--muted);margin-bottom:4px}
.title{font-size:22px;font-weight:700;line-height:1.25;margin:0 0 8px}
.desc{color:var(--muted);font-size:15px;white-space:pre-line;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden;overflow-wrap:anywhere}
.desc.open{display:block}
.more{background:none;border:0;color:var(--red-text);font-size:15px;padding:6px 0;cursor:pointer}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}
.chip{background:var(--row);border-radius:999px;padding:5px 12px;font-size:14px;color:#d6d6dc}
.tabs{display:flex;background:var(--row);border-radius:14px;padding:4px;margin:22px 0 14px}
.tab{flex:1;background:none;border:0;color:var(--muted);font-size:16px;font-weight:600;padding:11px 6px;border-radius:11px;cursor:pointer}
.tab.on{background:#46464c;color:var(--text)}
.tab .n{opacity:.7;margin-left:4px;font-weight:500}
.row{display:flex;align-items:center;gap:14px;background:var(--row);border-radius:16px;padding:14px 16px;margin-bottom:10px}
.row .info{flex:1;min-width:0}
.q{font-size:20px;font-weight:700;display:flex;align-items:center;flex-wrap:wrap;gap:8px}
.badge{background:#3c3c42;color:#c9c9cf;font-size:13px;font-weight:600;border-radius:999px;padding:3px 10px}
.small{color:var(--muted);font-size:14px;margin-top:2px}
.act{flex:none;display:flex;flex-direction:column;align-items:flex-end;gap:8px;min-width:170px}
.prog{width:100%;height:8px;background:#1f1f22;border-radius:9px;overflow:hidden}
.prog i{display:block;height:100%;width:0;background:var(--red);transition:width .4s}
.prog.ind i{width:35%!important;animation:ind 1.1s ease-in-out infinite}
@keyframes ind{0%{margin-left:-35%}100%{margin-left:100%}}
.status{font-size:13px;color:var(--muted);text-align:right}
.status.ok{color:var(--ok)} .status.bad{color:#ff8f96}
.btns{display:flex;gap:8px;flex-wrap:wrap;justify-content:flex-end}
.empty{color:var(--muted);text-align:center;padding:22px}
.foot{margin-top:18px;display:flex;flex-wrap:wrap;gap:10px;align-items:center;justify-content:space-between}
.panel{margin-top:16px;background:var(--card);border-radius:18px;padding:16px 18px;font-size:15px;color:#d4d4da}
.panel b{color:var(--text)} .panel code{background:var(--row);padding:2px 7px;border-radius:6px;font-size:14px;user-select:all}
.lock{max-width:380px;margin:40px auto;text-align:center}
.lock input{width:100%;text-align:center;font-size:28px;letter-spacing:.4em;background:var(--row);border:0;border-radius:14px;color:var(--text);padding:14px;margin:14px 0;outline:0}
@media (max-width:640px){
 .wrap{padding:18px 14px 50px}
 .bar{flex-direction:column}
 .btn.big{width:100%}
 .media{flex-direction:column;gap:14px}
 .thumb{width:100%}
 .row{flex-wrap:wrap}
 .act{min-width:0;width:100%;align-items:stretch}
 .act .btn{width:100%}
 .status{text-align:left}
 .btns{justify-content:stretch} .btns .btn{flex:1}
}
</style>
</head>
<body>
<div class="wrap">
 <h1>Watch Later</h1>
 <p class="sub">Save YouTube videos to watch later — any resolution.</p>

 <div id="lock" class="card lock" style="display:none">
  <div style="font-size:19px;font-weight:700">Enter access code</div>
  <div class="hint" style="margin-top:6px">It's shown on the computer running Watch Later (and in its Terminal window).</div>
  <input id="code" inputmode="numeric" autocomplete="one-time-code" maxlength="6" placeholder="••••••">
  <button class="btn big" id="unlock" style="width:100%">Unlock</button>
  <div class="err" id="lockErr"></div>
 </div>

 <div id="app" style="display:none">
  <div class="warn" id="warn"></div>
  <div class="card">
   <form class="bar" id="form">
    <label class="field">
     <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="2.5" y="5" width="19" height="14" rx="4"/><path d="M10 9.5v5l4.5-2.5z" fill="currentColor"/></svg>
     <input id="url" type="url" inputmode="url" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="https://www.youtube.com/watch?v=…">
     <button type="button" class="clear" id="clear">✕ Clear</button>
    </label>
    <button class="btn big" id="go" type="submit">
     <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M12 4v11m0 0-4.5-4.5M12 15l4.5-4.5M5 19.5h14"/></svg>
     <span>Get video</span>
    </button>
   </form>
   <div class="hint">Works with videos, Shorts and YouTube Music links.</div>
   <div class="err" id="err"></div>
   <div class="loading" id="loading"><div class="spin"></div><span>Getting video details…</span></div>

   <div id="result">
    <div class="media">
     <img class="thumb" id="thumb" alt="" referrerpolicy="no-referrer" onerror="this.style.visibility='hidden'" onload="this.style.visibility='visible'">
     <div class="meta">
      <div class="chan" id="chan"></div>
      <h2 class="title" id="title"></h2>
      <div class="desc" id="desc"></div>
      <button class="more" id="more">Show more</button>
      <div class="chips" id="chips"></div>
     </div>
    </div>
    <div class="tabs" id="tabs">
     <button class="tab on" data-tab="video">Video<span class="n" id="nv"></span></button>
     <button class="tab" data-tab="audio">Audio<span class="n" id="na"></span></button>
     <button class="tab" data-tab="subs">Subtitles<span class="n" id="ns"></span></button>
    </div>
    <div id="rows"></div>
    <div class="foot">
     <button class="btn ghost sm" id="again">🔗 Download another video</button>
     <span class="small" id="saved"></span>
    </div>
   </div>
  </div>

  <div class="panel" id="macPanel" style="display:none"></div>
  <div class="panel" id="phonePanel" style="display:none">
   After a download finishes, tap <b>Save to iPhone</b>. Safari puts the file in <b>Files › Downloads</b>.
   To get a video into Photos, open it in Files, tap Share, then <b>Save Video</b>.
  </div>
 </div>
</div>

<script>
const $ = s => document.querySelector(s);
let STATUS = null, INFO = null, TAB = 'video';
const JOBS = {};   // rowKey -> {id, data}

async function api(path, body) {
  const opt = {method: body === undefined ? 'GET' : 'POST', headers: {'X-Requested-With': 'ytdl'}};
  if (body !== undefined) { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
  const r = await fetch(path, opt);
  let d = {}; try { d = await r.json(); } catch (e) {}
  if (r.status === 401 && d.error === 'locked') { showLock(); throw new Error('locked'); }
  if (!r.ok || d.error) throw new Error(d.error || ('Error ' + r.status));
  return d;
}
const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function num(n) {
  if (n == null) return '';
  const f = (v, s) => (Math.round(v * 10) / 10).toString().replace(/\.0$/, '') + s;
  if (n >= 1e9) return f(n / 1e9, 'B'); if (n >= 1e6) return f(n / 1e6, 'M'); if (n >= 1e3) return f(n / 1e3, 'K');
  return String(n);
}
function dur(s) {
  s = Math.round(s || 0); const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), x = s % 60;
  return (h ? h + ':' + String(m).padStart(2, '0') : m) + ':' + String(x).padStart(2, '0');
}
function size(b) {
  if (!b) return '';
  const mb = b / 1048576;
  return mb >= 1024 ? (mb / 1024).toFixed(2) + ' GB' : mb.toFixed(mb < 10 ? 2 : 1) + ' MB';
}
const ICON_DL = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M12 4v11m0 0-4.5-4.5M12 15l4.5-4.5M5 19.5h14"/></svg>';

function showLock() { $('#app').style.display = 'none'; $('#lock').style.display = 'block'; setTimeout(() => $('#code').focus(), 50); }
function showApp() { $('#lock').style.display = 'none'; $('#app').style.display = 'block'; }

async function init() {
  STATUS = await fetch('/api/status').then(r => r.json());
  if (!STATUS.authed) return showLock();
  showApp();
  const w = [];
  if (!STATUS.ytdlp) w.push('<b>yt-dlp isn’t installed</b> on this computer, so nothing can be downloaded yet. See the README.');
  if (!STATUS.ffmpeg) w.push('<b>ffmpeg isn’t installed</b>, so only low resolutions (usually 360p) are available.');
  if (!STATUS.jsruntime) w.push('<b>Deno isn’t installed</b>, so YouTube may hide HD formats or refuse downloads.');
  if (w.length && STATUS.local) { $('#warn').innerHTML = w.join('<br>') + '<br>Fix: run <code>' + (STATUS.os === 'windows' ? 'winget install yt-dlp.yt-dlp Gyan.FFmpeg DenoLand.Deno' : 'brew install yt-dlp ffmpeg deno') + '</code> in Terminal, then restart the app.'; $('#warn').style.display = 'block'; }
  if (STATUS.local) {
    const urls = STATUS.phone_urls.map(u => '<code>' + esc(u) + '</code>').join(' or ');
    $('#macPanel').innerHTML =
      '<b>📱 Use it on your iPhone.</b> On the same Wi-Fi, open ' + (urls || 'this computer’s address') +
      ' in Safari and enter code <code>' + esc(STATUS.code) + '</code>. Then tap Share › <b>Add to Home Screen</b>.' +
      '<div class="foot" style="margin-top:12px"><span class="small">Files are saved to ' + esc(STATUS.out_dir) + '</span>' +
      '<span class="btns"><button class="btn ghost sm" id="openDir">Open folder</button><button class="btn ghost sm" id="quit">Quit app</button></span></div>';
    $('#macPanel').style.display = 'block';
    $('#openDir').onclick = () => api('/api/reveal', {});
    $('#quit').onclick = async () => { if (confirm('Quit Watch Later? Any running downloads will stop.')) { await api('/api/quit', {}); document.body.innerHTML = '<p class="sub" style="margin-top:80px">Watch Later has stopped. You can close this tab.</p>'; } };
  } else {
    $('#phonePanel').style.display = 'block';
  }
  const shared = new URLSearchParams(location.search).get('url');
  if (shared) { $('#url').value = shared; syncClear(); fetchInfo(); }
}

$('#unlock').onclick = async () => {
  $('#lockErr').style.display = 'none';
  try { await api('/api/login', {code: $('#code').value}); init(); }
  catch (e) { $('#lockErr').textContent = e.message; $('#lockErr').style.display = 'block'; }
};
$('#code').addEventListener('keydown', e => { if (e.key === 'Enter') $('#unlock').click(); });

function syncClear() { $('#clear').style.display = $('#url').value ? 'block' : 'none'; }
$('#url').addEventListener('input', syncClear);
$('#clear').onclick = () => { $('#url').value = ''; syncClear(); $('#url').focus(); };
$('#again').onclick = () => { $('#result').style.display = 'none'; $('#url').value = ''; syncClear(); $('#url').focus(); window.scrollTo({top: 0, behavior: 'smooth'}); };
$('#form').onsubmit = e => { e.preventDefault(); fetchInfo(); };
$('#more').onclick = () => { const d = $('#desc'); d.classList.toggle('open'); $('#more').textContent = d.classList.contains('open') ? 'Show less' : 'Show more'; };
document.querySelectorAll('.tab').forEach(t => t.onclick = () => { TAB = t.dataset.tab; document.querySelectorAll('.tab').forEach(x => x.classList.toggle('on', x === t)); renderRows(); });

async function fetchInfo() {
  const url = $('#url').value.trim();
  if (!url) return $('#url').focus();
  $('#err').style.display = 'none'; $('#result').style.display = 'none';
  $('#loading').style.display = 'flex'; $('#go').disabled = true;
  try {
    INFO = await api('/api/info', {url});
    for (const k in JOBS) delete JOBS[k];
    renderInfo();
  } catch (e) {
    if (e.message !== 'locked') { $('#err').textContent = e.message; $('#err').style.display = 'block'; }
  } finally { $('#loading').style.display = 'none'; $('#go').disabled = false; }
}

function renderInfo() {
  $('#thumb').src = INFO.thumbnail || '';
  $('#chan').textContent = INFO.channel;
  $('#title').textContent = INFO.title;
  $('#desc').textContent = INFO.description; $('#desc').classList.remove('open');
  $('#more').style.display = INFO.description.length > 160 ? 'inline' : 'none'; $('#more').textContent = 'Show more';
  const chips = [];
  if (INFO.duration) chips.push('🕒 ' + dur(INFO.duration));
  if (INFO.views != null) chips.push('👁 ' + num(INFO.views));
  if (INFO.likes != null) chips.push('♡ ' + num(INFO.likes));
  if (INFO.comments != null) chips.push('💬 ' + num(INFO.comments));
  $('#chips').innerHTML = chips.map(c => '<span class="chip">' + esc(c) + '</span>').join('');
  $('#nv').textContent = INFO.video.length; $('#na').textContent = INFO.audio.length; $('#ns').textContent = INFO.subs.length;
  TAB = 'video'; document.querySelectorAll('.tab').forEach(x => x.classList.toggle('on', x.dataset.tab === 'video'));
  renderRows();
  $('#result').style.display = 'block';
}

function items() {
  if (TAB === 'video') return INFO.video.map(v => ({
    key: 'v' + v.height, req: {kind: 'video', value: v.height},
    q: v.p + 'p', badge: v.tag + (v.fps > 30 ? ' · ' + v.fps + 'fps' : ''),
    small: ['MP4', v.codec, size(v.size)].filter(Boolean).join(' · ') + (v.codec !== 'H.264' ? ' — may need VLC to play' : '')}));
  if (TAB === 'audio') return INFO.audio.map(a => ({
    key: 'a' + a.id, req: {kind: 'audio', value: a.id}, q: a.label, badge: a.note,
    small: (a.id === 'mp3' ? '≈ ' : '') + (size(a.size) || '')}));
  return INFO.subs.map(s => ({
    key: 's' + s.lang, req: {kind: 'subs', value: s.lang, auto: s.auto}, q: s.name, badge: s.lang, small: 'SRT subtitle file'}));
}

function renderRows() {
  const list = items();
  if (!list.length) { $('#rows').innerHTML = '<div class="empty">Nothing available here for this video.</div>'; return; }
  $('#rows').innerHTML = list.map((it, i) =>
    '<div class="row" id="row-' + it.key + '"><div class="info"><div class="q">' + esc(it.q) +
    (it.badge ? '<span class="badge">' + esc(it.badge) + '</span>' : '') + '</div><div class="small">' + esc(it.small) +
    '</div></div><div class="act" data-i="' + i + '"></div></div>').join('');
  list.forEach((it, i) => paint(it, i === 0));
}

function paint(it, primary) {
  const box = document.querySelector('#row-' + CSS.escape(it.key) + ' .act');
  if (!box) return;
  const j = JOBS[it.key];
  if (!j) {
    box.innerHTML = '<button class="btn sm ' + (primary ? '' : 'soft') + '">' + ICON_DL + 'Download</button>';
    box.querySelector('button').onclick = () => start(it);
    return;
  }
  const d = j.data || {status: 'running', stage: 'Starting…', percent: 0};
  if (d.status === 'running') {
    const ind = !d.percent || /Merging|Converting|Finishing|Adding|subtitles/i.test(d.stage);
    const bits = [d.stage]; if (!ind) bits.push(d.percent.toFixed(0) + '%'); if (d.speed) bits.push(d.speed); if (d.eta) bits.push(d.eta + ' left');
    box.innerHTML = '<div class="prog' + (ind ? ' ind' : '') + '"><i style="width:' + d.percent + '%"></i></div>' +
      '<div class="status">' + esc(bits.join(' · ')) + '</div><div class="btns"><button class="btn ghost sm">Cancel</button></div>';
    box.querySelector('button').onclick = () => api('/api/cancel', {id: j.id}).catch(() => {});
  } else if (d.status === 'done') {
    const save = STATUS.local
      ? '<button class="btn ghost sm" data-a="reveal">' + (STATUS.os === 'mac' ? 'Show in Finder' : 'Show in folder') + '</button>'
      : '<a class="btn sm" href="/api/file?id=' + encodeURIComponent(j.id) + '" download>' + ICON_DL + 'Save to iPhone</a>';
    box.innerHTML = '<div class="status ok">✓ ' + esc(d.filename || 'Saved') + '</div><div class="btns">' + save +
      '<button class="btn ghost sm" data-a="again">Again</button></div>';
    const r = box.querySelector('[data-a=reveal]'); if (r) r.onclick = () => api('/api/reveal', {id: j.id});
    box.querySelector('[data-a=again]').onclick = () => { delete JOBS[it.key]; paint(it, primary); };
  } else {
    box.innerHTML = '<div class="status bad">' + esc(d.status === 'cancelled' ? 'Cancelled' : (d.error || 'Failed')) + '</div>' +
      '<div class="btns"><button class="btn soft sm">Try again</button></div>';
    box.querySelector('button').onclick = () => start(it);
  }
}

async function start(it) {
  JOBS[it.key] = {id: null, data: null}; paint(it);
  try {
    const r = await api('/api/download', Object.assign({url: INFO.url}, it.req));
    JOBS[it.key].id = r.id; poll(it);
  } catch (e) { JOBS[it.key].data = {status: 'error', error: e.message}; paint(it); }
}

async function poll(it) {
  const j = JOBS[it.key]; if (!j || !j.id) return;
  try { j.data = await api('/api/job?id=' + encodeURIComponent(j.id)); } catch (e) { j.data = {status: 'error', error: e.message}; }
  if (JOBS[it.key] !== j) return;
  paint(it, document.querySelector('#row-' + CSS.escape(it.key) + ' .act')?.dataset.i === '0');
  if (j.data.status === 'running') setTimeout(() => poll(it), 700);
}

init().catch(e => { document.body.innerHTML = '<p class="sub" style="margin-top:80px">Can’t reach Watch Later on your computer. Is it running?</p>'; });
</script>
</body>
</html>
"""


INSTALL_CMD = ("winget install yt-dlp.yt-dlp Gyan.FFmpeg DenoLand.Deno" if IS_WIN
               else "brew install yt-dlp ffmpeg deno")


def windows_daily_update():
    """Keep yt-dlp current on Windows (the Mac launcher does this with Homebrew)."""
    stamp = os.path.expanduser("~/.watch-later-updated")
    try:
        if time.time() - os.path.getmtime(stamp) < 86400:
            return
    except OSError:
        pass
    if shutil.which("winget"):
        print("  Checking for yt-dlp updates...")
        try:
            subprocess.run(["winget", "upgrade", "--id", "yt-dlp.yt-dlp", "-e", "--silent",
                            "--accept-source-agreements", "--accept-package-agreements"],
                           capture_output=True, timeout=300)
        except Exception:
            pass
    try:
        open(stamp, "a").close()
        os.utime(stamp, None)
    except OSError:
        pass


def main():
    global HTTPD
    if IS_WIN and YTDLP:
        windows_daily_update()
    print("\n  Watch Later")
    print("  -------------")
    if not YTDLP:
        print("  yt-dlp isn't installed. In Terminal run:\n\n      %s\n" % INSTALL_CMD)
    if not FFMPEG:
        print("  Note: ffmpeg not found - only low resolutions will be offered.")
    if not (DENO or NODE):
        print("  Note: Deno not found - YouTube may hide HD formats. Run: %s" % INSTALL_CMD)
    os.makedirs(OUT_DIR, exist_ok=True)
    try:
        HTTPD = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    except OSError:
        print("  It's already running - opening it in your browser.")
        webbrowser.open("http://localhost:%d" % PORT)
        return
    HTTPD.daemon_threads = True
    print("  On this computer: http://localhost:%d" % PORT)
    for u in phone_urls():
        print("  On iPhone:        %s" % u)
    print("  Access code:      %s" % ACCESS_CODE)
    print("  Saving to:        %s" % OUT_DIR)
    print("\n  Leave this window open while you use it. Press Ctrl+C to stop.\n")
    if "--no-browser" not in sys.argv:
        threading.Timer(0.7, lambda: webbrowser.open("http://localhost:%d" % PORT)).start()
    try:
        HTTPD.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        for j in JOBS.values():
            if j.proc and j.proc.poll() is None:
                j.proc.terminate()
        print("  Stopped.")


if __name__ == "__main__":
    main()
