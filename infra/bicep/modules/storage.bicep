// Storage account: reuse-or-create. Shared key access disabled; access is by RBAC only.
targetScope = 'resourceGroup'

@description('Name of the storage account to create (3-24 lowercase alphanumerics). Ignored when reuse is set.')
@minLength(3)
@maxLength(24)
param name string

@description('Azure region for the account. Ignored when reuse is set.')
param location string

@description('Existing storage account resource id to reuse. Empty means create a new account.')
param reuse string = ''

@description('Resource tags applied to created resources only.')
param tags object = {}

@description('Public network access for the created account.')
@allowed(['Enabled', 'Disabled'])
param publicNetworkAccess string = 'Disabled'

@description('Storage SKU.')
@allowed(['Standard_LRS', 'Standard_GRS', 'Standard_ZRS'])
param skuName string = 'Standard_LRS'

@description('Key Vault URI (https, ends in the vault DNS suffix) that holds the customer-managed key. Used only with cmkKeyName.')
param cmkKeyVaultUri string = ''

@description('Name of the Key Vault key for customer-managed-key encryption of the created account. Empty keeps platform-managed keys (the default). Needs cmkKeyVaultUri and cmkIdentityId.')
param cmkKeyName string = ''

@description('Key version. Empty omits it so the account picks up new versions automatically.')
param cmkKeyVersion string = ''

@description('Resource id of the user-assigned managed identity that reads the key (Key Vault get, wrapKey, unwrapKey). Required with cmkKeyName: a key set at account creation needs a user-assigned identity.')
param cmkIdentityId string = ''

var cmkEnabled = !empty(cmkKeyName)
// Deliberate deploy-time failures (same pattern as main.bicep). Storage CMK availability in Azure
// Government is unverified, so it is refused there.
var cmkGate = { ok: '' }
var cmkGuard = cmkGate[(cmkEnabled && environment().name == 'AzureUSGovernment') ? 'cmk_unverified_in_government' : ((cmkEnabled && empty(cmkKeyVaultUri)) ? 'cmk_key_requires_cmkKeyVaultUri' : ((cmkEnabled && empty(cmkIdentityId)) ? 'cmk_key_requires_cmkIdentityId' : 'ok'))]

var baseProperties = {
  allowSharedKeyAccess: false
  allowBlobPublicAccess: false
  minimumTlsVersion: 'TLS1_2'
  supportsHttpsTrafficOnly: true
  publicNetworkAccess: publicNetworkAccess
  defaultToOAuthAuthentication: true
}
// Without a key the property must be left out. A null reaches the resource provider and Storage
// refuses it (UnknownEncryptionKeySource, hosted deploy of rc.11, 2026-12-23).
var cmkProperties = cmkEnabled
  ? {
      encryption: {
        keySource: 'Microsoft.Keyvault'
        keyvaultproperties: union(
          {
            keyname: cmkKeyName
            keyvaulturi: '${cmkKeyVaultUri}${cmkGuard}'
          },
          empty(cmkKeyVersion) ? {} : { keyversion: cmkKeyVersion }
        )
        identity: {
          userAssignedIdentity: cmkIdentityId
        }
      }
    }
  : {}

resource account 'Microsoft.Storage/storageAccounts@2023-05-01' = if (empty(reuse)) {
  name: name
  location: location
  tags: tags
  kind: 'StorageV2'
  sku: {
    name: skuName
  }
  identity: cmkEnabled
    ? {
        type: 'UserAssigned'
        userAssignedIdentities: {
          '${cmkIdentityId}': {}
        }
      }
    : { type: 'None' }
  properties: union(baseProperties, cmkProperties)
}

@description('Resource id of the storage account in use (reused or newly created).')
output id string = empty(reuse) ? account.id : reuse

@description('True when this module created the account.')
output created bool = empty(reuse)
