"""Instagram Reels: render a 9:16 MP4 from slides, publish via the Instagram Graph API.

Usage + API facts with sources: services/reels/README.md.
Publish is dry-run unless --live AND IG_USER_ID + IG_ACCESS_TOKEN are set.
The token is only ever sent as a header, never printed.
"""

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1080, 1920, 30
GRAPH = (
    "https://graph.instagram.com/v27.0"  # Instagram API with Instagram Login (no FB Page needed)
)
MIN_S, MAX_S, MAX_BYTES = 3, 15 * 60, 300 * 1024 * 1024  # Reels spec, ig-user/media reference
QUOTA_FALLBACK = 50  # docs disagree (50 vs 100 / 24h); trust the live config, else the lower number
POLL_EVERY_S, POLL_MAX_S = 60, 300  # docs: once per minute, no more than 5 minutes
FFMPEG_TIMEOUT_S = 120  # a 90s API reel encodes in well under this; the CLI shares it
CAPTION_MAX = 2200  # UNVERIFIED: not stated on the pages read; widely cited app limit
BG, FG, ACCENT = (11, 13, 16), (236, 238, 240), (120, 200, 160)


# ---------- pure parts ----------


def load_spec(path: str | Path) -> dict[str, Any]:
    return check_spec(json.loads(Path(path).read_text()), Path(path).parent)


def check_spec(spec: dict[str, Any], base: Path, media_root: Path | None = None) -> dict[str, Any]:
    """Check Reels limits and resolve image paths; with media_root, images must sit inside it."""
    slides: list[dict[str, Any]] = spec.get("slides") or []
    if not slides:
        raise ValueError("spec needs at least one slide")
    secs = float(spec.get("seconds_per_slide", 3))
    total = secs * len(slides)
    if not MIN_S <= total <= MAX_S:
        raise ValueError(f"duration {total}s outside Reels range {MIN_S}-{MAX_S}s")
    cap = post_caption(spec)
    if len(cap) > CAPTION_MAX:
        raise ValueError(f"caption {len(cap)} chars > {CAPTION_MAX}")
    root = media_root.resolve() if media_root else None
    for s in slides:
        if s.get("image"):
            img = (base / str(s["image"])).resolve()
            if root and not img.is_relative_to(root):
                raise ValueError(f"image {s['image']!r} is outside the media folder")
            s["image"] = str(img)
    return spec


def post_caption(spec: dict[str, Any]) -> str:
    tags = " ".join("#" + t.lstrip("#") for t in spec.get("hashtags", []))
    return "\n\n".join(p for p in (spec.get("caption", "").strip(), tags) if p)


def ffmpeg_cmd(ffmpeg: str, frames: list[Path], secs: float, out: Path) -> list[str]:
    """Slides -> MP4 in Reels spec: H.264 yuv420p closed GOP, faststart, silent 48k AAC."""
    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
    for f in frames:
        cmd += ["-loop", "1", "-framerate", str(FPS), "-t", str(secs), "-i", str(f)]
    cmd += ["-f", "lavfi", "-t", str(secs * len(frames)), "-i", "anullsrc=r=48000:cl=stereo"]
    concat = "".join(f"[{i}:v]" for i in range(len(frames))) + f"concat=n={len(frames)}:v=1:a=0[v]"
    cmd += [
        "-filter_complex", concat, "-map", "[v]", "-map", f"{len(frames)}:a",
        "-c:v", "libx264", "-profile:v", "high", "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-g", str(FPS * 2), "-flags", "+cgop", "-maxrate", "20M", "-bufsize", "40M", "-crf", "20",
        "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart", "-shortest", str(out),
    ]  # fmt: skip
    return cmd


def graph_calls(
    ig_user_id: str, video_url: str, caption: str, share_to_feed: bool = True
) -> list[dict[str, Any]]:
    """Exact request sequence. Token goes in the Authorization header, never in URL or body."""
    if not video_url.startswith("https://"):
        raise ValueError("video_url must be a public https URL (Meta cURLs it)")
    return [
        {"step": "quota", "method": "GET", "url": f"{GRAPH}/{ig_user_id}/content_publishing_limit",
         "params": {"fields": "quota_usage,config"}},
        {"step": "create", "method": "POST", "url": f"{GRAPH}/{ig_user_id}/media",
         "params": {"media_type": "REELS", "video_url": video_url, "caption": caption,
                    "share_to_feed": "true" if share_to_feed else "false"}},
        {"step": "status", "method": "GET", "url": f"{GRAPH}/<IG_CONTAINER_ID>",
         "params": {"fields": "status_code"}},
        {"step": "publish", "method": "POST", "url": f"{GRAPH}/{ig_user_id}/media_publish",
         "params": {"creation_id": "<IG_CONTAINER_ID>"}},
    ]  # fmt: skip


def quota_left(resp: dict[str, Any]) -> int:
    data: dict[str, Any] = (resp.get("data") or [resp])[0]
    config: dict[str, Any] = data.get("config") or {}
    total = config.get("quota_total", QUOTA_FALLBACK)
    return int(total) - int(data.get("quota_usage", 0))


def next_status_action(status_code: str) -> str:
    """'publish' | 'wait' | 'fail' for a container status_code."""
    if status_code == "FINISHED":
        return "publish"
    if status_code == "IN_PROGRESS":
        return "wait"
    return "fail"  # ERROR, EXPIRED, PUBLISHED (already used), unknown


