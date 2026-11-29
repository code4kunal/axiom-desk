// Generated from the capability registry by `uv run python -m axiom_api.codegen`.
// Do not edit by hand.

export interface Source {
  name: string;
  licence_scope: string;
}

export interface Envelope<T = unknown> {
  result_id: string;
  capability: string;
  version: string;
  inputs_hash: string;
  value: T;
  as_of: string;
  method: string;
  sources: Source[];
  limitations: string[];
  evidence_ref: string | null;
  calibration_status: string | null;
}

export interface Slide {
  title?: string | null;
  image?: string | null;
  text?: string | null;
}

/** Dry-run: the exact Instagram API calls a Reel post would make (sends nothing) */
export interface ReelsPlanInput {
  slides: Array<Slide>;
  seconds_per_slide?: number;
  caption?: string;
  hashtags?: Array<string>;
  video_url: string;
  share_to_feed?: boolean;
}

/** Render a 9:16 Instagram Reel MP4 from slides (title, image, text) */
export interface ReelsRenderInput {
  slides: Array<Slide>;
  seconds_per_slide?: number;
  caption?: string;
  hashtags?: Array<string>;
}

/** Latest published run of a kind (for example the current regime) */
export interface RunsLatestInput {
  kind: string;
}

export interface CapabilityInputs {
  reels_plan: ReelsPlanInput;
  reels_render: ReelsRenderInput;
  runs_latest: RunsLatestInput;
}

export interface CapabilityOutputs {
  reels_plan: unknown;
  reels_render: unknown;
  runs_latest: unknown;
}

export type CapabilityName = keyof CapabilityInputs;

export const capabilityNames: CapabilityName[] = ["reels_plan", "reels_render", "runs_latest"];
