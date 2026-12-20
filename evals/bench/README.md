# Model benchmark (stage 0)

`grounding.py` measures how often a candidate hands model clicks inside the
right box, and how long each answer takes, on the machine it runs on. The
results decide which models each hardware profile loads
(`models/manifest.json`). It needs only Python 3.10+ and a local
OpenAI-compatible server.

## Run it

1. Start a local server with the model, for example Ollama
   (`http://localhost:11434/v1`), an `llama-server` from llama.cpp
   (`http://localhost:8080/v1`), or `mlx_lm.server` on a Mac.
2. Prepare a dataset: PNG screenshots plus a JSONL file with one line per
   target, for example
   `{"image": "shots/finder.png", "instruction": "Click Downloads", "bbox": [12, 210, 140, 232]}`.
   Real screenshots of your own PC work best; 30–50 targets across Edge,
   File Explorer and Settings are enough for a first comparison.
3. Run, once per model:

   ```sh
   python3 evals/bench/grounding.py data/samples.jsonl \
     --model hf.co/prithivMLmods/Holo-3.1-9B-GGUF --base-url http://localhost:11434/v1 \
     --coords norm1000 --profile standard --out results/holo-3.1-9b.json
   ```

`--coords` says how the model reports points: `pixel` (image pixels), `norm1`
(0–1) or `norm1000` (0–1000). Check the model card; a wrong value shows up as
near-zero accuracy.

The script prints accuracy and median and 90th-percentile latency, and writes
every answer to `--out`. The first sample is run once as a warm-up and left
out of the numbers.
