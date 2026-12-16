# MVP roadmap

The MVP is a macOS app that, with no cloud models, carries out simple tasks in
the browser and the file system by voice or text, and never performs a sensitive
action without confirmation. Every stage ends with a demo.

| Stage | Scope | Done when |
|---|---|---|
| 0. Foundation | ADR, threat model, protocol schema, monorepo skeleton, CI, license, benchmarks of candidate models on three hardware profiles | An empty app builds in CI and starts the core; a table of model speed and accuracy on a test Mac shows which models to use |
| 1. Offline text agent | Screen capture, input, OS permissions, runtime (Ollama or MLX), model downloader, hands model, frame → action loop, basic rules, emergency stop | "Open Safari and find the weather in Kyiv" works with no cloud model, and double Esc stops it at any moment |
| 2. Voice | Pipecat pipeline with Parakeet v3 and Piper: push-to-talk, then always-on listening with VAD and smart-turn, spoken steps, interruptions; Ukrainian and English | The same task works by voice in Ukrainian, and the user speaking pauses the agent |
| 3. Speed | Frame change detection, accessibility-tree targeting, reflexes, parallel talker and hands, hardware profiles, latency metrics | First voice reaction under 1.5 s and an action step under 3 s on the standard profile |
| 4. Safety and UX | Judge model, risk levels, confirmation cards, overlays, action timeline, log, allowed apps, prompt-injection tests | A suite of attack scenarios (fake pages, emails with instructions) never leads to a sensitive action without confirmation |
| 5. Public alpha | Model manager UI, optional cloud adapters, signed and notarized builds, contributor docs, start of the Windows port | A GitHub release installs on a clean Mac and the agent works offline |

## Open questions

- Minimum hardware for the MVP: Apple Silicon with 16 GB, or also 8 GB?
- Repository license: Apache-2.0 or MIT? Models under non-commercial licenses
  are not used by default.
- Windows and Linux in the MVP, or macOS only?
- Keep optional cloud adapters at all, or stay strictly local?
