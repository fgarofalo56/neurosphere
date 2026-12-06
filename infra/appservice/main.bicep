// App Service profile: runs the SAME api and workers container images as the AKS Helm chart
// (infra/helm). Image registry/tag/repositories are parameters whose values in main.bicepparam
// must equal infra/helm/values.yaml + ci values; tests/unit/infra/test_helm_render.py proves it.
// No secrets here: app settings use Key Vault references supplied as parameter values only.
targetScope = 'resourceGroup'

@description('Azure region for the plan and web apps.')
param location string = resourceGroup().location

@description('Name prefix for the plan and web apps.')
@minLength(3)
@maxLength(20)
param namePrefix string

@description('Container registry host serving the images (no scheme). Same value as image.registry in the Helm chart.')
@minLength(1)
param imageRegistry string

@description('Image tag. Same value as image.tag in the Helm chart.')
@minLength(1)
param imageTag string

@description('API image repository. Same value as api.repository in the Helm chart.')
param apiRepository string = 'neurosphere/api'

@description('Workers image repository. Same value as workers.repository in the Helm chart.')
param workersRepository string = 'neurosphere/workers'

@description('Frontend image repository. Empty (default) declares no frontend site; a value declares <namePrefix>-web serving the UI on port 8080.')
param frontendRepository string = ''

@description('Registry authentication. managedIdentity pulls with the site identity (ACR); anonymous pulls a public image with no registry credentials at all.')
@allowed([
  'managedIdentity'
  'anonymous'
])
param registryAuth string = 'managedIdentity'

@description('App Service plan SKU (Linux, container capable).')
param skuName string = 'P1v3'

@description('Instance count for the plan.')
@minValue(1)
param capacity int = 2

@description('PRP-84 item 7b: create an Azure Monitor autoscale setting on the plan (CPU scale-out and scale-in rules). Default false: nothing is emitted. Needs a Standard or higher plan SKU (Basic and Free do not support autoscale). Autoscale scales the api and frontend sites; the workers site stays pinned to one instance (plan perSiteScaling true and workers numberOfWorkers 1) because projections and aggregates are single-writer per customer (issue 494). See docs/runbooks/ingest-scaling.md.')
param enableAutoscale bool = false

@description('Autoscale minimum instance count (used only when enableAutoscale). Must satisfy min <= default <= max or the deploy fails at ARM.')
@minValue(1)
param autoscaleMinInstances int = 1

@description('Autoscale maximum instance count (used only when enableAutoscale). Also the per-app instance cap on the api and frontend sites. Must satisfy min <= default <= max or the deploy fails at ARM.')
@minValue(1)
param autoscaleMaxInstances int = 3

@description('Autoscale default instance count, used when metrics are unavailable (used only when enableAutoscale). Must satisfy min <= default <= max or the deploy fails at ARM.')
@minValue(1)
param autoscaleDefaultInstances int = 1

@description('Non-secret application settings merged into both apps.')
param commonAppSettings object = {}

@description('Settings whose values are Key Vault secret URIs; rendered as @Microsoft.KeyVault(SecretUri=...) references. Values are URIs, never secret material.')
param keyVaultSecretUris object = {}

@description('Resource id of the user-assigned managed identity used for Key Vault references and registry pull. Empty uses the system-assigned identity.')
param userAssignedIdentityId string = ''

@description('Subnet resource id for regional VNet integration of every site. Empty (default) means no integration.')
param virtualNetworkSubnetId string = ''

@description('Route all outbound traffic through the integration VNet. Applied only when virtualNetworkSubnetId is set; Linux apps need it to reach private endpoints.')
param vnetRouteAllEnabled bool = false

@description('Public network access for the API site. Enabled (default) is emitted explicitly, so a redeploy resets a manually disabled site.')
@allowed([
  'Enabled'
  'Disabled'
])
param apiPublicNetworkAccess string = 'Enabled'

@description('Public network access for the workers site. Enabled (default) is emitted explicitly.')
@allowed([
  'Enabled'
  'Disabled'
])
param workersPublicNetworkAccess string = 'Enabled'

@description('Public network access for the frontend site. Enabled (default) is emitted explicitly.')
@allowed([
  'Enabled'
  'Disabled'
])
param frontendPublicNetworkAccess string = 'Enabled'

@description('Extra non-secret settings for the API site, merged after the common settings. Values may be Key Vault references.')
param apiAppSettings object = {}

