// Mirrors protocol/schema/*.json. Keep in sync; CI checks the kind list.

export type RiskLevel = "read" | "reversible" | "sensitive" | "forbidden";

export const ACTION_KINDS = [
  "click",
  "double_click",
  "type",
  "key",
  "scroll",
  "drag",
  "open_app",
  "wait",
  "zoom",
] as const;
export type ActionKind = (typeof ACTION_KINDS)[number];

export interface Target {
  x?: number;
  y?: number;
  role?: string;
  name?: string;
  app?: string;
}

export interface Action {
  id: string;
  kind: ActionKind;
  target?: Target;
  to?: Target;
  text?: string;
  keys?: string[];
  dx?: number;
  dy?: number;
  app?: string;
  ms?: number;
  reason?: string;
}

// Events the shell forwards to the UI on the "agent-event" channel.
export type AgentEvent =
  | { type: "ready"; version: string; profile: "small" | "standard" | "max" }
  | { type: "agent_say"; text: string }
  | { type: "error"; message: string }
  | { type: "transcript"; text: string }
  | {
      type: "metrics";
      step: number;
      action_id: string;
      look_ms: number | null;
      think_ms: number | null;
      act_ms: number | null;
      total_ms: number | null;
    }
  | { type: "voice"; state: "ptt" | "always" | "off"; message: string }
  | { type: "action_request"; action: Action; risk: RiskLevel }
  | { type: "confirm_request"; action: Action; summary: string; why?: string; window?: string }
  | { type: "action_result"; action_id: string; ok: boolean; error?: string }
  | { type: "stop"; reason: string }
  | ModelsEvent
  | {
      type: "model_progress";
      id: string;
      state: "downloading" | "ready" | "error";
      done: number;
      total: number;
      message?: string;
    };

export interface RoleState {
  selected: string;
  recommended: string | null;
  served: boolean;
}

export interface SpeechModel {
  id: string;
  role: "stt" | "tts";
  languages: string[];
  license: string;
  size_mb: number | null;
  recommended: boolean;
  pinned: boolean;
  state: "ready" | "missing" | "downloading";
}

export interface ModelsEvent {
  type: "models";
  profile: "small" | "standard" | "max";
  hardware: { ram_gb: number; gpu_vram_gb: number };
  server: { url: string; reachable: boolean; models: string[] };
  roles: Record<"hands" | "talker" | "judge", RoleState>;
  speech: SpeechModel[];
}

export type SettingKey = "base_url" | "hands_model" | "talker_model" | "judge_model";

export interface Permissions {
  screen_recording: "granted" | "denied" | "unknown";
  accessibility: "granted" | "denied" | "unknown";
}
