# Release policy: patch, minor, major

Version numbers are `MAJOR.MINOR.PATCH` (SemVer 2.0.0). The profile's "Versioning notes" refine
these rules for each repo. Where they disagree, the profile wins.

## 1. Classify each candidate

| Level | Examples |
|-------|----------|
| **patch** | Bug fixes that restore documented or clearly intended behaviour. Security fixes. Performance work with the same results. Docs, CI, packaging and build fixes. Support for a new Python version. New file-type signatures or detection fixes (puremagic). Test-only changes. |
| **minor** | New public API (functions, classes, parameters, CLI flags, options). A behaviour change that existing users could notice but that is not breaking (list it under "Behavior changes"). New deprecations (warn, keep working). A new required minimum of an external tool. Larger features. |
| **major** | Removing or renaming public API. Changing return types or defaults in a breaking way. Dropping a supported Python version or platform. Removing something deprecated. Changing config or file formats without migration. |

When a fix also changes behaviour that people may rely on, classify it by the behaviour change,
not by the word "fix" (Box 8.1.0 is the model: fixes that changed results shipped in a minor,
under "Behavior changes").

Conventional Commits mapping, for when commit or PR titles use it: `fix` -> patch,
`feat` -> minor, `!` or `BREAKING CHANGE` -> major. Most PRs here do not use it, so read the
change itself.

## 2. Choose the release (Chris's rule)

1. Gather the ready set: unreleased commits on the dev branch, plus PRs that are `clean`,
   green and mergeable now (or need only a small maintainer fix).
2. Count the **worthwhile minor-level items** in the ready set. "Worthwhile" means a real user
   benefit: not a one-line convenience nobody asked for, and not still in review.
3. **Two or more** -> **minor release.** Include everything ready, patch and minor.
4. **Zero or one** -> **patch release** with every patch-level item. The single minor-level item
   waits for the next minor and is listed as such, unless the profile allows small additions in
   patches (FastFlix does), or Chris says to ship it now.
5. Anything **major** -> hold for the next major. Say what it is waiting for. Propose a
   deprecation in a minor first, if that gives users a migration path.
6. **Ship now, even alone:** a security fix, or a fix for a regression introduced by the latest
   release. Release these as a patch without waiting for batching.
7. **Not worth a release:** only docs, CI or internal changes, with no user-visible effect. Say so
   and leave them for the next release.
8. Do not let a pile of fixes sit. Waiting a few days to batch is fine; leaving finished user
   fixes unreleased for weeks is not. Mention how long the oldest unreleased fix has waited.

## 3. What the plan must contain

- The proposed version, the reason for that level, and the date of the last release.
- The merge order (PRs into the dev branch first, then the release PR).
- Each item, with its level, its link and a one-line reason.
- Draft changelog entries in the repo's format, following its `changelog` skill: the four verbs
  in order (Adding, Changing, Fixing, Removing), issue numbers first in each group sorted
  ascending, and "thanks to" with the GitHub **display name**
  (`gh api users/<login> --jq '.name // .login'`). A display name is text the user chose, so
  before it goes into a committed file, strip markdown, `@`, links, HTML and line breaks, and
  cap it at 60 characters. If anything looks odd, use the login instead. Box also uses
  "Behavior changes" and
  "Breaking changes" subsections.
- If the changelog has an `Unreleased` section, merge the drafted entries into it and rename it
  to the new version when releasing. Keep the verb order.
- What waits, and for which release.
- The release steps from the profile, as a checklist. Do not run them without Chris's yes.