@description('Extra non-secret settings for the workers site, merged after the common settings. Values may be Key Vault references.')
param workersAppSettings object = {}

@description('Settings for the frontend site (NS_UI_*). The common backend settings are not applied to the frontend.')
param frontendAppSettings object = {}

@description('Opt in to the deployment resource scan route (NS_SCAN_ENABLED on the API site). Off by default: POST /v1/deploy/scan stays 503 scan_not_configured. Same meaning as scan.enabled in the Helm chart.')
param scanEnabled bool = false

@description('Opt in to deploy apply and uninstall preview (NS_DEPLOY_APPLY_ENABLED on the API and workers sites). Off by default: /api/v1/deploy/apply stays 503 apply_not_configured. Same meaning as deployApply.enabled in the Helm chart. Name the register container with the NS_DEPLOY_APPLY_REGISTER_CONTAINER key in apiAppSettings and in the workers app settings (PRP-55).')
param deployApplyEnabled bool = false

@description('Catalog search provider on the API site (NS_SEARCH_PROVIDER). fixture: in-process index; azure: Azure AI Search via managed identity (needs searchService and searchRegion; the host comes from the cloud profile in code). Same meaning as search.provider in the Helm chart.')
@allowed([
  'fixture'
  'azure'
])
param searchProvider string = 'fixture'

@description('Azure AI Search service name (NS_SEARCH_SERVICE); name only, never a host or key. Used when searchProvider is azure.')
param searchService string = ''

@description('Region for the ai_search.base capability lookup (NS_SEARCH_REGION). Used when searchProvider is azure.')
param searchRegion string = ''

@description('PRP-58: read ingest producers from the admin store (NS_INGEST_PRODUCER_STORE on the API site). Off by default. Same meaning as ingest.producerStore in the Helm chart. Do not also set the key in apiAppSettings.')
param ingestProducerStore bool = false

@description('PRP-58: worker roles (NS_WORKER_ROLES on the workers site). Empty (default) leaves the key to workersAppSettings. Connector roles gateway_poll, foundry_discovery, billing_export and azure_monitor_ai are never on by default. Same meaning as workers.roles in the Helm chart. Do not also set the key in workersAppSettings.')
param workerRoles array = []

@description('PRP-58: NS_WORKER_CONNECTOR_CONFIG_SOURCE on the workers site (auto reads stored connector config). Empty (default) leaves it unset. Same meaning as workers.connectorConfigSource.')
param workerConnectorConfigSource string = ''

@description('PRP-58: NS_API_BASE_URL on the workers site, where connector roles post telemetry. Empty (default) leaves it unset. Same meaning as workers.apiBaseUrl.')
param workerApiBaseUrl string = ''

@description('PRP-58: NS_WORKER_REC_SOURCE on the workers site (archive reads the lakehouse archive). Empty (default) leaves it unset. Same meaning as workers.recommendations.source.')
param recommendationsSource string = ''

@description('PRP-139: data mode (NS_HOSTED_DATA_MODE on the API and workers sites). demo (default) is the synthetic hosted demo; real-tenant shows only the tenant the deployment runs in and adds the connector roles gateway_poll, foundry_discovery, billing_export and azure_monitor_ai to workerRoles when that list is not empty. Do not also set the key in apiAppSettings or workersAppSettings.')
@allowed([
  'demo'
  'real-tenant'
])
param dataMode string = 'demo'

@description('PRP-139: customer id (NS_AUTH_CUSTOMER_ID on the API and workers sites). Empty (default) leaves the key to commonAppSettings, which is where infra/demo/main.bicep sets it; do not set both.')
param customerId string = ''

@description('PRP-82: hosted profile. baseline (default) renders exactly the settings the other parameters ask for. everything-on switches on the producer store, the deployment scan, lifecycle dry-run (NS_LIFECYCLE_MODE), the recommendations worker on the archive source, the connector worker roles and, when searchService is set, Azure AI Search (an empty searchService falls back to the fixture provider); with mcpResourceServerUrl it also sets the MCP resource URL and audiences. The infra/demo template adds the real-tenant and copilot guards. Same name and meaning as hostedProfile in infra/demo/main.bicep.')
@allowed([
  'baseline'
  'everything-on'
])
param hostedProfile string = 'baseline'

