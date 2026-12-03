// PRP-109 item 5: identity roles the north-star governance profile needs, for the API and workers
// identities, each at the scope of one named resource, never the vault, the account or the group.
//   - Key Vault Crypto User on the interaction content key (ns-interaction-kek): wrap and unwrap of
//     the per-interaction data keys.
//   - Storage Blob Data Contributor on the interaction content blob container.
// Role assignment names derive from the scope id, the principal id and the role, like the sibling
// modules, so a recreated site (new principal id) gets a new name instead of an ARM clash with the
// assignment left behind by the old principal.
//
// main.bicep deploys this module only when governanceProfile is north-star, after it created the
// key and the container. An empty keyName skips the two key assignments (no Key Vault deployed).
targetScope = 'resourceGroup'

@description('Object (principal) id of the API managed identity.')
param apiPrincipalId string

@description('Object (principal) id of the workers managed identity.')
param workersPrincipalId string

@description('Name of the existing Key Vault in this resource group. Ignored when keyName is empty.')
param vaultName string = ''

@description('Name of the existing interaction content key in that vault. Empty skips the Key Vault Crypto User assignments.')
param keyName string = ''

@description('Name of the existing storage account in this resource group.')
param storageAccountName string

@description('Name of the existing interaction content blob container.')
param containerName string

// Built-in role definition ids (GUIDs).
var keyVaultCryptoUser = '12338af0-0e69-4776-bea7-57ae8d297424'
var storageBlobDataContributor = 'ba92f5b4-2d11-453d-a403-e96b0029c9fe'

resource vault 'Microsoft.KeyVault/vaults@2023-07-01' existing = if (!empty(keyName)) {
  name: empty(vaultName) ? 'unused' : vaultName
}

resource interactionKey 'Microsoft.KeyVault/vaults/keys@2023-07-01' existing = if (!empty(keyName)) {
  parent: vault
  name: empty(keyName) ? 'unused' : keyName
}

resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' existing = {
  name: storageAccountName
}

resource blobService 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' existing = {
  parent: storage
  name: 'default'
}

resource interactionContent 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' existing = {
  parent: blobService
  name: containerName
}

resource apiKeyCryptoUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(keyName)) {
  scope: interactionKey
  name: guid(interactionKey.id, apiPrincipalId, keyVaultCryptoUser)
  properties: {
    principalId: apiPrincipalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', keyVaultCryptoUser)
  }
}

resource workersKeyCryptoUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(keyName)) {
  scope: interactionKey
  name: guid(interactionKey.id, workersPrincipalId, keyVaultCryptoUser)
  properties: {
    principalId: workersPrincipalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', keyVaultCryptoUser)
  }
}

resource apiInteractionBlob 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: interactionContent
  name: guid(interactionContent.id, apiPrincipalId, storageBlobDataContributor)
  properties: {
    principalId: apiPrincipalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', storageBlobDataContributor)
  }
}

resource workersInteractionBlob 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: interactionContent
  name: guid(interactionContent.id, workersPrincipalId, storageBlobDataContributor)
  properties: {
    principalId: workersPrincipalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', storageBlobDataContributor)
  }
}