def as_curl(call: dict[str, Any]) -> str:
    url, p = call["url"], call["params"]
    auth = '-H "Authorization: Bearer $IG_ACCESS_TOKEN"'
    if call["method"] == "GET":
        return f'curl -s {auth} "{url}?{urllib.parse.urlencode(p)}"'
    return (
        f"curl -s -X POST {auth} "
        + " ".join(f"--data-urlencode {shlex.quote(f'{k}={v}')}" for k, v in p.items())
        + f' "{url}"'
    )


# ---------- render ----------


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for f in (
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ):
        if Path(f).exists():
            return ImageFont.truetype(f, size)
    return ImageFont.load_default(size)


def compose(slide: dict[str, Any]) -> Image.Image:
    canvas = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(canvas)
    if title := slide.get("title"):
        d.text(
            (80, 160), "\n".join(textwrap.wrap(title, 18)), font=_font(96), fill=ACCENT, spacing=16
        )
    if img := slide.get("image"):
        src = Image.open(img).convert("RGB")
        src.thumbnail((W - 80, int(H * 0.62)))  # keep aspect, fit inside the safe middle band
        canvas.paste(src, ((W - src.width) // 2, (H - src.height) // 2 - 120))
    if text := slide.get("text"):
        lines = "\n".join(textwrap.wrap(text, 26))
        y = H - 520 if slide.get("image") else 640
        d.multiline_text((80, y), lines, font=_font(64), fill=FG, spacing=18)
    return canvas


def find_ffmpeg() -> str:
    if p := shutil.which("ffmpeg"):
        return p
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def render(spec: dict[str, Any], out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    secs = float(spec.get("seconds_per_slide", 3))
    with tempfile.TemporaryDirectory() as tmp:
        frames: list[Path] = []
        for i, s in enumerate(spec["slides"]):
            f = Path(tmp) / f"s{i:03d}.png"
            compose(s).save(f)
            frames.append(f)
        # a hung ffmpeg would otherwise block the API's event loop for good
        subprocess.run(
            ffmpeg_cmd(find_ffmpeg(), frames, secs, out), check=True, timeout=FFMPEG_TIMEOUT_S
        )
    if out.stat().st_size > MAX_BYTES:
        raise ValueError(f"{out} exceeds 300MB Reels limit")
    return out


# ---------- publish ----------


def _http(call: dict[str, Any], token: str) -> dict[str, Any]:
    url, body = call["url"], urllib.parse.urlencode(call["params"]).encode()
    if call["method"] == "GET":
        url, body = f"{url}?{body.decode()}", None
    req = urllib.request.Request(
        url, data=body, method=call["method"], headers={"Authorization": f"Bearer {token}"}
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:  # Graph error body is JSON and holds no token
        raise RuntimeError(f"{call['step']} failed {e.code}: {e.read().decode()[:500]}") from e


def publish(calls: list[dict[str, Any]], live: bool) -> str | None:
    if not live:
        print("DRY RUN (add --live to post). Calls in order:")
        for c in calls:
            print(f"# {c['step']}\n{as_curl(c)}")
        print(f"# poll status every {POLL_EVERY_S}s up to {POLL_MAX_S}s; publish only on FINISHED")
        return None
    token = os.environ.get("IG_ACCESS_TOKEN")
    if not token:
        raise SystemExit("IG_ACCESS_TOKEN not set")
    quota, create, status, pub = calls
    if (left := quota_left(_http(quota, token))) <= 0:
        raise SystemExit("publishing quota exhausted for this 24h window")
    print(f"quota left: {left}")
    cid = _http(create, token)["id"]
    print(f"container: {cid}")
    status["url"] = status["url"].replace("<IG_CONTAINER_ID>", cid)
    deadline = time.monotonic() + POLL_MAX_S
    while True:
        code = _http(status, token).get("status_code", "")
        print(f"status: {code}")
        action = next_status_action(code)
        if action == "publish":
            break
        if action == "fail" or time.monotonic() > deadline:
            raise SystemExit(f"container not publishable: {code}")
        time.sleep(POLL_EVERY_S)
    pub["params"]["creation_id"] = cid
    media = _http(pub, token)
    print(f"published media id: {media['id']}")
    return str(media["id"])


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="reels")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("render")
    r.add_argument("spec")
    r.add_argument("out")
    p = sub.add_parser("publish")
    p.add_argument("--spec", required=True, help="for the caption + hashtags")
    p.add_argument("--video-url", required=True, help="public https URL of the rendered MP4")
    p.add_argument("--no-feed", action="store_true", help="Reels tab only")
    p.add_argument("--live", action="store_true", help="REALLY post. Default is dry-run.")
    a = ap.parse_args(argv)
    spec = load_spec(a.spec)
    if a.cmd == "render":
        print(render(spec, Path(a.out)))
        return
    ig = os.environ.get("IG_USER_ID") or ("" if a.live else "<IG_USER_ID>")
    if not ig:
        raise SystemExit("IG_USER_ID not set")
    publish(graph_calls(ig, a.video_url, post_caption(spec), not a.no_feed), a.live)


if __name__ == "__main__":
    main(sys.argv[1:])