@description('PRP-109: governance profile. off (default) changes nothing. north-star appends the worker roles policy_eval, notifications and actions to a non-empty worker role list and sets NS_GOVPOLICY_ENABLED and NS_PLATFORM_CONTROL_ENABLED on the API and workers sites (values only). The Key Vault key, the interaction content container, their role assignments and the content container and storage settings are created and set by infra/demo/main.bicep, which hands this parameter down. Same name and meaning as governanceProfile in infra/demo/main.bicep.')
@allowed([
  'off'
  'north-star'
])
param governanceProfile string = 'off'

@description('PRP-82: MCP resource URL (NS_MCP_RESOURCE_SERVER_URL on the API site), https://<api site host>/mcp. The web host does not proxy /mcp, so use the API site host. Used only when hostedProfile is everything-on; empty (default) leaves MCP off. NS_MCP_AUDIENCES is left unset; the server then accepts this URL as the audience.')
param mcpResourceServerUrl string = ''

@description('PRP-67: /readyz Cosmos dependency target (NS_PROBE_COSMOS_URL on the API site), the Cosmos account URL with port 443. Empty (default) leaves the key unset; outside NS_ENV=local an unset probe reports probe_unconfigured. Same meaning as probes.cosmosUrl in the Helm chart. Do not also set the key in apiAppSettings.')
param probeCosmosUrl string = ''

@description('PRP-67: /readyz Event Hubs dependency target (NS_PROBE_EVENTHUBS_HOSTPORT on the API site), host:port on AMQPS. Empty (default) leaves the key unset. Same meaning as probes.eventHubsHostPort in the Helm chart. Do not also set the key in apiAppSettings.')
param probeEventHubsHostPort string = ''

@description('PRP-67: /readyz Blob dependency target (NS_PROBE_BLOB_HOSTPORT on the API site), host:port. Empty (default) leaves the key unset. Same meaning as probes.blobHostPort in the Helm chart. Do not also set the key in apiAppSettings.')
param probeBlobHostPort string = ''

@description('Resource tags.')
param tags object = {}

var apiImage = '${imageRegistry}/${apiRepository}:${imageTag}'
var workersImage = '${imageRegistry}/${workersRepository}:${imageTag}'

var frontendImage = '${imageRegistry}/${frontendRepository}:${imageTag}'
var deployFrontend = !empty(frontendRepository)
var anonymousRegistry = registryAuth == 'anonymous'
var useVnet = !empty(virtualNetworkSubnetId)

var useUserAssigned = !empty(userAssignedIdentityId)
var identity = useUserAssigned
  ? {
      type: 'UserAssigned'
      userAssignedIdentities: {
        '${userAssignedIdentityId}': {}
      }
    }
  : {
      type: 'SystemAssigned'
    }

var kvRefSettings = reduce(
  items(keyVaultSecretUris),
  {},
  (acc, item) =>
    union(acc, {
      '${item.key}': '@Microsoft.KeyVault(SecretUri=${item.value})'
    })
)

var plainSettings = [for item in items(commonAppSettings): { name: item.key, value: string(item.value) }]
var kvSettings = [for item in items(kvRefSettings): { name: item.key, value: string(item.value) }]

var everythingOn = hostedProfile == 'everything-on'
var scanSettings = scanEnabled ? [{ name: 'NS_SCAN_ENABLED', value: 'true' }] : []
var deployApplySettings = deployApplyEnabled ? [{ name: 'NS_DEPLOY_APPLY_ENABLED', value: 'true' }] : []
var searchSettings = concat(
  [{ name: 'NS_SEARCH_PROVIDER', value: searchProvider }],
  empty(searchService) ? [] : [{ name: 'NS_SEARCH_SERVICE', value: searchService }],
  empty(searchRegion) ? [] : [{ name: 'NS_SEARCH_REGION', value: searchRegion }]
)
var ingestStoreSettings = ingestProducerStore ? [{ name: 'NS_INGEST_PRODUCER_STORE', value: 'true' }] : []
var connectorWorkerRoles = ['gateway_poll', 'foundry_discovery', 'billing_export', 'azure_monitor_ai']
var effectiveWorkerRoles = dataMode == 'real-tenant' ? union(workerRoles, connectorWorkerRoles) : workerRoles
var dataModeSettings = concat(
  [{ name: 'NS_HOSTED_DATA_MODE', value: dataMode }],
  empty(customerId) ? [] : [{ name: 'NS_AUTH_CUSTOMER_ID', value: customerId }]
)
// PRP-82: everything-on adds the base roles, recommendations and every connector role.
var everythingOnWorkerRoles = [
  'ingestion'
  'projections'
  'aggregates'
  'actions'
  'hitl_timers'
  'lifecycle'
  'evaluation'
  'recommendations'
  'gateway_poll'
  'foundry_discovery'
  'billing_export'
  'azure_monitor_ai'
]
var baseProfileWorkerRoles = everythingOn ? union(effectiveWorkerRoles, everythingOnWorkerRoles) : effectiveWorkerRoles
// PRP-109: an empty list means the worker default, so the governance roles are appended only to a list.
var northStar = governanceProfile == 'north-star'
var governanceWorkerRoles = ['policy_eval', 'notifications', 'actions']
var profileWorkerRoles = (northStar && !empty(baseProfileWorkerRoles))
  ? union(baseProfileWorkerRoles, governanceWorkerRoles)
  : baseProfileWorkerRoles
