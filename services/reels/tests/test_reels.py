import json
from pathlib import Path

import pytest
from axiom_reels import reels


def _spec(tmp_path: Path, **kw: object) -> Path:
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"slides": [{"title": "a"}], "seconds_per_slide": 3, **kw}))
    return p


def test_load_spec_rejects_too_short_and_empty(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="duration"):
        reels.load_spec(_spec(tmp_path, seconds_per_slide=2))
    with pytest.raises(ValueError, match="at least one"):
        reels.load_spec(_spec(tmp_path, slides=[]))


def test_load_spec_rejects_long_caption_and_resolves_images(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="caption"):
        reels.load_spec(_spec(tmp_path, caption="x" * 2201))
    s = reels.load_spec(_spec(tmp_path, slides=[{"image": "pic.png"}]))
    assert s["slides"][0]["image"] == str((tmp_path / "pic.png").resolve())


def test_post_caption_joins_hashtags() -> None:
    assert reels.post_caption({"caption": " hi ", "hashtags": ["a", "#b"]}) == "hi\n\n#a #b"
    assert reels.post_caption({}) == ""


def test_ffmpeg_cmd_meets_reels_spec() -> None:
    cmd = reels.ffmpeg_cmd("ffmpeg", [Path("a.png"), Path("b.png")], 3, Path("o.mp4"))
    s = " ".join(cmd)
    for flag in ("libx264", "yuv420p", "+cgop", "+faststart", "aac", "48000", "128k"):
        assert flag in s
    assert "concat=n=2" in s and cmd[-1] == "o.mp4"
    assert cmd[cmd.index("-map") + 3] == "2:a"  # audio input sits after both slides


def test_graph_calls_sequence_and_no_token() -> None:
    calls = reels.graph_calls("123", "https://cdn.example/v.mp4", "cap", share_to_feed=False)
    assert [c["step"] for c in calls] == ["quota", "create", "status", "publish"]
    create = calls[1]
    assert create["url"].endswith("/123/media") and create["method"] == "POST"
    assert create["params"]["media_type"] == "REELS"
    assert create["params"]["share_to_feed"] == "false"
    assert calls[3]["url"].endswith("/123/media_publish")
    assert "access_token" not in json.dumps(calls)
    assert all(c["url"].startswith("https://graph.instagram.com/v27.0/") for c in calls)


def test_graph_calls_requires_public_https() -> None:
    with pytest.raises(ValueError):
        reels.graph_calls("1", "file:///tmp/v.mp4", "c")


def test_quota_left_uses_live_config_else_fallback() -> None:
    live = {"data": [{"quota_usage": 2, "config": {"quota_total": 100}}]}
    assert reels.quota_left(live) == 98
    assert reels.quota_left({"data": [{"quota_usage": 50}]}) == 0


@pytest.mark.parametrize(
    "code,want",
    [("FINISHED", "publish"), ("IN_PROGRESS", "wait"), ("ERROR", "fail"),
     ("EXPIRED", "fail"), ("PUBLISHED", "fail"), ("", "fail")],
)  # fmt: skip
def test_next_status_action(code: str, want: str) -> None:
    assert reels.next_status_action(code) == want


def test_dry_run_prints_calls_with_token_placeholder(capsys: pytest.CaptureFixture[str]) -> None:
    calls = reels.graph_calls("123", "https://cdn.example/v.mp4", "a b&c")
    assert reels.publish(calls, live=False) is None
    out = capsys.readouterr().out
    assert "DRY RUN" in out and "$IG_ACCESS_TOKEN" in out
    assert "--data-urlencode 'caption=a b&c'" in out


def test_compose_is_9x16(tmp_path: Path) -> None:
    from PIL import Image

    pic = tmp_path / "p.png"
    Image.new("RGB", (2000, 500), (255, 0, 0)).save(pic)
    img = reels.compose({"title": "t", "image": str(pic), "text": "x"})
    assert img.size == (1080, 1920)
    assert img.getpixel((540, 1920 // 2 - 120)) == (255, 0, 0)  # image centred, scaled to fit


def test_check_spec_keeps_images_inside_media_root(tmp_path: Path) -> None:
    media = tmp_path / "m"
    media.mkdir()
    ok = reels.check_spec({"slides": [{"image": "a.png"}]}, media, media)
    assert ok["slides"][0]["image"] == str((media / "a.png").resolve())
    for bad in ("../a.png", "/etc/hosts"):
        with pytest.raises(ValueError, match="outside the media folder"):
            reels.check_spec({"slides": [{"image": bad}]}, media, media)
