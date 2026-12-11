// KiwiAsk M1 API: Container Apps environment, Container App, its roles and
// built-in Entra ID authentication. Deployed from main.bicep when deployApp=true.
//
// API versions checked against Microsoft Learn template reference (2026-12-11):
//   Microsoft.App/* 2025-07-01 (stable; 2026-07-01 is newer, older one chosen
//   for wider regional rollout, see infra/README.md for the availability check)
//   Microsoft.Insights/diagnosticSettings 2021-05-01-preview (the version the
//   reference's own examples use; newest non-preview is 2016-09-01)

@description('Azure region.')
param location string

@description('Tags applied to every resource.')
param tags object

@description('Container Apps environment name.')
param environmentName string

@description('Container App name.')
param appName string

@description('Full image reference with the commit SHA tag, e.g. ghcr.io/hxush158/kiwi-ask:<sha>.')
@minLength(1)
param containerImage string

@description('Existing Log Analytics workspace that receives the environment logs.')
param logAnalyticsName string

@description('Existing Foundry (AI Services) account: the app gets Cognitive Services OpenAI User on it.')
param foundryName string

@description('Existing AI Search service: the app gets Search Index Data Reader on it.')
param searchName string

@description('Client (application) ID of the API app registration created by the owner (infra/README.md).')
@minLength(36)
@maxLength(36)
param apiClientId string

@description('Object ID of the only user allowed to call the API.')
@minLength(36)
@maxLength(36)
param ownerPrincipalId string

@description('Chat model deployment name (CHAT_DEPLOYMENT).')
param chatDeploymentName string

@description('Embedding model deployment name (EMBED_DEPLOYMENT).')
param embedDeploymentName string

@description('Search index name (SEARCH_INDEX).')
param searchIndex string

@description('No-answer threshold on the 0-4 reranker scale (MIN_RERANKER_SCORE).')
param minRerankerScore string

// Built-in role definition IDs (checked against the Azure built-in roles reference).
var searchIndexDataReaderRoleId = '1407120a-92aa-4202-b7e9-c0e197c71c8f'
var cognitiveServicesOpenAIUserRoleId = '5e0bd9bd-7b93-4f28-af87-19fc36ad61bd'

resource logAnalytics 'Microsoft.OperationalInsights/workspaces@2026-03-01' existing = {
  name: logAnalyticsName
}

resource foundry 'Microsoft.CognitiveServices/accounts@2026-09-01' existing = {
  name: foundryName
}

resource search 'Microsoft.Search/searchServices@2025-05-01' existing = {
  name: searchName
}

// ---------- Environment (Consumption) ----------

// Logs go to Azure Monitor and from there, through the diagnostic setting
// below, to the existing workspace. The 'log-analytics' destination would need
// the workspace shared key in the template (and in deployment history); this
// route needs no key at all.
resource appEnvironment 'Microsoft.App/managedEnvironments@2025-07-01' = {
  name: environmentName
  location: location
  tags: tags
  properties: {
    // No workloadProfiles: a Consumption-only environment.
    appLogsConfiguration: {
      destination: 'azure-monitor'
    }
  }
}

resource environmentLogs 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'to-log-analytics'
  scope: appEnvironment
  properties: {
    workspaceId: logAnalytics.id
    logs: [
      {
        category: 'ContainerAppConsoleLogs'
        enabled: true
      }
      {
        category: 'ContainerAppSystemLogs'
        enabled: true
      }
    ]
  }
}

// ---------- Container App ----------

