# Recorded platform on Cloudflare Workers

The full public preview runs at [127.0.0.1:8780](http://127.0.0.1:8780/). The private app remains on [127.0.0.1:8765](http://127.0.0.1:8765/). The public site uses the same eleven workspaces, frontend shell, Inter assets, dependency graph, and walkthrough. It serves archived data through static JSON files. Private controls require the local app, including issue submission, new investigations, Stop/Resume, and publishing.

## Recording provenance

- The archived synthetic shop PR review, CI repair, and issue triage are inherited [prOwl evaluation runs](../tests/eval/RESULTS.md). Their source hash chains checked out. The historical HMAC signatures could not be independently verified with the local installation's key. The public timelines omit private fields and raw trace bytes.
- The recorded 24/100 local and 66/100 live Blast Radius reports passed verification using the originating installation's private signing key. The public download is the separately signed evidence summary. Use the commands and trusted public key fingerprint in the [signature verification instructions](DEPLOYMENT.md#windows-release-and-cloudflare-pages).
- GitHub public repository metadata and PR listing, OSV advisories, and NVIDIA Nemotron tool results come from the [Phase 7 live investigation](PHASE_7.md). Managed GitHub execution remains unverified. Sentry and Vercel are optional. The local and live assessments used the same pinned commits, with partial external coverage in the live result.
- The [upstream notices](../THIRD_PARTY_NOTICES.md) distinguish inherited features from original MergeMind work.

## Update the existing asset-only Worker

The upload ZIP is `.local/public-platform/mergemind-platform-worker.zip` from the source checkout. Its asset files sit directly at the ZIP root. Use the exact existing **Worker name** from the Cloudflare dashboard. The PowerShell commands below extract the archive into a fresh folder and deploy from an explicit configuration. Run them only after approval. [Cloudflare Workers Static Assets](https://developers.cloudflare.com/workers/static-assets/) · [HTML handling](https://developers.cloudflare.com/workers/static-assets/routing/advanced/html-handling/)

```powershell
$zip = (Resolve-Path '.local/public-platform/mergemind-platform-worker.zip').Path
$expected = 'da61bb8b867af9793c0c7de0a8ba303eccfa13991415abb8f7046c0daaa3eefe'
if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant() -ne $expected) {
    throw 'The ZIP does not match the reviewed Worker release.'
}
$deployment = Join-Path ([IO.Path]::GetTempPath()) ('mergemind-worker-' + [Guid]::NewGuid().ToString('N'))
$assets = Join-Path $deployment 'assets'
Expand-Archive -LiteralPath $zip -DestinationPath $assets
$worker = (Read-Host 'Existing Cloudflare Worker name').Trim()
if ($worker -notmatch '^[a-z0-9][a-z0-9-]*$') { throw 'Check the Worker name in Cloudflare.' }
$config = Join-Path $deployment 'wrangler.json'
@{
    name = $worker
    compatibility_date = '2026-12-31'
    assets = @{
        directory = './assets'
        html_handling = 'drop-trailing-slash'
        not_found_handling = 'none'
    }
} | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $config -Encoding ascii

Push-Location $deployment
try {
    npx.cmd wrangler login
    if ($LASTEXITCODE) { throw 'Wrangler login failed.' }
    npx.cmd wrangler deploy --config $config
    if ($LASTEXITCODE) { throw 'Worker deployment failed.' }
} finally {
    Pop-Location
}
```

For a Worker that also has a script, custom domains, route settings or bindings defined in a Wrangler project, deploy through its existing configuration. Set its `assets.directory` to the extracted folder and its HTML handling to `drop-trailing-slash`. Keep the existing Worker name and other settings. Use the assigned URL already associated with that Worker. Check the overview, all ten other navigation links, the two assessment scores, and the three public evidence downloads in a signed-out browser. Unknown paths and `/api/state` should return no application data.

The local release passed all eleven route checks at 1440px and 390px. Chromium exercised the sidebar, all three captured workflows, graph selection and snapshot switching, disabled private controls, and the three public downloads without operator API requests or JavaScript exceptions. The 64 targeted Python tests passed. The archive was checked for private credential and signing-key values, host paths in data and unexpected files.

## Rebuild from private source reports

Use the matching Phase 7 private runtime and its HMAC key along with the previously reviewed signed public summary. These inputs are local prerequisites and must stay outside the upload directory.

```powershell
$env:PROWL_HOME = (Resolve-Path '.local/p7/public-demo-aawun1iz').Path
$env:PROWL_TRACE_KEY = Join-Path $env:PROWL_HOME '.trace.key'
python -m mergemind.web.public_platform --output .local/platform-rebuilt `
  --local-id blast-27d1e1e2838f4c4dbfb67e58642c97ef `
  --live-id blast-f1d35a2449664568b4ee2ef2011eeb8d `
  --signed-assets .local/final-submission/cloudflare-pages
```
