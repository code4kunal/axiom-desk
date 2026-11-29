"""Reels in the capability registry: plan (dry-run Graph calls) and render, on every surface.

The live post is deliberately NOT a capability: it is outward-facing and stays a person's CLI act
(`axiom-reels publish --live`). Registering it would also make the parity suite call it.
"""

import hashlib
import json
import subprocess
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from axiom_core.authz import Action, Forbidden
from axiom_core.envelope import HandlerResult, JsonValue, Source
from axiom_core.registry import ALL_BINDINGS, CallContext, Capability
from pydantic import BaseModel, Field, model_validator
from pydantic_core import PydanticCustomError

from axiom_reels import reels

SOURCE = (Source("reel-spec", "public"),)


class Slide(BaseModel):
    # caps bound the compose work per request (a slide is text drawn on one 1080x1920 frame)
    title: str | None = Field(None, max_length=120)
    image: str | None = Field(None, description="path inside the media folder")
    text: str | None = Field(None, max_length=400)


class ReelSpec(BaseModel):
    slides: list[Slide] = Field(min_length=1)
    seconds_per_slide: float = 3
    caption: str = ""
    hashtags: list[str] = Field(default=[], max_length=30)

    @model_validator(mode="after")
    def _reels_limits(self) -> "ReelSpec":
        try:  # duration + caption; a plain ValueError would leak an unserialisable ctx into the 422
            reels.check_spec(self.model_dump(), Path("."))
        except ValueError as err:
            raise PydanticCustomError("reels_limits", "{reason}", {"reason": str(err)}) from err
        return self


class PlanInput(ReelSpec):
    video_url: str = Field(pattern=r"^https://", description="public https URL of the MP4")
    share_to_feed: bool = True


# Renders run inside the request and block the API meanwhile; longer reels go through the CLI.
RENDER_MAX_S = 90
RENDER_MIN_SLIDE_S = 1.0


class RenderInput(ReelSpec):
    @model_validator(mode="after")
    def _short_enough(self) -> "RenderInput":
        if self.seconds_per_slide * len(self.slides) > RENDER_MAX_S:
            raise PydanticCustomError(
                "render_too_long",
                "render via API is capped at {cap}s; use the CLI",
                {"cap": RENDER_MAX_S},
            )
        if self.seconds_per_slide < RENDER_MIN_SLIDE_S:  # with the 90s cap: at most 90 frames
            raise PydanticCustomError(
                "slide_too_short",
                "render via API needs at least {min}s per slide",
                {"min": RENDER_MIN_SLIDE_S},
            )
        return self


PARITY_SPEC: dict[str, JsonValue] = {"slides": [{"title": "Parity", "text": "check"}]}


def reel_capabilities(
    clock: Callable[[], float], media_root: Path | None, out_dir: Path
) -> list[Capability]:
    """media_root None: image slides are refused (no filesystem reads from callers)."""

    def spec_of(i: ReelSpec) -> dict[str, Any]:
        raw = i.model_dump(include=set(ReelSpec.model_fields))
        if media_root is None and any(s["image"] for s in raw["slides"]):
            raise Forbidden("image slides need REELS_MEDIA_DIR set")
        try:
            return reels.check_spec(raw, media_root or out_dir, media_root)
        except ValueError as err:  # limits already passed in the model, so this is the path guard
            raise Forbidden(str(err)) from err

    def wrap(value: JsonValue, method: str) -> HandlerResult:
        return HandlerResult(value, datetime.fromtimestamp(clock(), UTC), SOURCE, method)

    def plan(ctx: CallContext, i: PlanInput) -> HandlerResult:
        spec = spec_of(i)
        calls = reels.graph_calls(
            "<IG_USER_ID>", i.video_url, reels.post_caption(spec), i.share_to_feed
        )
        return wrap(
            {"caption": reels.post_caption(spec), "calls": [reels.as_curl(c) for c in calls]},
            "dry-run: Instagram Graph API call plan, nothing sent",
        )

    def render(ctx: CallContext, i: RenderInput) -> HandlerResult:
        spec = spec_of(i)
        name = hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()[:16]
        try:
            out = reels.render(spec, out_dir / f"reel_{name}.mp4")
        except (OSError, subprocess.SubprocessError, ValueError) as err:
            # bad image, missing/failing/hung ffmpeg, or over 300MB: tell the caller why, not a 500
            raise Forbidden(f"render failed: {type(err).__name__}: {err}") from err
        secs = float(spec.get("seconds_per_slide", 3)) * len(spec["slides"])
        return wrap({"path": str(out), "seconds": secs}, "rendered 1080x1920 H.264/AAC MP4")

    return [
        Capability(
            name="reels_plan",
            summary="Dry-run: the exact Instagram API calls a Reel post would make (sends nothing)",
            inputs=PlanInput,
            handler=plan,
            permission=Action.READ,
            bindings=ALL_BINDINGS,
            version="1",
            parity_inputs={**PARITY_SPEC, "video_url": "https://example.com/r.mp4"},
        ),
        Capability(
            name="reels_render",
            summary="Render a 9:16 Instagram Reel MP4 from slides (title, image, text)",
            inputs=RenderInput,
            handler=render,
            permission=Action.WRITE_DRAFT,
            bindings=ALL_BINDINGS,
            version="1",
            parity_inputs=PARITY_SPEC,
        ),
    ]
