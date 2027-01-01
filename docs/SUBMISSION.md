# Quackathon submission preparation

## Official December rules

The December event requires a public GitHub repository, a demo video, and a short write-up covering the project and use of Produck. A hosted URL is optional. Record the video under three minutes to satisfy both published wordings. The recorded static evidence page can accompany the required materials as the optional URL. It demonstrates results and offers an evidence download. The local run in the video can demonstrate how the agent generates those results. [Produck event site](https://hack.produck.dev/quack/#faq) · [Produck's Unstop listing](https://api.unstop.com/hackathons/quackathon-24-hour-coding-agent-hackathon-by-produck-produck-1864011)

The public rules require a fresh start at kickoff. The MIT license permits redistribution with notices. MergeMind includes the pre-existing prOwl application, and the workspace contains no verified written exception for competing with that baseline. Confirm the exception in writing and check the authenticated portal or organizer announcement for the deadline. The event site says December 30 kickoff at a time to be announced, with submission due 24 hours later. The Unstop listing gives December 30, 2026 at 8:00 p.m. IST as the deadline. The actual team portal status has not been verified. [Event schedule and rules](https://hack.produck.dev/quack/#schedule) · [Unstop listing](https://api.unstop.com/hackathons/quackathon-24-hour-coding-agent-hackathon-by-produck-produck-1864011)

Verified build trace and Produck workflow reuse are judging criteria. The published details refer to pairing the Codex or Claude Code plugin to the team, drawing the assigned theme, and passing `produck check` runs. MergeMind's hosted REST calls and private signed application reports verify product behavior. The team build trace, assigned theme, and replay-versus-cold comparison still need genuine supporting records if submitted. [Produck judging and build workflow](https://hack.produck.dev/quack/) · [Unstop judging criteria](https://api.unstop.com/hackathons/quackathon-24-hour-coding-agent-hackathon-by-produck-produck-1864011)

## Materials checklist

| Material | Status |
| --- | --- |
| Team portal, theme, actual deadline and reuse exception | Pending organizer or portal confirmation |
| Public GitHub URL | Local release prepared. Public repository and push require approval |
| Demo video URL or upload | Recording outline ready. Video pending |
| Short project and Produck write-up | Draft below |
| Optional deployed demo URL | [Deployment instructions](DEPLOYMENT.md). Local artifact verified. HTTPS URL and hosted verification pending |
| Team's verified Produck build trace and reuse results | Pending actual portal records |
| Technical evidence and attribution | [Phase 7 report](PHASE_7.md), [architecture](ARCHITECTURE.md), [MIT license](../LICENSE), [third-party notices](../THIRD_PARTY_NOTICES.md) |

Before entering links in the portal, open the repository and video in a signed-out browser to verify access. If including the optional demo, run the [hosted verification checklist](DEPLOYMENT.md#windows-release-and-cloudflare-pages) and label the link “Recorded evidence demo.” Save the portal confirmation after submission.

## Short write-up

MergeMind AI helps reviewers assess what a pull request could break and which tests are worth running. Its Blast Radius Intelligence compares pinned Git snapshots, traces dependency and import changes, and combines static findings with external verification. Produck lets the agent discover and validate read-only GitHub and OSV routes at runtime. GitHub contributes public repository context, while OSV provides exact-version advisories that affect deterministic risk and merge readiness. NVIDIA NIM returns structured findings citing verified evidence IDs.

In our controlled `requests` downgrade, local analysis scored 24/100. A subsequent signed assessment with live OSV evidence scored 66/100 and identified four introduced advisories, a potentially affected source module, and a candidate regression test. The synthetic commits had no matching public PR, so the result records partial coverage. The agent, original PR review, CI repair, triage and audit trail come from the MIT-licensed prOwl baseline. The redesigned workspaces, hosted Produck integration, dependency intelligence, advisory correlation and evidence-backed NIM analysis are MergeMind contributions.

## Recording outline

1. **0:00–0:25** — Name the inherited baseline, show the pinned change from `requests==2.32.5` to `2.19.1`, and explain the local risk score.
2. **0:25–1:35** — Run the [controlled live workflow](DEPLOYMENT.md#reproduce-a-fresh-live-run-on-windows). Show the automatic review-to-investigation handoff, GitHub and OSV status, and verified NVIDIA output. Label prerecorded clips with their execution date and use the actual statuses from the run.
3. **1:35–2:35** — Compare the real scores, show an introduced advisory, `shop/http_client.py`, and `tests/test_http_client.py`. Show strict local verification and the public summary download. Keep original signed export files and credentials private.

## Local publication checks

The final Pages artifact derives from two strictly verified source reports. Its filtered public evidence has a separate, downloadable OpenSSH signature. The signature was verified and rejected a modified assessment. The graph shows the affected source and candidate test path from the recorded analysis. Remote verification requires the assigned Pages URL after explicit deployment approval.

The source checkout retains the README, architecture document, MIT license, upstream commit provenance, Trap Pack notice, font license and placeholder-only `.env.example`. Historical prOwl evidence in `docs/site/` and fixture traces are intentional tracked material. Local runtime, private signing keys, virtual environments, build outputs, credentials and staging artifacts belong outside Git. Publication and submission are separate steps requiring approval.