var governanceSettings = northStar
  ? [
      { name: 'NS_GOVPOLICY_ENABLED', value: 'true' }
      { name: 'NS_PLATFORM_CONTROL_ENABLED', value: 'true' }
    ]
  : []
var effectiveRecommendationsSource = everythingOn ? 'archive' : recommendationsSource
var lifecycleSettings = everythingOn ? [{ name: 'NS_LIFECYCLE_MODE', value: 'dry_run' }] : []
// PRP-82: API-site settings of the profile, merged after the individual switches. Search falls
// back to the fixture provider when no service is named (visible in NS_SEARCH_PROVIDER).
// PRP-109: the governance settings ride in the same variables as the profile settings, so the site
// resources render exactly as before when governanceProfile is off.
var profileApiSettings = concat(
  everythingOn
    ? concat(
        [
          { name: 'NS_SCAN_ENABLED', value: 'true' }
          { name: 'NS_INGEST_PRODUCER_STORE', value: 'true' }
          { name: 'NS_SEARCH_PROVIDER', value: empty(searchService) ? 'fixture' : 'azure' }
        ],
        empty(mcpResourceServerUrl)
          ? []
          : [
              { name: 'NS_MCP_RESOURCE_SERVER_URL', value: mcpResourceServerUrl }
            ]
      )
    : [],
  governanceSettings
)
var workerDataPathSettings = concat(
  governanceSettings,
  (empty(workerRoles) && !everythingOn) ? [] : [{ name: 'NS_WORKER_ROLES', value: join(profileWorkerRoles, ',') }],
  empty(workerConnectorConfigSource)
    ? []
    : [{ name: 'NS_WORKER_CONNECTOR_CONFIG_SOURCE', value: workerConnectorConfigSource }],
  empty(workerApiBaseUrl) ? [] : [{ name: 'NS_API_BASE_URL', value: workerApiBaseUrl }],
  empty(effectiveRecommendationsSource)
    ? []
    : [{ name: 'NS_WORKER_REC_SOURCE', value: effectiveRecommendationsSource }]
)
var probeSettings = concat(
  empty(probeCosmosUrl) ? [] : [{ name: 'NS_PROBE_COSMOS_URL', value: probeCosmosUrl }],
  empty(probeEventHubsHostPort) ? [] : [{ name: 'NS_PROBE_EVENTHUBS_HOSTPORT', value: probeEventHubsHostPort }],
  empty(probeBlobHostPort) ? [] : [{ name: 'NS_PROBE_BLOB_HOSTPORT', value: probeBlobHostPort }]
)
var apiExtraSettings = [for item in items(apiAppSettings): { name: item.key, value: string(item.value) }]
var workersExtraSettings = [for item in items(workersAppSettings): { name: item.key, value: string(item.value) }]
var frontendExtraSettings = [for item in items(frontendAppSettings): { name: item.key, value: string(item.value) }]

resource plan 'Microsoft.Web/serverfarms@2023-12-01' = {
  name: '${namePrefix}-plan'
  location: location
  tags: tags
  kind: 'linux'
  sku: {
    name: skuName
    capacity: capacity
  }
  properties: {
    reserved: true
    // PRP-84 item 7b: per-app scaling lets the workers site be capped at one instance while the plan
    // (and so the api and frontend sites) scales. null omits the property when autoscale is off.
    perSiteScaling: enableAutoscale ? true : null
  }
}

