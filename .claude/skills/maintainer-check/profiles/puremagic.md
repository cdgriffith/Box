# Profile: puremagic

- Repo: `cdgriffith/puremagic` (PyPI `puremagic`). Pure-Python file type detection by magic
  numbers, used as a library and a CLI. Many dependents, so API stability matters.
- Maintainer logins: `cdgriffith`.
- Branches: `master` holds only releases; `develop` is where all work lands. The **Master Source
  Guard** workflow fails any PR into `master` that is not `cdgriffith/puremagic:develop`. Anyone
  else's PR into `master` is moved to `develop` automatically; Chris's own are never moved,
  though the guard still fails his non-`develop` ones (SKILL.md step 1b).
- Discussions: off. Issue templates: none.
- Python: `requires-python >=3.12`; CI runs 3.12-3.15 on Ubuntu, plus 3.15 on macOS and Windows.
  Checks: ruff, ty, pytest, twine check.
- Version: `puremagic/main.py` `__version__` (pyproject reads it dynamically).
- Changelog: `CHANGELOG.md`, RST-style headings (`Version X.Y.Z` underlined with `-`), bullets
  with `- `. Follow `.claude/skills/changelog.md` (Adding / Changing / Fixing / Removing, issue
  numbers first, thanks by display name).

## Release flow

1. Merge the ready PRs into `develop`.
2. Branch `release/X.Y.Z` from `develop`. Bump `__version__`, add the changelog section, and
   open a PR into `develop` titled "Prepare X.Y.Z: ..." or "Version X.Y.Z: ...". Merge it.
3. Open a PR `develop` -> `master` titled `Version X.Y.Z`, with the changelog section as the body
   and one `Fixes #N` line per issue (merging into the default branch closes them). Squash merge.
4. Create a GitHub release: tag `X.Y.Z` (no `v`) on the squash commit, named `Version X.Y.Z`,
   with the changelog section as the body. `pythonpublish.yml` builds the package and publishes
   it through PyPI Trusted Publishing (`pypi` environment). Check that the run finished.
5. Bring `master` back into `develop` if they diverged.

Note: issues fixed on `develop` stay open until the release PR merges into `master`. Report
those as "fixed on develop, waiting for release", not as needing work.

## Versioning notes

- **Patch**: new or corrected signatures, detection fixes, performance work, and support for a
  new Python version. (2.2.1 had many detection fixes plus Python 3.15 support.)
- **Minor**: new public functions or parameters, new CLI flags, changed result shape or
  ordering, or a different extension or MIME for a common type that users may key on. (2.3.0
  added `from_mime()` and `magic_mime()` and `-t`.)
- **Major**: removing or renaming public functions, changing return types (for example the
  `PureMagicWithConfidence` fields), or dropping a Python version.
- Small additions do **not** ride in patches; use the batching rule.

## Sensitive paths (pass as `--extra-path`)

- `^puremagic/magic_data\.json$`: the signature database, which every caller trusts. Check new
  entries for absurdly short or overly broad signatures that would misidentify common files.
- `^test/resources/`: binary fixtures. Check that each is the format it claims and is small.
- `^scripts/`: the signature import scripts.

## Standing hardening state (2026-12-16)

- zizmor (offline): no findings. The maintainer-check PR added `permissions: contents: read`,
  `persist-credentials: false` and a concurrency group to `tests.yml`.
- Actions are pinned to SHAs. PyPI uses Trusted Publishing, and the publish and guard workflows
  have `permissions: {}`.
- ty is 1.4.0 (stable) and runs in CI and pre-commit.
- Fork PR approval policy: not verified yet. Check it once and record it here.
