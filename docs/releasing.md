# Releasing

The `Windows installer` workflow (`.github/workflows/release.yml`) builds an
NSIS installer on `windows-latest`:

1. `scripts/stage_bundle.py --pin` copies the core's tracked source with its
   `uv.lock`, the model manifest with every downloadable entry pinned to the
   Hub commit it points at that day, and the runner's `uv` into the Tauri
   project. It also writes `THIRD_PARTY_LICENSES.txt`: the license texts of
   every Rust crate compiled into the app for the target, every JavaScript
   package bundled into the window, and uv (from `third_party/uv`).
2. `pnpm tauri build --config src-tauri/tauri.bundle.conf.json` builds the app
   and the installer, with the core, the manifest, `LICENSE`, `NOTICE` and
   `THIRD_PARTY_LICENSES.txt` as resources and `uv.exe` next to `Canopy.exe`.
3. The installer and `SHA256SUMS.txt` are uploaded as a workflow artifact.

Pushes that change the packaging run steps 1 to 3 so breakage shows early.

## Cutting a release

1. Set the version in `apps/desktop/src-tauri/tauri.conf.json`,
   `apps/desktop/package.json` and `core/pyproject.toml`.
2. Copy the pinned revisions the workflow printed into `models/manifest.json`
   if you want them in the repository too (recommended).
3. Push a tag `v<version>`. The workflow checks the tag matches the app
   version and attaches the installer to a **draft** release.
4. Test the installer on a clean Windows 11 PC, then publish the draft by hand.

## Code signing

Unsigned installers work, but SmartScreen warns. To sign, add two repository
secrets:

- `WINDOWS_CERTIFICATE`: the code-signing certificate as a base64 `.pfx`
- `WINDOWS_CERTIFICATE_PASSWORD`: its password

With both set, the workflow imports the certificate, signs the app and the
installer (SHA-256, timestamped by DigiCert's public server) and drops the
unsigned warning. Without them it builds unsigned. A cloud signing service
can replace the `.pfx` later through Tauri's `bundle.windows.signCommand`.

## What an installed build does on first start

`sidecar.rs` finds `core/pyproject.toml` in the resource folder and starts
`uv run --frozen --no-dev --extra voice --python 3.12` with the environment,
Python and bytecode kept in the data folder. `--frozen` installs exactly what
`uv.lock` lists and never writes to the install folder.
