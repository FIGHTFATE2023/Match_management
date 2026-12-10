# Windows Community build support

The version is `2.0.2-community` (Windows `2.0.2.0`). Run `python tools/build_community_release.py --prepare-only` from the repository root to prepare the local `packaging/2.0.2/` workspace. Its contents are not uploaded as project source; these public scripts and overrides are.

Use Python 3.11 with Tk and install `requirements-build.txt` into a separate build environment. Pass that interpreter with `--python` to prepare, build and assemble both applications. `--prepare-only` prepares without building. The official cloudflared 2026.10.1 Windows amd64 executable is a vendor prerequisite: pass its path with `--cloudflared`. Its Apache license is preserved; no tunnel configuration or credentials are copied.

Only files explicitly listed in the reviewed root `source-manifest.json` are copied. The overrides separate packaged resource paths from persistent user data and provide the existing desktop launchers. Each staged application gets its own explicit manifest, immutable `SourceCode.zip` and hash metadata before PyInstaller runs. The metadata is embedded in the EXE's resources. Packaging refuses changed source inputs, specifications or vendor binaries and never rebuilds the source ZIP from an unreviewed directory scan.

After building run `verify_executables.py` and `verify_release_archives.py` from the new workspace with the build interpreter. These use isolated data and temporary ports; they do not operate the live tournament. Keep the old 2.0.1 releases and tags as historical AGPL artifacts. See `docs/SOURCE_RELEASE.md` for release checks and `docs/CONTRIBUTOR_AGREEMENT.md` before accepting new contributions.
