import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from axiom_api.app import Services, build_services, create_app
from axiom_core.db import migrate
from axiom_core.session import VerifiedClaims
from axiom_core.tenancy import Role
from fastapi.testclient import TestClient

SPEC = {"slides": [{"title": "t", "text": "x"}], "caption": "hi", "hashtags": ["nse"]}
URL = "https://cdn.example/v.mp4"


@pytest.fixture
def desk(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Services]:
    monkeypatch.delenv("REELS_MEDIA_DIR", raising=False)
    monkeypatch.setenv("REELS_OUT_DIR", str(tmp_path / "out"))
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    migrate(conn)
    svc = build_services(conn, lambda: 1_000_000.0)
    svc.directory.bootstrap_admin("desk", "ada")
    svc.directory.grant(svc.directory.principal("desk", "ada"), "desk", "ana", Role.ANALYST)
    yield svc
    conn.close()


def http(svc: Services) -> TestClient:
    token = svc.sessions.sign_in(
        VerifiedClaims(
            subject="ana", tenant_id="desk", amr=("mfa",), display_name="ana", auth_time=None
        )
    )
    return TestClient(create_app(svc), headers={"Authorization": f"Bearer {token}"})


def test_agent_gets_plan_and_render_but_no_live_post(desk: Services) -> None:
    tools = {
        str(t["name"]) for t in desk.registry.tool_list() if str(t["name"]).startswith("reels")
    }
    assert tools == {"reels_plan", "reels_render"}


def test_plan_is_dry_run_with_token_placeholder(desk: Services) -> None:
    r = http(desk).post("/capabilities/reels_plan", json={**SPEC, "video_url": URL})
    assert r.status_code == 200, r.text
    value = r.json()["value"]
    assert len(value["calls"]) == 4 and all("$IG_ACCESS_TOKEN" in x for x in value["calls"])
    assert "media_type=REELS" in value["calls"][1]
    assert value["calls"][3].endswith('/media_publish"')
    assert value["caption"] == "hi\n\n#nse"


@pytest.mark.parametrize(
    "body",
    [
        {**SPEC, "video_url": "http://cdn.example/v.mp4"},  # not https
        {**SPEC, "video_url": URL, "seconds_per_slide": 2},  # under 3s
        {**SPEC, "video_url": URL, "caption": "x" * 2201},
        {"slides": [], "video_url": URL},
    ],
)
def test_plan_rejects_specs_outside_reels_limits(desk: Services, body: dict[str, object]) -> None:
    assert http(desk).post("/capabilities/reels_plan", json=body).status_code == 422


def test_image_slides_refused_without_media_dir(desk: Services) -> None:
    body = {"slides": [{"image": "/etc/hosts"}], "video_url": URL}
    assert http(desk).post("/capabilities/reels_render", json=body).status_code == 403


def test_image_outside_media_dir_refused(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    media = tmp_path / "media"
    media.mkdir()
    monkeypatch.setenv("REELS_MEDIA_DIR", str(media))
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    migrate(conn)
    svc = build_services(conn, lambda: 1_000_000.0)
    svc.directory.bootstrap_admin("desk", "ana")
    r = http(svc).post(
        "/capabilities/reels_plan", json={"slides": [{"image": "../x.png"}], "video_url": URL}
    )
    assert r.status_code == 403 and "outside the media folder" in r.text
    conn.close()


def test_render_writes_an_mp4(desk: Services, tmp_path: Path) -> None:
    r = http(desk).post("/capabilities/reels_render", json=SPEC)
    assert r.status_code == 200, r.text
    out = Path(r.json()["value"]["path"])
    assert out.parent == tmp_path / "out" and out.stat().st_size > 1000
    assert r.json()["value"]["seconds"] == 3


def test_api_render_is_capped_but_plan_is_not(desk: Services) -> None:
    long = {"slides": [{"title": "t"}] * 31, "seconds_per_slide": 3}  # 93s > 90s cap
    c = http(desk)
    r = c.post("/capabilities/reels_render", json=long)
    assert r.status_code == 422 and "use the CLI" in r.text
    assert c.post("/capabilities/reels_plan", json={**long, "video_url": URL}).status_code == 200


def test_broken_image_gives_a_clear_refusal_not_a_500(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    media = tmp_path / "media"
    media.mkdir()
    (media / "bad.png").write_text("not a png")
    monkeypatch.setenv("REELS_MEDIA_DIR", str(media))
    monkeypatch.setenv("REELS_OUT_DIR", str(tmp_path / "out"))
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    migrate(conn)
    svc = build_services(conn, lambda: 1_000_000.0)
    svc.directory.bootstrap_admin("desk", "ada")
    svc.directory.grant(svc.directory.principal("desk", "ada"), "desk", "ana", Role.ANALYST)
    r = http(svc).post("/capabilities/reels_render", json={"slides": [{"image": "bad.png"}]})
    assert r.status_code == 403 and "render failed" in r.text
    conn.close()


def test_api_render_refuses_a_flood_of_tiny_slides(desk: Services) -> None:
    c = http(desk)
    flood = {"slides": [{"text": "x"}] * 9000, "seconds_per_slide": 0.01}  # 90s, 9000 frames
    assert c.post("/capabilities/reels_render", json=flood).status_code == 422
    huge = {"slides": [{"text": "x" * 200_000}]}
    assert c.post("/capabilities/reels_render", json=huge).status_code == 422


def test_hung_ffmpeg_is_killed_and_refused(
    desk: Services, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from axiom_reels import reels

    hang = tmp_path / "ffmpeg"
    hang.write_text("#!/bin/sh\nexec sleep 30\n")  # a real child process that never finishes
    hang.chmod(0o755)
    monkeypatch.setattr(reels, "find_ffmpeg", lambda: str(hang))
    monkeypatch.setattr(reels, "FFMPEG_TIMEOUT_S", 0.5)
    r = http(desk).post("/capabilities/reels_render", json=SPEC)
    assert r.status_code == 403 and "TimeoutExpired" in r.text
