# M1 T6: container image and deployment to Container Apps

Read first: `AGENTS.md`, then `docs/specs/m1-rag.md` sections **Decisions** D4 and D7,
**API**, **Infrastructure additions** and **Configuration**, then `infra/main.bicep` and
`infra/README.md`. The spec wins if this brief and the spec disagree; say so in the PR.
Check every Azure API version, role ID and auth setting against current Microsoft docs
before using it: Bicep API versions differ by region (see the Search 2026-11-01 failure
in the dev log).

## Goal

`POST /ask` runs on Azure Container Apps, pulled from a public GHCR image, reachable only
by the owner (Hui) with an Entra ID token: no token → 401, anyone else → 401 or 403.
No API keys or secrets anywhere.

## You own

- `Dockerfile`, `.dockerignore`
- `.github/workflows/image.yml` (new; do not change `ci.yml` except to reference it)
- `infra/main.bicep` and `infra/main.bicepparam`: additions only, existing resources
  unchanged. A module (`infra/app.bicep`) is fine if it keeps main.bicep readable.
- `infra/README.md` and the **Run it** / status parts of `README.md`

Do not change `src/` unless the container genuinely needs it (for example binding to
`0.0.0.0`); if so, stop and ask first.

## Requirements

### Image

- Python 3.11 slim base; install with `uv sync --locked --no-dev` (multi-stage so uv and
  build files are not in the final image); run as a non-root user; port 8000;
  `uvicorn kiwi_ask.app.main:app --host 0.0.0.0 --port 8000`.
- `.dockerignore` must exclude `.env`, `data/`, `.venv/`, `.git/`, tests and docs. The
  image must contain no secrets and no source documents (licences: we serve answers,
  not the documents).

### Image workflow

- Build on push to `main` when `src/**`, `Dockerfile`, `pyproject.toml` or `uv.lock`
  change, plus `workflow_dispatch`. Push to `ghcr.io/hxush158/kiwi-ask` tagged with the
  commit SHA and `latest`.
- Use `GITHUB_TOKEN` (no personal tokens), `permissions: contents: read, packages: write`
  for this workflow only. Pin actions to major versions as in `ci.yml`.
- The first push creates a private package; tell Hui how to make it public (one-time
  manual step on GitHub) so Container Apps can pull without registry credentials.

### Infrastructure

- Container Apps managed environment (Consumption) with logs going to the existing
  Log Analytics workspace. Prefer a keyless setup (Azure Monitor + diagnostic settings)
  over embedding the workspace shared key; explain the choice.
- Container App: system-assigned managed identity; external ingress on 8000; min replicas
  0, max 1; small CPU/memory; liveness and readiness probes on `/healthz`; environment
  variables `AZURE_OPENAI_ENDPOINT`, `CHAT_DEPLOYMENT`, `EMBED_DEPLOYMENT`,
  `SEARCH_ENDPOINT`, `SEARCH_INDEX`, `MIN_RERANKER_SCORE` taken from existing resources
  and parameters (no Document Intelligence: the API doesn't need it).
- Parameters: `containerImage` (full image reference with SHA tag) and `deployApp`
  (bool, default false) so `main.bicep` still deploys before an image exists.
- Roles for the app's identity, each scoped to one resource: Search Index Data Reader on
  Search; Cognitive Services OpenAI User on Foundry. Nothing else.
- Authentication (D4): Container Apps built-in auth with Microsoft Entra ID for an API
  (bearer tokens, no browser sign-in, no client secret). Unauthenticated requests → 401.
  Only Hui's object ID (`principalId`) is allowed. Audience = the app registration's
  Application ID URI.
- The app registration is created by Hui, not by Bicep. Write the `az ad app ...`
  commands in `infra/README.md`: create the app, set the Application ID URI, expose one
  scope, and pre-authorize Azure CLI so `az account get-access-token --resource
  api://<client-id>` works. Pass the client ID to Bicep with
  `readEnvironmentVariable('API_CLIENT_ID')` like `PRINCIPAL_ID`.
- Output the app URL.

## Checks (no Azure calls by you)

- `make verify` passes.
- `az bicep build` and `az bicep lint` are clean.
- If Docker is available locally: build the image, run it with `--env-file .env`, check
  `/healthz` returns 200 and that `.env` and `data/` are not in the image (`docker run
  --rm <image> ls -a /app`). If Docker isn't available, say so.

## Hui runs (write the exact commands in infra/README.md)

1. App registration commands.
2. Merge the image workflow first so an image exists; make the package public.
3. `what-if` with `deployApp=true` and the SHA-tagged image, then deploy.
4. Smoke test: `/healthz` and `/ask` without a token → 401; with
   `az account get-access-token --resource api://<client-id>` → 200 and a cited answer.

## Done when

- The spec's checklist items for the API are true: `POST /ask` works on Container Apps for
  the owner and returns 401 for anyone else; no API keys on any resource.
- README status: M1 Done, with the architecture updated (index, API, Container Apps).
- PR to `main` with your notes in the commit messages (decisions, doc checks, anything
  you got wrong), and Hui's smoke-test output added once he has run it.
- Don't edit `docs/ai-workflow.md`; Hui writes it.
