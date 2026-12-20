# ADR 0001: Technology stack

- Status: accepted
- Date: 2026-12-16

## Context

Canopy is an open-source analog of OpenAI Skydive: a desktop agent that sees the
screen, listens to the user, and drives the mouse and keyboard in real time.
Skydive runs only on a cloud model and sends screen video to the cloud. Canopy's
main difference is that it runs on **local models by default**, keeps frames and
audio on the machine, and supports Ukrainian and English from day one.

Update 2026-12-20: Skydive reached Windows on 2026-12-18 in the ChatGPT desktop
app, free for an hour a week until 2027-01-02 and then on paid plans only.
Reviews in the first week pointed at gaps Canopy addresses by design: no way
to keep chosen apps out of its view (Canopy: `CANOPY_ALLOWED_APPS`, local
frames), actions that published edits before the user reviewed them (Canopy:
a click confirms every send or publish), and a demonstrated audio injection
over a video call (Canopy: push-to-talk by default, see the threat model).

Two stacks were compared:

- **A.** Tauri 2 (Rust) desktop shell + Python agent core on Pipecat, local models
  through an OpenAI-compatible runtime.
- **B.** Everything in one Rust binary (llama.cpp / mistral.rs bindings, sherpa-onnx
  for speech).

## Decision

We use **stack A**.

| Layer | Choice |
|---|---|
| Desktop shell | Tauri 2 (Rust) |
| UI | React + TypeScript + Vite inside Tauri |
| Screen capture | `xcap` (Windows Graphics Capture on Windows; ScreenCaptureKit on macOS) |
| Input | `enigo`, later native SendInput (Windows) / CGEvent (macOS) |
| Accessibility tree | Windows UI Automation first; macOS AX API and Linux AT-SPI later |
| Agent core | Python 3.12+, asyncio, `uv` |
| Voice pipeline | Pipecat (VAD, end-of-turn, interruptions) |
| Model runtime | Ollama, llama.cpp, vLLM (NVIDIA), or MLX-LM on Apple Silicon, all through an OpenAI-compatible API |
| "Hands" (GUI) model | Holo-3.1 4B/9B, Holo3-35B-A3B or GUI-Owl-1.5-8B, chosen by hardware profile |
| "Talker" model | Qwen3.5 / Qwen3.8 family |
| Judge model | Small local LLM plus fixed rules in code |
| Speech-to-text | NVIDIA Parakeet TDT 0.6B v3 (covers Ukrainian) through sherpa-onnx |
| Text-to-speech | Piper voices (uk_UA, en_US) through sherpa-onnx; Piper's own runtime is GPL-3.0 and is not used |
| Cloud models | Optional adapters (Claude, OpenAI, Gemini), **off by default** |
| Packaging | Python core as a Tauri sidecar, Authenticode-signed installer on Windows |

Model weights are never bundled. They are downloaded on first run from a
manifest (`models/manifest.json`) with checksums.

## Consequences

- New open models and speech tools usually appear in Python first, so the agent
  can adopt them quickly.
- Pipecat gives a working voice loop with interruptions instead of writing one.
- The codebase has three languages (Rust, Python, TypeScript). Hot paths
  (capture, input, execution, the second safety check) live in Rust; the agent
  logic lives in Python.
- Packaging the Python sidecar and signing it is extra work in stage 5.
- The protocol between core and client is defined in JSON Schema so either side
  can be rewritten later without breaking the other.
- The repository is Apache-2.0 (decided 2026-12-20). Models with
  non-commercial licenses are never loaded by default.
- Windows 10/11 is the main platform (decided 2026-12-20); macOS is secondary.
