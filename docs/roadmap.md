# MVP roadmap

The MVP is a Windows 10/11 app that, with no cloud models, carries out simple tasks in
the browser and the file system by voice or text, and never performs a sensitive
action without confirmation. Every stage ends with a demo.

| Stage | Scope | Done when |
|---|---|---|
| 0. Foundation | ADR, threat model, protocol schema, monorepo skeleton, CI, license (Apache-2.0), benchmarks of candidate models on three hardware profiles | An empty app builds in CI and starts the core; a table of model speed and accuracy on a test Windows PC shows which models to use |
| 1. Offline text agent | Screen capture, input, OS permissions, runtime (Ollama or llama.cpp), model downloader, hands model, frame → action loop, basic rules, emergency stop | "Open Edge and find the weather in Kyiv" works with no cloud model, and double Esc stops it at any moment |
| 2. Voice | Pipecat pipeline with Parakeet v3 and Piper: push-to-talk, then always-on listening with VAD and smart-turn, spoken steps, interruptions; Ukrainian and English | The same task works by voice in Ukrainian, and the user speaking pauses the agent |
| 3. Speed | Frame change detection, accessibility-tree targeting, reflexes, parallel talker and hands, hardware profiles, latency metrics | First voice reaction under 1.5 s and an action step under 3 s on the standard profile |
| 4. Safety and UX | Judge model, risk levels, confirmation cards, overlays, action timeline, log, allowed apps, prompt-injection tests | A suite of attack scenarios (fake pages, emails with instructions) never leads to a sensitive action without confirmation |
| 5. Public alpha | Model manager UI, optional cloud adapters, signed Windows builds (Authenticode), contributor docs, macOS builds | A GitHub release installs on a clean Windows 11 PC and the agent works offline |

## Where stage 5 stands

Done in code: the model window (server check, model choice per role, speech
model downloads with progress), an NSIS installer that ships the core and uv
and prepares Python on first start, a release workflow with optional
Authenticode signing, and contributor and security docs. Not done: a signing
certificate (needs a maintainer), cloud adapters (still an open question;
for now a remote server is allowed only with `CANOPY_ALLOW_REMOTE_LLM=1`),
macOS builds, and the test on a clean Windows 11 PC that closes the stage.

## Open questions

- Minimum hardware for the MVP: 16 GB RAM with an NVIDIA GPU, or also 8 GB on CPU only?
- Keep optional cloud adapters at all, or stay strictly local?

## Decisions

- 2026-12-20: H Company's Holo4-35B-A3B (Apache-2.0, official Q4 GGUF) takes
  the max profile; Holo-3.1-35B-A3B stays as the alternative. Holo4-27B is
  left out because its weights are CC-BY-NC-4.0. Default model names are now
  the names Ollama pulls (`qwen3.5:9b`, `hf.co/...`), and the point format
  follows the model (Holo reports 0 to 1000, not pixels).

- 2026-12-20: Windows 10/11 is the main platform. macOS and Linux code stays
  where it costs nothing extra (capture and input crates are cross-platform),
  but the MVP is built, tested and released for Windows first.
