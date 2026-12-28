// Event Hubs namespace: reuse-or-create. Local (SAS) auth disabled; access is by RBAC only.
targetScope = 'resourceGroup'

@description('Name of the Event Hubs namespace to create. Ignored when reuse is set.')
param name string

@description('Azure region for the namespace. Ignored when reuse is set.')
param location string

@description('Existing Event Hubs namespace resource id to reuse. Empty means create a new namespace.')
param reuse string = ''

@description('Resource tags applied to created resources only.')
param tags object = {}

@description('Public network access for the created namespace.')
@allowed(['Enabled', 'Disabled'])
param publicNetworkAccess string = 'Disabled'

@description('Namespace SKU.')
@allowed(['Standard', 'Premium'])
param skuName string = 'Standard'

@description('Key Vault URI (https, ends in the vault DNS suffix) that holds the customer-managed key. Used only with cmkKeyName.')
param cmkKeyVaultUri string = ''

@description('Name of the Key Vault key for customer-managed-key encryption of the created namespace. Empty keeps platform-managed keys (the default). Premium or Dedicated only, new (empty) namespaces only; needs cmkKeyVaultUri and cmkIdentityId.')
param cmkKeyName string = ''

@description('Key version. Empty omits the property.')
param cmkKeyVersion string = ''

@description('Resource id of the user-assigned managed identity that reads the key (Key Vault get, wrapKey, unwrapKey, list). Required with cmkKeyName.')
param cmkIdentityId string = ''

var cmkEnabled = !empty(cmkKeyName)
// Deliberate deploy-time failures (same pattern as main.bicep): CMK needs the Premium SKU and is
// unverified in Azure Government.
var cmkGate = { ok: '' }
var cmkGuard = cmkGate[(cmkEnabled && skuName != 'Premium') ? 'cmk_requires_premium_sku' : ((cmkEnabled && environment().name == 'AzureUSGovernment') ? 'cmk_unverified_in_government' : ((cmkEnabled && empty(cmkKeyVaultUri)) ? 'cmk_key_requires_cmkKeyVaultUri' : ((cmkEnabled && empty(cmkIdentityId)) ? 'cmk_key_requires_cmkIdentityId' : 'ok')))]

var baseProperties = {
  disableLocalAuth: true
  minimumTlsVersion: '1.2'
  publicNetworkAccess: publicNetworkAccess
}
// Left out without a key, never sent as null (Storage refuses a null, see storage.bicep).
var cmkProperties = cmkEnabled
  ? {
      encryption: {
        keySource: 'Microsoft.KeyVault'
        keyVaultProperties: [
          union(
            {
              keyName: cmkKeyName
              keyVaultUri: '${cmkKeyVaultUri}${cmkGuard}'
              identity: {
                userAssignedIdentity: cmkIdentityId
              }
            },
            empty(cmkKeyVersion) ? {} : { keyVersion: cmkKeyVersion }
          )
        ]
      }
    }
  : {}

resource namespace 'Microsoft.EventHub/namespaces@2024-01-01' = if (empty(reuse)) {
  name: name
  location: location
  tags: tags
  sku: {
    name: skuName
    tier: skuName
    capacity: 1
  }
  identity: cmkEnabled
    ? {
        type: 'UserAssigned'
        userAssignedIdentities: {
          '${cmkIdentityId}': {}
        }
      }
    : null
  properties: union(baseProperties, cmkProperties)
}

// The reused namespace may live in another group; these are only read when reuse is set.
var reuseParts = split(reuse, '/')
var reuseSubscription = empty(reuse) ? subscription().subscriptionId : reuseParts[2]
var reuseGroup = empty(reuse) ? resourceGroup().name : reuseParts[4]
var reuseName = empty(reuse) ? name : last(reuseParts)

resource reused 'Microsoft.EventHub/namespaces@2024-01-01' existing = if (!empty(reuse)) {
  name: reuseName
  scope: resourceGroup(reuseSubscription, reuseGroup)
}

@description('Resource id of the Event Hubs namespace in use (reused or newly created).')
output id string = empty(reuse) ? namespace.id : reuse

@description('True when this module created the namespace.')
output created bool = empty(reuse)

@description('Service bus endpoint (https URL with port) of the namespace in use. ARM evaluates only the branch the ternary takes, and the created branch is a same-template reference, so it waits for the namespace.')
output serviceBusEndpoint string = empty(reuse)
  ? namespace!.properties.serviceBusEndpoint
  : reused!.properties.serviceBusEndpoint