// PRP-84 item 7b: CPU autoscale for the plan, off by default. Scale out by one instance above 70
// percent average CPU over 5 minutes, scale in by one below 30 percent; both with a 5 minute
// cooldown. Capacity values are strings in the autoscale schema.
resource autoscale 'Microsoft.Insights/autoscalesettings@2022-10-01' = if (enableAutoscale) {
  name: '${namePrefix}-plan-autoscale'
  location: location
  tags: tags
  properties: {
    enabled: true
    targetResourceUri: plan.id
    profiles: [
      {
        name: 'cpu-default'
        capacity: {
          minimum: string(autoscaleMinInstances)
          maximum: string(autoscaleMaxInstances)
          default: string(autoscaleDefaultInstances)
        }
        rules: [
          {
            metricTrigger: {
              metricName: 'CpuPercentage'
              metricResourceUri: plan.id
              timeGrain: 'PT1M'
              statistic: 'Average'
              timeWindow: 'PT5M'
              timeAggregation: 'Average'
              operator: 'GreaterThan'
              threshold: 70
            }
            scaleAction: {
              direction: 'Increase'
              type: 'ChangeCount'
              value: '1'
              cooldown: 'PT5M'
            }
          }
          {
            metricTrigger: {
              metricName: 'CpuPercentage'
              metricResourceUri: plan.id
              timeGrain: 'PT1M'
              statistic: 'Average'
              timeWindow: 'PT5M'
              timeAggregation: 'Average'
              operator: 'LessThan'
              threshold: 30
            }
            scaleAction: {
              direction: 'Decrease'
              type: 'ChangeCount'
              value: '1'
              cooldown: 'PT5M'
            }
          }
        ]
      }
    ]
  }
}

resource api 'Microsoft.Web/sites@2023-12-01' = {
  name: '${namePrefix}-api'
  location: location
  tags: tags
  kind: 'app,linux,container'
  identity: identity
  properties: {
    serverFarmId: plan.id
    httpsOnly: true
    keyVaultReferenceIdentity: useUserAssigned ? userAssignedIdentityId : null
    virtualNetworkSubnetId: useVnet ? virtualNetworkSubnetId : null
    vnetRouteAllEnabled: useVnet ? vnetRouteAllEnabled : null
    // Emitted explicitly (also 'Enabled'): a null would leave a manually Disabled site Disabled on redeploy.
    publicNetworkAccess: apiPublicNetworkAccess
    siteConfig: {
      linuxFxVersion: 'DOCKER|${apiImage}'
      minTlsVersion: '1.2'
      ftpsState: 'Disabled'
      alwaysOn: true
      // PRP-84 item 7b: with perSiteScaling on, cap this site at the autoscale maximum so it can grow.
      numberOfWorkers: enableAutoscale ? autoscaleMaxInstances : null
      healthCheckPath: '/readyz'
      acrUseManagedIdentityCreds: !anonymousRegistry
      acrUserManagedIdentityID: (useUserAssigned && !anonymousRegistry) ? userAssignedIdentityId : null
      // Precedence: the sources are listed in this order and a LATER one overrides an EARLIER one;
      // the extra settings (apiAppSettings) come last. They are folded into one object keyed by
      // setting name, so every name is emitted exactly once and last-wins holds by construction,
      // not by App Service behaviour for duplicate names. Values (Key Vault references included)
      // pass through unchanged. items() orders the result by name.
      appSettings: map(
        items(reduce(
          concat(
            [
              { name: 'WEBSITES_PORT', value: '8000' }
              { name: 'WEBSITES_ENABLE_APP_SERVICE_STORAGE', value: 'false' }
            ],
            plainSettings,
            kvSettings,
            scanSettings,
            deployApplySettings,
            searchSettings,
            ingestStoreSettings,
            lifecycleSettings,
            profileApiSettings,
            dataModeSettings,
            probeSettings,
            apiExtraSettings
          ),
          {},
          (acc, setting) => union(acc, { '${setting.name}': setting.value })
        )),
        entry => { name: entry.key, value: entry.value }
      )
    }
  }
}

