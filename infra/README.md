# KiwiAsk infrastructure (M0, M1)

`main.bicep` deploys the resources into one resource group. The M1 API (Container Apps)
lives in the `app.bicep` module and is only deployed with `DEPLOY_APP=true`
(see [Deploy the API](#deploy-the-api-m1-t6)):

| Resource | Default name |
| --- | --- |
| Foundry resource (AI Services, Entra ID only, API keys disabled) | `ais-kiwiask-dev` |
| Foundry project | `proj-kiwiask-dev` |
| Model deployments (GlobalStandard, created one after another) | `chat-mini` (gpt-5-mini, 20K TPM), `embed-small` (text-embedding-3-small, 50K TPM) |
| Log Analytics workspace + Application Insights | `log-kiwiask-dev`, `appi-kiwiask-dev` |
| Key Vault (RBAC, soft delete 7 days, no purge protection) | set in `main.bicepparam` |
| Azure AI Search (Free tier, RBAC only, semantic ranker free plan) — M1 | set in `main.bicepparam` |
| Document Intelligence (S0, pay per page, Entra ID only) — M1 | `di-kiwiask-dev` |
| Container Apps environment (Consumption, logs via Azure Monitor to `log-kiwiask-dev`) — M1, `app.bicep` | `cae-kiwiask-dev` |
| Container App (system-assigned identity, HTTPS only, 0–1 replicas, built-in Entra ID auth) — M1, `app.bicep` | `ca-kiwiask-api` |
| Role assignments for the Container App identity — M1 | Search Index Data Reader (Search), Cognitive Services OpenAI User (Foundry) |
| Role assignments for `PRINCIPAL_ID`, scoped to single resources | Cognitive Services OpenAI User (Foundry), Key Vault Secrets Officer (Key Vault), Search Service Contributor + Search Index Data Contributor (Search), Cognitive Services User (Document Intelligence) |

All resources are tagged `project=kiwi-ask`.

## Before you deploy

1. Check the model versions are still available in the region:

   ```bash
   az cognitiveservices model list -l australiaeast \
     --query "[?model.name=='gpt-5-mini' || model.name=='text-embedding-3-small'].{name:model.name, version:model.version}" -o table
   ```

   If a version differs, update `chatDeployment` / `embedDeployment` in `main.bicep`.

2. Make sure `keyVaultName` and `searchName` in `main.bicepparam` are not taken (Key Vault names are
   global, and deleted vaults keep their name during soft delete).

3. Set your object ID (read by `main.bicepparam`, never committed):

   ```bash
   export PRINCIPAL_ID=$(az ad signed-in-user show --query id -o tsv)
   ```

## Validate, preview, deploy

```bash
az bicep build -f infra/main.bicep
az bicep lint -f infra/main.bicep

az group create -n rg-kiwiask-dev -l australiaeast --tags project=kiwi-ask

# Preview only: shows what would be created, changes nothing.
az deployment group what-if -g rg-kiwiask-dev \
  -f infra/main.bicep -p infra/main.bicepparam

# Deploy after reviewing the what-if output.
az deployment group create -g rg-kiwiask-dev \
  -f infra/main.bicep -p infra/main.bicepparam \
  --query properties.outputs
```

Put the outputs into `.env`: `openAIEndpoint` → `AZURE_OPENAI_ENDPOINT`,
`searchEndpoint` → `SEARCH_ENDPOINT`, `docIntelEndpoint` → `DOCINTEL_ENDPOINT`.

Free-tier notes: one free Search service and one F0 Document Intelligence resource
per subscription; a free Search service may be removed after long inactivity
(re-run the deployment and the ingestion to restore it).
Role assignments can take a few minutes before calls succeed.

## Deploy the API (M1 T6)

The API runs on Container Apps from the public image `ghcr.io/hxush158/kiwi-ask`.
Only the owner can call it: every path, `/healthz` included, needs an Entra ID token.
These steps are run by the owner; nothing here uses an API key or a client secret.

### 1. App registration (once)

Bicep does not create Entra ID objects, so the API's app registration is made with the CLI.
Access is limited in three independent layers (defence in depth):

1. **Single-tenant** (`AzureADMyOrg`): accounts from other tenants cannot get a token.
2. **Assignment required** on the service principal, with only you assigned: Entra ID
   refuses to issue a token for this API to anyone else in the tenant. Exception, from
   Microsoft's docs: "If the user is a Global Administrator, user assignment requirement
   will not be applicable." Layer 3 still applies to them.
3. **`allowedPrincipals`** in the Container App's auth config (`app.bicep`): even with a
   valid token, only your object ID is let through.

```bash
az login
export PRINCIPAL_ID=$(az ad signed-in-user show --query id -o tsv)

# Single-tenant app; v2 access tokens so the issuer matches openIdIssuer in app.bicep
# (login.microsoftonline.com/<tenant>/v2.0). No secret or certificate is ever added.
export API_CLIENT_ID=$(az ad app create --display-name kiwiask-api \
  --sign-in-audience AzureADMyOrg --requested-access-token-version 2 \
  --query appId -o tsv)
APP_OBJECT_ID=$(az ad app show --id "$API_CLIENT_ID" --query id -o tsv)

# Application ID URI: the audience Azure CLI asks for (--resource api://<client-id>).
az ad app update --id "$API_CLIENT_ID" --identifier-uris "api://$API_CLIENT_ID"

# Azure CLI's client ID, taken from the appid claim of your current az token (an ARM
# token, v1, so the claim is appid). Not "az ad sp show": that fails on a new tenant,
# where Azure CLI's first-party service principal doesn't exist yet.
AZ_CLI_APP_ID=$(az account get-access-token --query accessToken -o tsv | python3 -c "import base64,json,sys; p=sys.stdin.read().split('.')[1]; p+='='*(-len(p)%4); print(json.loads(base64.urlsafe_b64decode(p))['appid'])")
echo "$AZ_CLI_APP_ID"   # expected: 04b07795-8ddb-461a-bbee-02f9e1bf7b46

# Expose one delegated scope, then pre-authorize Azure CLI for it (two PATCH calls:
# the pre-authorization refers to the scope's id, so the scope must exist first).
SCOPE_ID=$(uuidgen | tr 'A-Z' 'a-z')
cat > /tmp/kiwiask-api-scope.json <<JSON
{"api": {"requestedAccessTokenVersion": 2, "oauth2PermissionScopes": [{
  "id": "$SCOPE_ID", "value": "access_as_user", "type": "User", "isEnabled": true,
  "adminConsentDisplayName": "Call the KiwiAsk API",
  "adminConsentDescription": "Allows the app to call the KiwiAsk API as the signed-in user.",
  "userConsentDisplayName": "Call the KiwiAsk API",
  "userConsentDescription": "Allows the app to call the KiwiAsk API as you."}]}}
JSON
az rest --method PATCH --uri "https://graph.microsoft.com/v1.0/applications/$APP_OBJECT_ID" \
  --headers Content-Type=application/json --body @/tmp/kiwiask-api-scope.json

cat > /tmp/kiwiask-api-preauth.json <<JSON
{"api": {"preAuthorizedApplications": [
  {"appId": "$AZ_CLI_APP_ID", "delegatedPermissionIds": ["$SCOPE_ID"]}]}}
JSON
az rest --method PATCH --uri "https://graph.microsoft.com/v1.0/applications/$APP_OBJECT_ID" \
  --headers Content-Type=application/json --body @/tmp/kiwiask-api-preauth.json

# Service principal: assignment required, and only you assigned (default access,
# appRoleId all zeros, because the app defines no app roles).
SP_ID=$(az ad sp create --id "$API_CLIENT_ID" --query id -o tsv)
az ad sp update --id "$SP_ID" --set appRoleAssignmentRequired=true
az rest --method POST \
  --uri "https://graph.microsoft.com/v1.0/servicePrincipals/$SP_ID/appRoleAssignedTo" \
  --headers Content-Type=application/json \
  --body "{\"principalId\": \"$PRINCIPAL_ID\", \"resourceId\": \"$SP_ID\", \"appRoleId\": \"00000000-0000-0000-0000-000000000000\"}"

# Check: the scope survived the second PATCH, Azure CLI is pre-authorized, assignment is required.
az ad app show --id "$API_CLIENT_ID" \
  --query "{uri: identifierUris, scopes: api.oauth2PermissionScopes[].value, preAuth: api.preAuthorizedApplications[].appId, tokenVersion: api.requestedAccessTokenVersion}"
az ad sp show --id "$SP_ID" --query appRoleAssignmentRequired
echo "API_CLIENT_ID=$API_CLIENT_ID"   # keep it: main.bicepparam reads it from the environment
```

If the scope list is empty after the second PATCH, run the first PATCH again with
`preAuthorizedApplications` added to the same `api` object.

### 2. Image

1. Merge the PR that adds `.github/workflows/image.yml`. The push to `main` builds the
   image and pushes `ghcr.io/hxush158/kiwi-ask:<commit sha>` and `:latest`
   (or run the **Image** workflow by hand: Actions → Image → Run workflow).
2. Make the package public (one-time; the first push creates it as private). On GitHub:
   your profile → **Packages** → `kiwi-ask` → **Package settings** → **Danger Zone** →
   **Change visibility** → **Public**. Container Apps then pulls it without registry
   credentials. The image holds no secrets and no source documents.
3. Check an anonymous pull works: `docker pull ghcr.io/hxush158/kiwi-ask:<sha>` after
   `docker logout ghcr.io`.

### 3. Preview and deploy

Use the SHA tag (not `latest`) so each deployment names exactly one image.

```bash
# API versions used by app.bicep must be offered in the region (Search 2026-11-01 was not):
# Each command should print 2025-07-01.
for t in managedEnvironments containerApps containerApps/authConfigs; do
  az provider show -n Microsoft.App \
    --query "resourceTypes[?resourceType=='$t'].apiVersions[]" -o tsv | grep -x 2025-07-01
done

export PRINCIPAL_ID=$(az ad signed-in-user show --query id -o tsv)
export API_CLIENT_ID=<client ID from step 1>
export CONTAINER_IMAGE=ghcr.io/hxush158/kiwi-ask:<commit sha>
export DEPLOY_APP=true

az deployment group what-if -g rg-kiwiask-dev \
  -f infra/main.bicep -p infra/main.bicepparam

az deployment group create -g rg-kiwiask-dev \
  -f infra/main.bicep -p infra/main.bicepparam \
  --query properties.outputs.appUrl.value -o tsv
```

The what-if should show only additions: the environment, its diagnostic setting, the
Container App, its auth config and two role assignments. Existing resources stay unchanged.
`DEPLOY_APP=true` without `CONTAINER_IMAGE` or `API_CLIENT_ID` fails with a message that
says which one is missing. Role assignments can take a few minutes to apply after the
first deployment.

### 4. Smoke test

```bash
APP_URL=$(az deployment group show -g rg-kiwiask-dev -n main \
  --query properties.outputs.appUrl.value -o tsv)

# No token: 401 for both (the first call may take a while: min replicas is 0).
curl -s -o /dev/null -w "healthz no token: %{http_code}\n" "$APP_URL/healthz"
curl -s -o /dev/null -w "ask no token: %{http_code}\n" -X POST "$APP_URL/ask" \
  -H "Content-Type: application/json" -d '{"question": "What is a pet bond?"}'

# Owner token: 200 and a cited answer.
TOKEN=$(az account get-access-token --resource "api://$API_CLIENT_ID" --query accessToken -o tsv)
# Which audience and token version arrived. Azure CLI asks for api://<client-id>, but
# the API issues v2 tokens, whose aud is the bare client ID: so both allowedAudiences
# entries in app.bicep matter (the deployed app saw aud=<client-id>, ver 2.0).
python3 -c "import base64,json,sys; p=sys.argv[1].split('.')[1]; p+='='*(-len(p)%4); c=json.loads(base64.urlsafe_b64decode(p)); print('aud', c['aud'], 'ver', c['ver'])" "$TOKEN"

curl -s -o /dev/null -w "healthz owner: %{http_code}\n" -H "Authorization: Bearer $TOKEN" "$APP_URL/healthz"
curl -s -X POST "$APP_URL/ask" -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"question": "My landlord raised the rent 8 months ago. Can they raise it again now?", "agency": "tenancy"}' \
  | python3 -m json.tool
```

Expected: `401`, `401`, then `200` and a JSON answer with `"answered": true`, citations and
notices. Paste the output (without the token) into the PR.

App logs: Log Analytics workspace `log-kiwiask-dev`, table `ContainerAppConsoleLogs`
(one JSON line per `/ask` request: timings, token usage, whether it answered).

## Tear down

```bash
az group delete -n rg-kiwiask-dev
az keyvault purge -n <keyVaultName>   # frees the Key Vault name after soft delete
```
