using 'main.bicep'

// Globally unique. Change the suffix if the name is taken.
param keyVaultName = 'kv-kiwiask-dev-01'

// Globally unique. Change the suffix if the name is taken.
param searchName = 'srch-kiwiask-dev'

// Your Entra object ID, read from the environment so it is not committed:
//   export PRINCIPAL_ID=$(az ad signed-in-user show --query id -o tsv)
param principalId = readEnvironmentVariable('PRINCIPAL_ID')

// M1 T6, API on Container Apps. All three come from the environment so that a
// plain deploy (no variables set) keeps deployApp=false and works before an image exists:
//   export API_CLIENT_ID=<app registration client ID>
//   export CONTAINER_IMAGE=ghcr.io/hxush158/kiwi-ask:<commit sha>
//   export DEPLOY_APP=true
param deployApp = bool(readEnvironmentVariable('DEPLOY_APP', 'false'))
param containerImage = readEnvironmentVariable('CONTAINER_IMAGE', '')
param apiClientId = readEnvironmentVariable('API_CLIENT_ID', '')