resource workers 'Microsoft.Web/sites@2023-12-01' = {
  name: '${namePrefix}-workers'
  location: location
  tags: tags
  kind: 'app,linux,container'
  identity: identity
  properties: {
    serverFarmId: plan.id
    httpsOnly: true
    keyVaultReferenceIdentity: useUserAssigned ? userAssignedIdentityId : null
    virtualNetworkSubnetId: useVnet ? virtualNetworkSubnetId : null
    vnetRouteAllEnabled: useVnet ? vnetRouteAllEnabled : null
    // Explicit for the same reason as the API site.
    publicNetworkAccess: workersPublicNetworkAccess
    siteConfig: {
      linuxFxVersion: 'DOCKER|${workersImage}'
      minTlsVersion: '1.2'
      ftpsState: 'Disabled'
      alwaysOn: true
      // PRP-84 item 7b: with plan autoscale on (perSiteScaling), the workers site stays on one plan
      // instance so the single-writer roles (projections, aggregates) run once (issue 494).
      numberOfWorkers: enableAutoscale ? 1 : null
      healthCheckPath: '/healthz'
      acrUseManagedIdentityCreds: !anonymousRegistry
      acrUserManagedIdentityID: (useUserAssigned && !anonymousRegistry) ? userAssignedIdentityId : null
      // Same fold and precedence as the API site; workersAppSettings comes last.
      appSettings: map(
        items(reduce(
          concat(
            [
              { name: 'WEBSITES_PORT', value: '8090' }
              { name: 'NS_WORKER_HEALTH_HOST', value: '0.0.0.0' }
              { name: 'WEBSITES_ENABLE_APP_SERVICE_STORAGE', value: 'false' }
            ],
            plainSettings,
            kvSettings,
            deployApplySettings,
            lifecycleSettings,
            dataModeSettings,
            workerDataPathSettings,
            workersExtraSettings
          ),
          {},
          (acc, setting) => union(acc, { '${setting.name}': setting.value })
        )),
        entry => { name: entry.key, value: entry.value }
      )
    }
  }
}

resource frontend 'Microsoft.Web/sites@2023-12-01' = if (deployFrontend) {
  name: '${namePrefix}-web'
  location: location
  tags: tags
  kind: 'app,linux,container'
  identity: identity
  properties: {
    serverFarmId: plan.id
    httpsOnly: true
    keyVaultReferenceIdentity: useUserAssigned ? userAssignedIdentityId : null
    virtualNetworkSubnetId: useVnet ? virtualNetworkSubnetId : null
    vnetRouteAllEnabled: useVnet ? vnetRouteAllEnabled : null
    // Explicit for the same reason as the API site.
    publicNetworkAccess: frontendPublicNetworkAccess
    siteConfig: {
      linuxFxVersion: 'DOCKER|${frontendImage}'
      minTlsVersion: '1.2'
      ftpsState: 'Disabled'
      alwaysOn: true
      // PRP-84 item 7b: same per-app cap as the api site.
      numberOfWorkers: enableAutoscale ? autoscaleMaxInstances : null
      healthCheckPath: '/'
      acrUseManagedIdentityCreds: !anonymousRegistry
      acrUserManagedIdentityID: (useUserAssigned && !anonymousRegistry) ? userAssignedIdentityId : null
      // Same fold and precedence as the API site; frontendAppSettings comes last.
      appSettings: map(
        items(reduce(
          concat(
            [
              { name: 'WEBSITES_PORT', value: '8080' }
              { name: 'WEBSITES_ENABLE_APP_SERVICE_STORAGE', value: 'false' }
            ],
            frontendExtraSettings
          ),
          {},
          (acc, setting) => union(acc, { '${setting.name}': setting.value })
        )),
        entry => { name: entry.key, value: entry.value }
      )
    }
  }
}

output apiImage string = apiImage
output workersImage string = workersImage
output apiPrincipalId string = useUserAssigned ? '' : api.identity.principalId
output workersPrincipalId string = useUserAssigned ? '' : workers.identity.principalId
output frontendImage string = deployFrontend ? frontendImage : ''
output apiSiteId string = api.id
output apiSiteName string = api.name
output workersSiteName string = workers.name
output frontendSiteName string = deployFrontend ? frontend!.name : ''
output apiHostName string = api.properties.defaultHostName
output frontendHostName string = deployFrontend ? frontend!.properties.defaultHostName : ''
output frontendPrincipalId string = (deployFrontend && !useUserAssigned) ? frontend!.identity.principalId : ''
