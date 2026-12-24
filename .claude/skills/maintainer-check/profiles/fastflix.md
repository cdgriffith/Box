# Profile: FastFlix

- Repo: `cdgriffith/FastFlix` (PyPI `fastflix`; Windows, macOS and Linux downloads on GitHub
  releases). A PySide6 GUI over FFmpeg and the rigaya hardware encoders, with a Go-based Windows
  installer and launcher (`cmd/`). It is an end-user **application**, not a library, so
  "API" means user-visible behaviour, settings and saved config, queue and profile files.
- Maintainer logins: `cdgriffith`.
- Only Chris opens PRs into `master` (normally his `develop` -> `master` version PRs). Anyone
  else's PR into `master` is moved to `develop` automatically; his own are never moved
  (SKILL.md step 1b).
- Branches: `master` holds releases; `develop` is where work lands (PRs target `develop`). The
  `4.x` branch is legacy.
- **Discussions: on.** Check them every run. The collector uses GraphQL; if that is refused,
  open https://github.com/cdgriffith/FastFlix/discussions and read what changed since `since`.
- Issue templates: `bug_report.md`, `feature_request.md`. Their HTML comments are template
  text, not hidden content.
- Python: `requires-python >=3.13`. CI: ruff and pytest (Qt offscreen) on PRs, and executable
  builds on PRs and on pushes to `master`.
- Version: `fastflix/version.py` `__version__`.
- Changelog: `CHANGES` (Markdown, `## Version X.Y.Z`, bullets with `* `). Follow
  `.claude/skills/changelog.md`. `CLAUDE.md` says to update `CHANGES` for every significant
  change.
- Many reports involve specific encoders, GPUs, OSes and FFmpeg builds. In triage, check that
  the report names the FastFlix version, OS, FFmpeg version and encoder, and ask for the log
  file if it is missing.

## Release flow

1. Merge the ready PRs into `develop`. Add a `## Version X.Y.Z` section to `CHANGES` and bump
   `fastflix/version.py` ("start X.Y.Z" commits usually do this early in the cycle).
2. Open a PR `develop` -> `master` titled `Version X.Y.Z`, with the `CHANGES` section as the
   body. Squash merge.
3. Merge `master` back into `develop` ("Merge master (X.Y.Z squash) into develop"). Because
   releases are squashed, `git log master..develop` always looks large. Use the collector's
   "commits on develop since the last release date" list instead.
4. Wait for **Build executables** on the `master` push. Download its artifacts:
   `FastFlix_X.Y.Z_installer.exe`, `_win64.zip`, the Ubuntu 22.04 and 24.04 zips, and the macOS
   15 zip and app bundle. Skip artifacts named `*_OUTER_DO_NOT_UPLOAD_*`; upload the zips inside
   them.
5. Publish the GitHub release: tag `X.Y.Z`, named `Version X.Y.Z`, with the `CHANGES` section as
   the body and those six files attached. Publishing triggers `pythonpublish.yml` (PyPI wheel).
   Check that it succeeded: 6.3.0 and 6.3.1 once failed to reach PyPI.
6. Close the fixed issues by hand if the release PR did not (squash merges into `master` with
   `Fixes #N` close them).

Run `.claude/skills/build-installer.md` only for a local installer build.

## Versioning notes

- **Patch**: bug fixes **and small, self-contained additions** (a new setting, button, option
  for one encoder, or output naming variable). 6.3.1-6.3.3 all shipped such "Adding" entries.
  This is the profile exception to the batching rule: small additions may ride in a patch.
- **Minor**: a new encoder or major panel, a new workflow (new tabs, queue behaviour), changes
  to defaults that alter output for existing profiles, a raised minimum FFmpeg version, or
  anything needing a config or queue file migration. (6.3.0 was a large review-driven release.)
- **Major**: dropping an OS or architecture build, a raised minimum Python that removes the
  PyPI install for many users, or breaking saved profiles or config with no migration.
- Releases that change the Windows installer or launcher (`cmd/`, `scripts/build_distribution.py`)
  need a manual install test, so list that as a release step.

## Sensitive paths (pass as `--extra-path`)

- `^cmd/`, `^scripts/build_distribution\.py$`, `\.spec$`, `\.nsi$`, `winres`: shipped
  installer and launcher code that runs elevated on users' machines. Treat as critical.
- `^fastflix/program_downloads\.py$`, `^fastflix/shared\.py$` (update check), `^fastflix/gpu_detect\.py$`,
  `^fastflix/component_folders\.py$`: code that downloads, finds and runs external binaries
  (FFmpeg, NVEncC, QSVEncC, VCEEncC, 7-Zip, hdr10plus_tool). Check URLs, checksums and
  signature checks.
- `command_builder\.py$`, `command_runner\.py$`, `flix\.py$`: build and run shell commands. Look
  for shell=True, unquoted user paths and injection through file names or metadata.
- `^fastflix/data/`: bundled data, including translations, which are user-visible text.

## Standing hardening state (2026-12-16)

- zizmor (offline): 0 high, 0 medium, 5 low. The 5 low findings are `shell: cmd` in the Windows
  build, kept on purpose. The maintainer-check PR changed the workflows as follows:
  - Removed `ACTIONS_ALLOW_UNSECURE_COMMANDS` and `::set-env` (now `$GITHUB_ENV`).
  - Pinned every action to a SHA (the same pins puremagic and Box use, plus setup-go v7.1.0).
  - Added `permissions: contents: read` and `persist-credentials: false`.
  - Moved matrix and env values out of `run:` scripts.
  - Turned off caching in the release-artifact builds.
  - Moved PyPI publishing to Trusted Publishing from a `pypi` environment.
- **Release prerequisite (one time):**
  - On PyPI, add a trusted publisher for `fastflix`: owner `cdgriffith`, repo `FastFlix`,
    workflow `pythonpublish.yml`, environment `pypi`.
  - In GitHub, create the `pypi` environment (a required reviewer is recommended).
  - After the first release publishes this way, delete the `PYPI_USERNAME` / `PYPI_PASSWORD`
    secrets.
  - Until then, the next release's PyPI upload fails. The GitHub release and its executables are
    unaffected.
- ty: not adopted yet (1.4.0 reports about 1,700 diagnostics, mostly Qt widget attributes).
  Chris chose to skip it for now.
- Fork PR approval policy: not verified yet. Check it once and record it here.
