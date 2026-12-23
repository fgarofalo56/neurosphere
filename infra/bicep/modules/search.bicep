// Azure AI Search service: reuse-or-create. API-key auth disabled; access is by RBAC only.
targetScope = 'resourceGroup'

@description('Name of the search service to create. Ignored when reuse is set.')
param name string

@description('Azure region for the service. Ignored when reuse is set.')
param location string

@description('Existing search service resource id to reuse. Empty means create a new service.')
param reuse string = ''

@description('Resource tags applied to created resources only.')
param tags object = {}

@description('Public network access for the created service.')
@allowed(['Enabled', 'Disabled'])
param publicNetworkAccess string = 'Disabled'

@description('Search SKU.')
@allowed(['basic', 'standard', 'standard2'])
param skuName string = 'standard'

@description('Customer-managed-key enforcement: the service refuses to create objects (indexes, data sources, ...) that carry no customer key. Empty (the default) leaves the property out. This API version has no service-level key property, so keys are set per object in the data plane; that is a follow-up. Unverified in Azure Government, where a non-empty value is refused.')
@allowed(['', 'Disabled', 'Enabled', 'Unspecified'])
param cmkEnforcement string = ''

// Deliberate deploy-time failure (same pattern as main.bicep).
var cmkGate = { ok: '' }
var cmkGuard = cmkGate[(!empty(cmkEnforcement) && environment().name == 'AzureUSGovernment') ? 'cmk_unverified_in_government' : 'ok']

var baseProperties = {
  replicaCount: 1
  partitionCount: 1
  hostingMode: 'default'
  disableLocalAuth: true
  publicNetworkAccess: publicNetworkAccess == 'Enabled' ? 'enabled' : 'disabled'
}
// Left out unless cmkEnforcement is set, never sent as null (Storage refuses a null, see
// storage.bicep). Reading cmkGuard here makes a refused combination fail the deployment (the
// lookup of a missing key), so it can never deploy.
var cmkProperties = (empty(cmkEnforcement) || !empty(cmkGuard))
  ? {}
  : {
      encryptionWithCmk: {
        enforcement: cmkEnforcement
      }
    }

resource service 'Microsoft.Search/searchServices@2023-11-01' = if (empty(reuse)) {
  name: name
  location: location
  tags: tags
  sku: {
    name: skuName
  }
  properties: union(baseProperties, cmkProperties)
}

@description('Resource id of the search service in use (reused or newly created).')
output id string = empty(reuse) ? service.id : reuse

@description('True when this module created the service.')
output created bool = empty(reuse)

var serviceNameInUse = empty(reuse) ? name : last(split(reuse, '/'))

@description('Service name in use: the created name, or the last segment of the reused resource id. Set NS_SEARCH_SERVICE to this; the data-plane host comes from the cloud profile in code (no literal cloud hostname in Bicep), and callers use Entra ID/managed identity.')
output serviceName string = serviceNameInUse
