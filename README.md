# KiwiAsk

[![CI](https://github.com/hxush158/kiwi-ask/actions/workflows/ci.yml/badge.svg)](https://github.com/hxush158/kiwi-ask/actions/workflows/ci.yml)

An AI assistant that answers questions about New Zealand public-service guidance
(Tenancy Services, Natural Hazards Commission Toka Tū Ake, ACC), built on Azure.
It is a learning and portfolio project: the goal is a small but production-minded
service, developed with coding agents and run like a real system.

## Why grounding matters

Early experiments asked `gpt-5-mini` whether a landlord may raise the rent again
eight months after the last increase. At all four reasoning levels the model got
the NZ rule wrong (one answer cited a 180-day interval; the rule is 12 months).
It also used an outdated agency name (EQC) and missed the statutory pet bond
introduced on 1 December 2025. More reasoning does not fix missing or stale
knowledge, so KiwiAsk grounds its answers in official guidance and cites it.

## Status

| Module | Scope | Status |
| --- | --- | --- |
| M0 Foundation | Azure environment as code, keyless auth, model-calling prototypes, CI | Done |
| M1 Document RAG | Ingest official guidance, hybrid search + semantic ranking, cited answers, deployed as an API | Done |
| M2 Evaluation & observability | Evaluation set as a CI gate, tracing, content safety | Next |
| M3 Operations | Alerts, load testing, incident drills, runbooks | Planned |
| M4 Routing agent (optional) | Route an enquiry across agencies, conversation memory | Planned |
| Copilot Studio companion | Low-code agent grounded in official sites; agent flow logs out-of-scope questions to Dataverse | Done (email notification dropped) |

## Architecture (M1)

```mermaid
flowchart LR
    owner["Owner<br/>(az account get-access-token)"] -- "HTTPS + Entra ID bearer token" --> auth
    gh["GitHub Actions"] -- "image (GITHUB_TOKEN)" --> ghcr["GHCR<br/>public image"]
    subgraph rg["Resource group rg-kiwiask-dev (Bicep)"]
        subgraph cae["Container Apps environment (Consumption)"]
            auth["Built-in auth<br/>(owner only, 401 otherwise)"] --> api["FastAPI /ask<br/>(managed identity, 0–1 replicas)"]
        end
        search["Azure AI Search<br/>kiwiask-m1 (hybrid + semantic)"]
        foundry["Microsoft Foundry<br/>chat-mini · embed-small"]
        mon["Log Analytics +<br/>Application Insights"]
        di["Document Intelligence"]
    end
    ghcr -. "pull" .-> api
    api -- "Search Index Data Reader" --> search
    api -- "Cognitive Services OpenAI User" --> foundry
    cae -. "logs (Azure Monitor)" .-> mon
    ingest["ingest (local)<br/>data/raw/*.pdf"] --> di
    ingest -- "embed + upload" --> search
```

Key decisions:

- **Keyless, least privilege.** API keys are disabled on the Foundry resource
  (`disableLocalAuth`). Callers authenticate with Entra ID, and RBAC roles are
  scoped to single resources, not the resource group or subscription.
- **Everything as code.** `infra/main.bicep` defines the whole environment. It was
  deployed to a fresh resource group and validated before the portal-built
  original was removed.
- **Owner-only API.** The API on Container Apps sits behind built-in Entra ID
  authentication: a single-tenant app registration that requires assignment, and an
  allow-list with one object ID. Requests without the owner's token get 401. The app
  reaches Search and the models with its managed identity, so no keys or secrets exist
  anywhere, including the image.
- **Provider-neutral client.** Models are called through the OpenAI SDK against the
  Azure v1 endpoint; code refers to deployment names from configuration, never to
  model names.

## Repository layout

```
infra/            Bicep for the Azure environment (see infra/README.md)
src/kiwi_ask/     Python package
  common/         Shared client setup (Entra ID token provider, v1 endpoint)
  m0_*.py         M0 prototypes: reasoning effort, streaming, structured output,
                  tool calling, embeddings
tests/            Unit tests (no Azure calls; CI has no credentials)
docs/             Development log
AGENTS.md         Instructions for coding agents working in this repo
Makefile          `make verify`: format check, lint, type check, tests
```

## Run it

Prerequisites: an Azure subscription, Azure CLI, [uv](https://docs.astral.sh/uv/)
and Python 3.11.

1. Deploy the infrastructure by following [infra/README.md](infra/README.md).
2. Create `.env` in the repository root:

   ```
   AZURE_OPENAI_ENDPOINT=https://<foundry-name>.openai.azure.com/
   CHAT_DEPLOYMENT=chat-mini
   EMBED_DEPLOYMENT=embed-small
   SEARCH_ENDPOINT=https://<search-name>.search.windows.net
   SEARCH_INDEX=kiwiask-m1
   DOCINTEL_ENDPOINT=https://<docintel-name>.cognitiveservices.azure.com/
   MIN_RERANKER_SCORE=1.5
   ```

3. Sign in and run:

   ```bash
   az login
   uv sync
   uv run kiwi-ask                              # one question, one answer
   uv run python -m kiwi_ask.m0_tools           # tool calling: rent-increase timing check
   uv run python -m kiwi_ask.m0_embedding       # semantic and cross-lingual similarity
   ```

4. Run the API locally (needs an ingested index, see `uv run python -m kiwi_ask.ingest`):

   ```bash
   uv run uvicorn kiwi_ask.app.main:app --port 8000
   curl -s -X POST localhost:8000/ask -H "Content-Type: application/json" \
     -d '{"question": "What is a pet bond?", "agency": "tenancy"}'
   ```

   Or from the container image. The container has no Azure CLI sign-in, so locally only
   `/healthz` works; on Azure, `/ask` uses the app's managed identity:

   ```bash
   docker build -t kiwi-ask .
   docker run --rm -p 8000:8000 --env-file .env kiwi-ask   # GET localhost:8000/healthz
   ```

5. Deploy the API to Container Apps (owner-only, Entra ID): follow
   [infra/README.md → Deploy the API](infra/README.md#deploy-the-api-m1-t6).

6. Check everything before committing: `make verify`.

## How it is built

Development follows a "spec → task → agent → verify → review" loop:

- **AGENTS.md** gives coding agents the project's conventions and rules.
- **`make verify`** is the definition of done for every change, and GitHub Actions
  runs it on every pull request.
- **[docs/ai-workflow.md](docs/ai-workflow.md)** (in Chinese) records each task:
  how it was specified, what the checks caught, and where agent or model output
  was wrong and how that was found.
- **[docs/copilot-studio.md](docs/copilot-studio.md)** records a low-code companion
  built in Microsoft Copilot Studio: tenant and licensing setup, grounding in official
  sources, and four tested scenarios with full transcripts.
- **[docs/agent-flow.md](docs/agent-flow.md)** records an agent flow that logs
  out-of-scope questions to Dataverse: design, five test cases, and eight issues
  with their causes and fixes.

## Disclaimer

KiwiAsk is a personal learning project. It is not affiliated with Tenancy Services,
the Natural Hazards Commission or ACC, and its answers are not legal advice.
Always check the official source.
