# Available integrations

The hosted catalog returned 55 indexed services on 2026-12-30. Route discovery, credential readiness and successful data retrieval are distinct. The tables give the highest level actually verified for each candidate. [Produck quickstart](https://agentic.tryproduck.com/quickstart) · [Live test results](PRODUCK_API_VALIDATION.md)

## GitHub REST

The inventory showed 1,269 indexed GitHub operations, with 9 public and 1,260 managed. The routes below were discovered using `POST /api/v1/search` and their individual metadata was retrieved successfully. Each full route ID uses the prefix `github:get:`.

| Operation | Search query | GET path | Produck auth | Runtime evidence |
| --- | --- | --- | --- | --- |
| Repository | `repos/get` | `/repos/{owner}/{repo}` | Public | 200 on `octocat/Hello-World` |
| List PRs | `pulls/list` | `/repos/{owner}/{repo}/pulls` | Public | 200 |
| PR detail | `pulls/get` | `/repos/{owner}/{repo}/pulls/{pull_number}` | Connect required | Metadata |
| PR file inventory and patch data | `pulls/list-files` | `/repos/{owner}/{repo}/pulls/{pull_number}/files` | Connect required | 401 without connection |
| PR commits | `pulls/list-commits` | `/repos/{owner}/{repo}/pulls/{pull_number}/commits` | Connect required | Metadata |
| List commits | `repos/list-commits` | `/repos/{owner}/{repo}/commits` | Connect required | Metadata |
| Commit detail | `repos/get-commit` | `/repos/{owner}/{repo}/commits/{ref}` | Connect required | Metadata |
| Compare commits and changed files | `repos/compare-commits` | `/repos/{owner}/{repo}/compare/{basehead}` | Connect required | Metadata |
| List issues | `issues/list-for-repo` | `/repos/{owner}/{repo}/issues` | Public | 200 |
| Issue detail | `issues/get` | `/repos/{owner}/{repo}/issues/{issue_number}` | Connect required | Metadata |
| Issue comments | `issues/list-comments` | `/repos/{owner}/{repo}/issues/{issue_number}/comments` | Connect required | Metadata |
| List Actions runs | `actions/list-workflow-runs-for-repo` | `/repos/{owner}/{repo}/actions/runs` | Connect required | 401 without connection |
| List Actions jobs | `actions/list-jobs-for-workflow-run` | `/repos/{owner}/{repo}/actions/runs/{run_id}/jobs` | Connect required | Metadata |
| Actions logs | `actions/download-workflow-run-logs` | `/repos/{owner}/{repo}/actions/runs/{run_id}/logs` | Connect required | Metadata, redirect-backed archive |
| Code scanning alerts | `code-scanning/list-alerts-for-repo` | `/repos/{owner}/{repo}/code-scanning/alerts` | Connect required | Metadata |
| Dependabot alerts | `dependabot/list-alerts-for-repo` | `/repos/{owner}/{repo}/dependabot/alerts` | Connect required | 401 without connection |
| Secret scanning alerts | `secret-scanning/list-alerts-for-repo` | `/repos/{owner}/{repo}/secret-scanning/alerts` | Connect required | Metadata |

Queries also surfaced issue event listings, workflow-specific runs and individual code/secret scanning alert routes. The auth column describes Produck's account-specific routing policy for the inspected routes. GitHub's own repository visibility, feature eligibility and token permissions still govern upstream access. PR file pagination, patch completeness, raw diff media types and Actions log downloads remain untested. Log metadata describes a short-lived redirect to a ZIP archive.

For the demo, map the GitHub connection to repository contents, pull requests, issues and Actions as their reads are selected. Restrict security alerts to authorized demo resources and grant only the relevant read permissions if needed. Verify the current GitHub permission requirements for the actual token type. [GitHub REST endpoint permissions](https://docs.github.com/en/rest/authentication/permissions-required-for-fine-grained-personal-access-tokens)

## Cross-platform shortlist

| Provider | Catalog routes | Verified route or capability | Credentials and fit |
| --- | ---: | --- | --- |
| Sentry (`sentry`) | 293 | `GET /organizations/{organization_id_or_slug}/issues/` and issue event routes found | All managed. Selected issue routes show `connect_required`. Best fit for linking regression evidence to a released change. |
| Vercel (`vercel`) | 538 | `GET /v7/deployments` found | 33 public and 505 managed. Deployment list shows `connect_required`. Use deployment metadata to associate commit and preview or production status. |
| GitLab (`gitlab`) | 1,854 | `GET /api/v4/projects/{id}/merge_requests` found | All managed. The route shows `connect_required`. Provides an alternative source-control platform with issues and CI capabilities. |
| Asana (`asana`) | 310 | `GET /projects/{project_gid}/tasks` found | All managed. The route shows `connect_required`. Useful for linking work items and team ownership. |
| Discord (`discord`) | 250 | `GET /channels/{channel_id}/messages` found | All managed. The route shows `connect_required`. Candidate for authorized incident-room context. |
| OSV (`osv`) | 1 | `POST /v1/query` found | Public read-only upstream lookup. Useful for dependency advisory context when package/version evidence is available. Discovery only. |
| Notion (`notion`) | 69 | Catalog and ranking confirm pages and blocks | All managed. Potential source of team runbooks. Route execution untested. |
| PostHog (`posthog`) | 3,091 | Catalog and ranking confirm analytics and feature flags | All managed. Potential source of rollout context. Route execution untested. |
| Supabase Management (`supabase`) | 173 | Catalog and ranking confirm project and function management | All managed. Potential source of project metadata. Route execution untested. |

No cross-platform provider data was retrieved beyond GitHub. Jira, Linear, Slack, CircleCI and PagerDuty were absent from this specific 55-service response. Prioritize Sentry or Vercel based on an authorized connection and correlation-ready demo data. OSV offers a public advisory lookup for a separate defensive dependency-triage scenario. Avoid assuming that a catalog listing or provider-level public count implies a particular read is callable.


