# Profile: Box

- Repo: `cdgriffith/Box` (PyPI `python-box`). A dict subclass with attribute access, plus
  conversions (JSON, YAML, TOML, msgpack, CSV). It has an optional Cython-compiled build.
  Widely used, and edge-case behaviour matters to users.
- Maintainer logins: `cdgriffith`.
- Only Chris opens PRs into `master` (normally his `develop` -> `master` version PRs). Anyone
  else's PR into `master` is moved to `develop` automatically; his own are never moved
  (SKILL.md step 1b).
- Branches: `master` holds releases; `develop` is where work lands. Old maintenance branches
  (`4.0`, `5.0`, `6.0`, `maintenance-2.2`, `heritage`) and stale feature branches exist; ignore
  them unless asked.
- Discussions: off.
- Python: `requires-python >=3.11`; CI runs 3.11-3.15 and PyPy 3.11 on Linux, macOS and Windows,
  both pure and Cython builds. Coverage must stay at 100% line and branch (the `coverage` job),
  so an outside PR without tests for every branch will fail CI.
- Version: `box/__init__.py` `__version__`.
- Changelog: `CHANGES.rst`. Headings are `Version X.Y.Z` underlined with `-`; bullets use `* `.
  It uses optional **"Behavior changes"** and **"Breaking changes"** subsections; the release body
  uses `## Changes` / `## Behavior changes` headings. Use the same verbs and thanks rules as the
  other repos (there is no changelog skill in this repo; follow puremagic's).

## Release flow

1. Merge the ready PRs into `develop` (squash, with `(#N)` in the title).
2. On `develop`: bump `__version__` and add the `CHANGES.rst` section.
3. Open a PR `develop` -> `master` titled `Version X.Y.Z`, with one `Fixes #N` line per issue.
   Squash merge.
4. Create a GitHub release: tag `X.Y.Z`, named `Version X.Y.Z`, with the changelog section as
   the body. `pythonpublish.yml` builds the pure sdist and wheel, the Cython wheels (macOS and
   Windows matrix, plus manylinux via cibuildwheel), then publishes through Trusted Publishing
   only once every build has passed. Check the run; a failed Cython job means nothing was
   uploaded.
5. Bring `master` back into `develop`.

## Versioning notes

- **Patch**: fixes that make Box match `dict` / `list` semantics or its documented behaviour,
  with no observable change for correct code. (8.0.2 had nine such fixes.)
- **Minor**: new classes, options or parameters (8.1.0 added `StrictBox`), and any fix that
  changes results that existing code could depend on. Those go under "Behavior changes" with a
  concrete before/after example. When unsure whether a fix is a behaviour change, treat it as
  one.
- **Major**: removing options, changing defaults (for example `box_dots`, `default_box`,
  `frozen_box`), dropping a Python version, changing conversion output formats.
- Many outside PRs are small edge-case fixes from first-time contributors, often several on the
  same area at once (frozen boxes, comments, defaults). Check that open PRs do not conflict with
  or duplicate each other before planning the merge order.

## Sensitive paths (pass as `--extra-path`)

- `^setup\.py$`, `^box/.*\.pyi$`: Cython build hooks and the type stubs shipped to users.
  (The `box/*.py` modules are compiled by Cython in the release wheels, so the same code runs
  as C in most installs: review core-module changes like native code.)
- `^README\.rst$`: `test/test_docs.py` runs its Python examples, in CI and on the maintainer's machine.
  A change that only touches the README still runs code.
- `^test/data/`: fixtures read by the converters (YAML, TOML or pickle-like inputs). Check for
  unsafe loaders.

## Standing hardening state (2026-12-16)

- zizmor (offline): no findings. The maintainer-check PR changed the workflows as follows:
  - Pinned the `coverage` job's checkout and setup-python to SHAs (issue #388; outside PR #389
    proposed the same pins and is superseded. Once this merges, close #389 with thanks
    rather than retargeting it and approving its run).
  - Added `permissions: contents: read` and a concurrency group to `tests.yml`, and
    `persist-credentials: false` on every checkout.
  - Moved `steps.setup-python.outputs.python-path` out of `run:` into `env:`.
  - Dropped the unused `GITHUB_TOKEN` env from the pytest step.
  - Turned off uv caching in the release build jobs.
- ty 1.4.0 runs in its own CI job (`typecheck`) and in pre-commit, alongside mypy.
- Publishing uses SHA pins, Trusted Publishing and `permissions: {}`.
- Fork PR approval policy: not verified yet. Check it once and record it here.
