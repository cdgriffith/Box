# Prior art and sources

I found no published skill that combines a "since last check" digest, a review of outside PRs
before CI runs, and semver release batching, so this skill is original. These are the ideas it
borrows (nothing is copied verbatim):

| Source | License | What we took |
|--------|---------|--------------|
| anthropics/claude-code-action, `docs/security.md` | MIT | Treat non-write users' PRs as untrusted. Never run package managers, test runners or shells on them. Restore `.claude/` and `CLAUDE.md` from the base branch. Strip invisible characters. Allowlist commenters. |
| anthropics/claude-code-security-review | MIT | The LLM diff review idea, and its own warning that it is not hardened against prompt injection: "Require approval for all external contributors" comes first. |
| anthropics/claude-plugins-official `code-review` | Apache-2.0 | Skip closed, draft and already-reviewed PRs. Every finding needs cited evidence. Drop low-confidence findings. |
| githubnext/agentics (`issue-triage`, `repo-status`) and github/gh-aw | MIT | Read-only collection. Writes limited to a short list and applied only after approval. Neutralise @mentions in output. Trust levels by author association, with diffs always treated as the lowest trust. |
| zizmor | MIT | The workflow audit, run with `uvx zizmor --offline`. |
| OpenSSF Scorecard (Dangerous-Workflow, Token-Permissions, Pinned-Dependencies) | Apache-2.0 | The repo health checklist. |
| SemVer 2.0.0, Conventional Commits 1.0, release-please, towncrier | - | The patch, minor and major mapping. The "two or more features -> minor" batching rule is Chris's own policy. |

Incidents cited in `security-review.md`:

- Ultralytics (Dec 2024): https://blog.pypi.org/posts/2024-12-11-ultralytics-attack-analysis/
- tj-actions/changed-files, CVE-2025-30066 (Mar 2025):
  https://www.cisa.gov/news-events/alerts/2025/03/18/supply-chain-compromise-third-party-github-action-cve-2025-30066
- Nx "s1ngularity" (Aug 2025): https://nx.dev/blog/s1ngularity-postmortem
- Invariant Labs, "GitHub MCP toxic agent flow" (May 2025): https://invariantlabs.ai/blog/mcp-github-vulnerability
- Aikido "PromptPwnd" (Dec 2025): https://aikido.dev/blog/promptpwnd-github-actions-ai-agents

API facts, checked against GitHub's OpenAPI and GraphQL schemas in Dec 2026:

- `GET /repos/{o}/{r}/issues?state=all&since=` returns issues and PRs updated since a time.
  `GET /repos/{o}/{r}/issues/comments?since=` returns comments on every issue and PR, open or
  closed. `GET /repos/{o}/{r}/pulls/comments?since=` returns inline review comments.
- Discussions have no REST list endpoint, so use GraphQL
  `repository.discussions(orderBy:{field:UPDATED_AT})`.
- `GET /repos/{o}/{r}/actions/runs?status=action_required` lists runs waiting for approval.
  `POST /repos/{o}/{r}/actions/runs/{id}/approve` approves one of them.
- `PUT /repos/{o}/{r}/actions/permissions/fork-pr-contributor-approval` sets the fork approval
  policy. Its values are `first_time_contributors_new_to_github`, `first_time_contributors` and
  `all_external_contributors`.
