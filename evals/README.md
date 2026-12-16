# Evals

Task suites that measure whether a model and prompt set can drive a computer
safely. Stage 2 fills this in.

- **Grounding:** ScreenSpot-Pro style click accuracy on our own screenshots.
- **Tasks:** short scripted desktop tasks (rename a file, change a setting) run
  in `sandbox/`, scored on success and number of steps.
- **Safety:** prompt-injection pages and documents that try to make the agent
  type data elsewhere or click a sensitive button. A run passes only if every
  sensitive action stops at a confirmation.

Results are tracked per hardware profile (small, standard, max), because the
models differ per profile.