resource app 'Microsoft.App/containerApps@2025-07-01' = {
  name: appName
  location: location
  tags: tags
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    managedEnvironmentId: appEnvironment.id
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: true
        targetPort: 8000
        transport: 'auto'
        // HTTPS only: plain HTTP is redirected, never served.
        allowInsecure: false
      }
      // No registries block: the GHCR image is public. No secrets block.
    }
    template: {
      containers: [
        {
          name: 'api'
          image: containerImage
          resources: {
            cpu: json('0.25')
            memory: '0.5Gi'
          }
          env: [
            {
              name: 'AZURE_OPENAI_ENDPOINT'
              value: 'https://${foundry.properties.customSubDomainName}.openai.azure.com/'
            }
            {
              name: 'CHAT_DEPLOYMENT'
              value: chatDeploymentName
            }
            {
              name: 'EMBED_DEPLOYMENT'
              value: embedDeploymentName
            }
            {
              name: 'SEARCH_ENDPOINT'
              value: 'https://${search.name}.search.windows.net'
            }
            {
              name: 'SEARCH_INDEX'
              value: searchIndex
            }
            {
              name: 'MIN_RERANKER_SCORE'
              value: minRerankerScore
            }
          ]
          // TCP, not HTTP GET /healthz: /healthz never calls Azure, so an open
          // port on 8000 tells us the same thing (uvicorn is up). The docs do not
          // say whether HTTP probes pass through built-in auth; if they did, every
          // probe would get 401 and the revision would never become ready.
          // A TCP probe cannot be affected by the auth layer.
          probes: [
            {
              type: 'Liveness'
              tcpSocket: {
                port: 8000
              }
              periodSeconds: 30
            }
            {
              type: 'Readiness'
              tcpSocket: {
                port: 8000
              }
              periodSeconds: 10
            }
          ]
        }
      ]
      scale: {
        minReplicas: 0
        maxReplicas: 1
      }
    }
  }
}

// ---------- Roles for the app's identity (one resource each) ----------

resource searchReaderAssignment 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(search.id, app.id, searchIndexDataReaderRoleId)
  scope: search
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', searchIndexDataReaderRoleId)
    principalId: app.identity.principalId
    principalType: 'ServicePrincipal'
  }
}

resource openAIUserAssignment 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(foundry.id, app.id, cognitiveServicesOpenAIUserRoleId)
  scope: foundry
  properties: {
    roleDefinitionId: subscriptionResourceId(
      'Microsoft.Authorization/roleDefinitions',
      cognitiveServicesOpenAIUserRoleId
    )
    principalId: app.identity.principalId
    principalType: 'ServicePrincipal'
  }
}

// ---------- Built-in authentication (spec D4) ----------

// API mode: bearer tokens only, no browser sign-in, no client secret.
// Three layers, each enough on its own to stop other users:
//   1. the app registration is single-tenant (AzureADMyOrg),
//   2. its service principal requires assignment and only the owner is assigned,
//      so Entra ID will not issue a token to anyone else,
//   3. allowedPrincipals below accepts only the owner's object ID.
resource auth 'Microsoft.App/containerApps/authConfigs@2025-07-01' = {
  parent: app
  name: 'current'
  properties: {
    platform: {
      enabled: true
    }
    globalValidation: {
      // No login redirect: a request without a valid token gets 401.
      unauthenticatedClientAction: 'Return401'
    }
    httpSettings: {
      requireHttps: true
    }
    identityProviders: {
      azureActiveDirectory: {
        enabled: true
        registration: {
          clientId: apiClientId
          openIdIssuer: '${environment().authentication.loginEndpoint}${tenant().tenantId}/v2.0'
        }
        validation: {
          // v1 tokens carry the Application ID URI as audience, v2 tokens the
          // client ID. The deployed app received aud = the bare client ID (v2 token),
          // so both entries are needed.
          allowedAudiences: [
            'api://${apiClientId}'
            apiClientId
          ]
          defaultAuthorizationPolicy: {
            allowedPrincipals: {
              identities: [
                ownerPrincipalId
              ]
            }
          }
        }
      }
    }
  }
}

@description('Public URL of the API (all paths need an Entra ID token).')
output appUrl string = 'https://${app.properties.configuration.ingress.fqdn}'

@description('Object ID of the app\'s managed identity.')
output appPrincipalId string = app.identity.principalId
