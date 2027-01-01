# Deployment preparation

## Public demonstration

Use **Cloudflare Pages Direct Upload** for the generated static directory. Pages serves static assets on its free plan. Upload the generated public directory only after review. The public directory contains HTML, a stylesheet, a filtered evidence summary, health marker, HTTP header policy and license notices. The browser has no provider or agent API and cannot start Docker jobs or spend hosted credits. [Cloudflare Pages pricing](https://developers.cloudflare.com/pages/functions/pricing/) · [Direct Upload](https://developers.cloudflare.com/pages/get-started/direct-upload/) · [Response headers](https://developers.cloudflare.com/pages/configuration/headers/)

The **live operator service** stays on a private workstation or a dedicated Linux VM with Docker and a local account. The Python dashboard binds to loopback and its browser token is a same-origin safeguard. It does not provide remote identity, multi-tenant isolation, or a public API gateway. A Docker socket gives its holder substantial control over the Docker host. Keep it out of public containers and reverse proxies. A private deployment can use rootless Docker if its host meets the user namespace prerequisites. Cloudflare Pages does not supply a host Docker daemon for the watcher, worktree isolation, or disposable test jobs. [Docker Engine security](https://docs.docker.com/engine/security/) · [Rootless Docker](https://docs.docker.com/engine/security/rootless/)

## Windows release and Cloudflare Pages

The reviewed Direct Upload directory is `.local/final-submission/cloudflare-pages` under the private checkout. The identical ZIP is `.local/final-submission/mergemind-public-demo.zip`. The release contains 13 static files at the root, including the interactive dependency graph assets and three public evidence downloads. The recorded assessments are 24/100 local and 66/100 live with partial external coverage. The downloadable JSON is a filtered, independently signed public projection. The source reports and their local HMAC signing key stay in the operator's runtime.

Check the reviewed artifact from the repository root before uploading.

```powershell
$releaseZip = Join-Path (Get-Location) '.local/final-submission/mergemind-public-demo.zip'
$expected = '09ba2fb4940acfff1efd0d17bea31dfe0debb8498ccd1bc893aeb7867bba607'
if ((Get-FileHash -LiteralPath $releaseZip -Algorithm SHA256).Hash.ToLowerInvariant() -ne $expected) {
    throw 'The ZIP does not match the reviewed release.'
}
```

After explicit publication approval, open **Workers & Pages → Create application → Get started → Drag and drop your files**. Enter an available Pages project name, upload only the reviewed ZIP, and select **Deploy site**. Use the URL Cloudflare assigns. For a later update to an existing Direct Upload project, select **Create a new deployment** and choose the intended environment. No build command, environment variables, secrets, or GitHub connection are needed. [Cloudflare Pages dashboard instructions](https://developers.cloudflare.com/pages/get-started/direct-upload/#drag-and-drop)

Check the assigned HTTPS URL in a private browser window and at a mobile viewport. Confirm the recorded label, both assessment scores, the partial coverage indicator, the advisory list, and the license and notices links. Download the public evidence summary and compare its SHA-256 with the deployment directory. Check that HTTPS responses apply the headers in `_headers`. Verify that private paths return no private information. Pages may serve the static home document for an unknown path. Use the actual response body when checking those paths.

```powershell
$site = (Read-Host 'Enter the assigned HTTPS Pages URL').TrimEnd('/')
$download = Join-Path ([IO.Path]::GetTempPath()) ('mergemind-evidence-' + [Guid]::NewGuid() + '.json')
Invoke-WebRequest -Uri "$site/evidence.json" -OutFile $download
$built = Get-FileHash -LiteralPath '.local/final-submission/cloudflare-pages/evidence.json' -Algorithm SHA256
if ((Get-FileHash -LiteralPath $download -Algorithm SHA256).Hash -ne $built.Hash) {
    throw 'The deployed evidence differs from the reviewed artifact.'
}
(Invoke-WebRequest -Uri "$site/").Headers['Content-Security-Policy']
Remove-Item -LiteralPath $download
```

Check the graph node inspector and local/live selector on desktop and mobile. Download `evidence.json`, `evidence.json.sig`, and `allowed-signers.txt` to the same folder. The reviewed Ed25519 release key fingerprint is `SHA256:CBvSl7blxcy3+B0epuNZyCVugexe4vts4FgPK91nits`. Compare this fingerprint through a trusted copy of this guide.

```powershell
ssh-keygen -lf allowed-signers.txt
cmd /c 'ssh-keygen -Y verify -f allowed-signers.txt -I mergemind-demo -n mergemind-public-evidence -s evidence.json.sig < evidence.json'
```

## Publish the GitHub repository

After explicit publication approval, create an empty public repository at [GitHub New Repository](https://github.com/new) under the approved owner. Leave GitHub's README, license, and gitignore initialization options clear. Authenticate with Git Credential Manager or `gh auth login`. From the local MergeMind repository, run the following with the chosen owner and repository name. [GitHub's publication instructions](https://docs.github.com/en/migrations/importing-source-code/using-the-command-line-to-import-source-code/adding-locally-hosted-code-to-github)

```powershell
git status --short
git log -1 --oneline
$owner = Read-Host 'GitHub owner or organization'
$repository = Read-Host 'Empty public repository name'
git remote add origin "https://github.com/$owner/$repository.git"
if ($LASTEXITCODE) { throw 'Check the existing remote before continuing.' }
git remote -v
git push -u origin main
```

Open the repository URL signed out. Check the release commit, README, architecture and notices, and confirm the tracked tree contains no local runtime or credentials. Copy the GitHub and Pages URLs into the submission only after the organizer eligibility and portal checks in the [submission checklist](SUBMISSION.md).

## Reproduce a fresh live run on Windows

From the source checkout, configure `PRODUCK_API_KEY` and `NVIDIA_API_KEY` in the ignored `.env` and start Docker Desktop with Linux containers. If recording, show the public evidence or sanitized output and keep `.env` and private logs off screen.

```powershell
py -3.12 -m venv .venv
$demoPython = (Resolve-Path '.venv/Scripts/python.exe').Path
& $demoPython -m pip install --require-hashes -r requirements.lock
if ($LASTEXITCODE) { throw 'Dependency installation failed.' }
& $demoPython -m mergemind sandbox
if ($LASTEXITCODE) { throw 'Sandbox setup failed.' }
$demoOutput = Join-Path '.local' ('demo-' + [Guid]::NewGuid().ToString('N'))
& $demoPython -m mergemind.public_demo --live --output $demoOutput
if ($LASTEXITCODE) { throw 'The live evidence check did not complete. Inspect the private result.' }
```

The command runs the controlled downgrade in an isolated checkout with remote publication disabled. It prints the private runtime location and run IDs. In the same PowerShell window, set `$env:PROWL_HOME` to the printed runtime, then run `& $demoPython -m mergemind audit --strict $liveRunId`, with `$liveRunId` set to the printed live ID. Omitting `--live` runs the local-only demonstration without hosted provider calls. Each fresh live run reflects the responses available at that time.

## Local build and smoke test

Generate the static directory with `python -m mergemind.public_demo --output .local/demo-public`. Add `--live` only when you intend to run the controlled fixture with the configured Produck and NVIDIA keys. The live demo needs an available Docker engine and the sandbox image from `python -m mergemind sandbox`. If the controlled dependency image is missing, set `PROWL_DOCKER_AUTOBUILD=1` for this trusted fixture.

```bash
docker build -t mergemind-demo:local -f deploy/public.Dockerfile .local/demo-public
docker run --rm --read-only --cap-drop=ALL --security-opt=no-new-privileges \
  --pids-limit=64 --memory=128m -p 127.0.0.1:8780:8080 mergemind-demo:local
```

The container runs as UID 65532 and copies an explicit allowlist of public files. It has no mounted runtime, secrets, source checkout, or Docker socket. Its `/healthz` file is a liveness marker. The private dashboard has `GET /healthz` for HTTP liveness and `GET /readyz` for an active watcher in a valid, unpaused epoch. Readiness returns 503 when the watcher is absent or stopped. Both private endpoints use the local Host restriction.

Build the Python package locally with `python -m pip wheel --no-deps -w .local/wheels .`. The inherited sample checkout and judge assets remain part of the source repository. Use the checkout for replay demonstrations and judge execution.

## Private operator state and evidence

Set `PROWL_HOME` in the process environment before startup. Use a private persistent path for its runs, outbox, inbox, epoch files, and signing key. Keep the watched Git workspace and repository mirrors on private persistent storage. Back up traces and the signing key under appropriate filesystem access controls. Run one operator instance for a given runtime directory. Treat provider billing limits and credential rotation as operator responsibilities.

Use `.env.example` for replay-first defaults. Keep `PROWL_GITHUB_PUBLISH=0` and strict sandboxing enabled. Run Docker-dependent checks on the private host rather than opening operator routes to the Internet. Docker tests use ephemeral containers with networking disabled, a read-only source mount, and a scrubbed environment. Dependency image builds are a separately controlled operation.

The final demo prints a private runtime path and two investigation IDs. To export the original signed report bytes locally, set `PROWL_HOME` to that runtime. Set `LIVE_RUN_ID` to the printed live ID and run:

```bash
python -m mergemind audit --strict "$LIVE_RUN_ID"
python -c "from pathlib import Path; import sys; from mergemind.investigator import export; Path(sys.argv[2]).write_bytes(export(sys.argv[1]).encode())" "$LIVE_RUN_ID" .local/signed-investigation.json
```

`export` checks the signing key, trace and recorded report digest. Publish only the generated static projection. Its public JSON is a filtered summary of a verified local run. The original report, signed trace and HMAC key remain in private runtime storage.
