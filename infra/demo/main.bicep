// PRP-32 item 3: the hosted Azure demo, composed from the core service modules, the App Service
// profile and the item 1 demo modules. Attaches to an existing hub: the integration subnet, the
// private endpoint subnet and the privatelink zones are parameters; nothing here creates a VNet,
// a subnet, a private DNS zone, APIM or AI Search. No secret value is ever an input or output:
// the pseudonym key is a Key Vault reference, data access is managed identity, and the shared
// key paths are off on every service module.
targetScope = 'resourceGroup'

// ---------------------------------------------------------------------------------------------
// Parameters
// ---------------------------------------------------------------------------------------------

@description('Name prefix for the sites (<prefix>-web, -api, -workers, -plan), private endpoints and data services. Lowercase letters and digits.')
@minLength(3)
@maxLength(12)
param prefix string = 'nsdemo'

@description('Azure region for every created resource.')
param location string = resourceGroup().location

@description('Container registry host serving the public images (no scheme), including the organisation path.')
param imageRegistry string = 'ghcr.io/fgarofalo56/neurosphere'

@description('Image tag shared by the api, workers and frontend images.')
@minLength(1)
param imageTag string

@description('App Service plan SKU. One instance; B2 supports VNet integration and inbound private endpoints.')
param appServiceSkuName string = 'B2'

@description('PRP-84 item 7b: App Service autoscale on the plan (CPU rules). Default false. Needs a Standard or higher appServiceSkuName (the default B2 is Basic and does not support autoscale). Autoscale scales the api and frontend sites; the workers site stays pinned to one instance (per-site scaling) because projections and aggregates are single-writer (issue 494). See docs/runbooks/ingest-scaling.md.')
param enableAppServiceAutoscale bool = false

@description('Autoscale minimum instances (only when enableAppServiceAutoscale).')
@minValue(1)
param appServiceAutoscaleMinInstances int = 1

@description('Autoscale maximum instances (only when enableAppServiceAutoscale).')
@minValue(1)
param appServiceAutoscaleMaxInstances int = 3

@description('Autoscale default instances (only when enableAppServiceAutoscale).')
@minValue(1)
param appServiceAutoscaleDefaultInstances int = 1

@description('Deploy a Key Vault, its private endpoint and the Secrets User assignments. The API refuses to start under NS_ENV=prod without the pseudonym key, so leave this on.')
param deployKeyVault bool = true

@description('Resource id of the hub subnet delegated to Microsoft.Web/serverFarms, used for regional VNet integration of the three sites.')
param integrationSubnetId string

@description('Resource id of the hub subnet that holds the private endpoint NICs.')
param privateEndpointSubnetId string

@description('Resource id of the hub private DNS zone for Cosmos DB (privatelink for the SQL API).')
param cosmosDnsZoneId string

@description('Resource id of the hub private DNS zone for Event Hubs (privatelink for the namespace).')
param eventHubsDnsZoneId string

@description('Resource id of the hub private DNS zone for blob storage.')
param blobDnsZoneId string

@description('Resource id of the hub private DNS zone for App Service sites.')
param webAppsDnsZoneId string

@description('Resource id of the hub private DNS zone for Key Vault. Used only when deployKeyVault is true.')
param keyVaultDnsZoneId string

@description('Microsoft Entra tenant id the API validates tokens against and the SPA signs in to.')
param entraTenantId string

@description('Client (application) id of the Entra app. It is the v2 token audience (a bare GUID) and the SPA client id.')
param entraClientId string

@description('Endpoint of the approved model deployment host (scheme and host only).')
param copilotEndpoint string

@description('Model deployment name on the copilot endpoint.')
param copilotDeployment string = 'mini'

@description('Copilot mode. Stays disabled until a dated capability row for the region and model exists (PRP-32 decision 5); approved_endpoint without that row fails the copilot builder and blocks readiness.')
@allowed([
  'disabled'
  'approved_endpoint'
  'foundry_agent'
])
param copilotMode string = 'disabled'

@description('PRP-54: when true the api and workers honour the stored write_targets entries (NS_WRITE_TARGETS_FROM_STORE). Default false: no write path appears from stored data alone. The workload identity needs operator-granted write roles on each target (docs/runbooks/write-targets.md).')
param writeTargetsFromStore bool = false

@description('Offline evaluation pilot (PRP-16): canonical id of a domain inside the worker identity scope. Empty (default) leaves the offline stage idle; the env vars are then omitted.')
param evaluationPilotDomainId string = ''

@description('Offline evaluation pilot (PRP-16): canonical subject id inside that domain. Empty (default) leaves the offline stage idle.')
param evaluationPilotSubjectId string = ''

@description('Registered synthetic dataset ids for the evaluation pilot, comma separated (NS_EVALUATION_PILOT_DATASET_IDS on the API, NS_WORKER_EVAL_PILOT_DATASET_IDS on the workers).')
param evaluationPilotDatasetIds string = 'sbx-groundedness-pilot'

@description('PRP-58: connector worker roles to switch on in the workers site, a subset of gateway_poll, foundry_discovery, billing_export and azure_monitor_ai. Empty (default) runs none. Stored connector config (PRP-42) says what each role polls; this parameter only starts the role. Needs the workers identity roles of connector-rbac.bicep and a producer secret in Key Vault; see docs/deploy/hosted-demo.md.')
param connectorRoles array = []

@description('PRP-58: switch the recommendations worker role on, reading the lakehouse archive (NS_WORKER_REC_SOURCE=archive) instead of sandbox files. Default false.')
param recommendationsEnabled bool = false

@description('PRP-58: ARM resource ids of existing Foundry accounts the foundry_discovery role may read, /subscriptions/<id>/resourceGroups/<rg>/providers/Microsoft.CognitiveServices/accounts/<name>. Each gets the Foundry User role for the workers identity at that account scope only. The deploying principal needs role-assignment rights there; otherwise run the one-line az role assignment create from docs/deploy/hosted-demo.md.')
param foundryAccountIds array = []

@description('PRP-58: ARM resource id of the existing storage account holding the Cost Management export container (billing_export). Gets Storage Blob Data Reader for the workers identity at that account scope only. Empty (default) assigns nothing.')
param billingExportStorageAccountId string = ''

@description('PRP-138: Entra claim to role mapping for the API (NS_AUTH_ROLE_MAPPINGS), an object {tenant_id, audience, entries: [{id, claim, value, role, domains, customer_control}]}. Not a secret. Empty (default) leaves the mapping off and the setting unset. tenant_id must equal entraTenantId and audience must equal entraClientId, or the API authz component fails closed at startup (role_mapping_binding_mismatch). See docs/runbooks/entra-role-mapping.md.')
param entraRoleMappings object = {}

@description('PRP-139: demo (default) keeps the synthetic hosted demo. real-tenant shows only the tenant this deployment runs in: it switches on the connector roles foundry_discovery, gateway_poll, billing_export and azure_monitor_ai whatever connectorRoles says, points the workers at the API (NS_API_BASE_URL) and needs a customerId other than synthco. Sets NS_HOSTED_DATA_MODE on the API and workers in both modes. Commercial cloud only; the deploy script refuses it elsewhere.')
@allowed([
  'demo'
  'real-tenant'
])
param dataMode string = 'demo'

@description('PRP-139: customer id (NS_AUTH_CUSTOMER_ID), the partition value of the stored data. Default synthco is the synthetic demo estate; real-tenant needs a lowercase slug of the organisation, never synthco. Not a secret.')
param customerId string = 'synthco'

@description('PRP-139: ARM resource ids of existing Log Analytics workspaces the gateway_poll and azure_monitor_ai roles query (the workspace behind a workspace-based Application Insights resource goes in this same list), /subscriptions/<id>/resourceGroups/<rg>/providers/Microsoft.OperationalInsights/workspaces/<name>. Each gets Log Analytics Data Reader for the workers identity at that workspace scope only. Empty (default) assigns nothing.')
param logAnalyticsWorkspaceIds array = []

@description('PRP-139: ARM resource ids of existing API Management services the API reads through ARM at gateway registration, /subscriptions/<id>/resourceGroups/<rg>/providers/Microsoft.ApiManagement/service/<name>. Each gets API Management Service Reader Role for the API identity at that service scope only. Empty (default) assigns nothing.')
param apimServiceIds array = []

@description('Catalog search provider (NS_SEARCH_PROVIDER). The demo deploys no AI Search, so it defaults to the in-process fixture; set azure with searchService when an existing service is referenced.')
@allowed([
  'fixture'
  'azure'
])
param searchProvider string = 'fixture'

@description('Existing Azure AI Search service name (NS_SEARCH_SERVICE); name only. Used when searchProvider is azure; the region is the deployment location.')
param searchService string = ''

@description('PRP-82: hosted profile. baseline (default) renders exactly what the other parameters ask for, so an existing deployment does not change. everything-on composes those parameters into one switch: the producer store, the recommendations worker on the archive source, the connector roles and foundry_discovery, Azure AI Search when searchService is set (empty falls back to the fixture provider), the MCP resource URL and audiences for the deployed API site host (the web host does not proxy /mcp, so MCP clients must use the API site host), the deployment scan, lifecycle dry-run, and the copilot mode from copilotMode. Write targets and deploy apply stay off. Guards: everything-on fails at what-if or deploy (Bicep cannot evaluate parameter values at build) when copilotEndpoint is empty, when copilotMode is disabled, when dataMode is not real-tenant, or when customerId is synthco.')
@allowed([
  'baseline'
  'everything-on'
])
param hostedProfile string = 'baseline'

@description('PRP-109: governance profile. off (default) renders exactly what the other parameters ask for, so an existing deployment does not change. north-star adds the governance core resources: a Key Vault key with a stable name for interaction content key wrap, the blob container ns-interaction-content, Key Vault Crypto User on that key and Storage Blob Data Contributor on that container for the API and workers identities, the worker roles policy_eval, notifications and actions, and the settings values the governance stores read. Capture stays off: the interaction_capture setting is stored later by an operator and the capture policy is enabled only by an approved capture_policy_change. Same name and meaning as governanceProfile in infra/appservice/main.bicep. Guards (surfaced at what-if or deploy): north-star needs deployKeyVault true and the deployment own customerId, never the synthetic synthco.')
@allowed([
  'off'
  'north-star'
])
param governanceProfile string = 'off'

@description('Issue 560: the customer retention opt-in for prompt and response bodies, in days. 0 (default) sets no retention policy, so no content can be stored and the interaction explorer stays off. A value above 0 gives the API and the workers a retention policy that opts in and keeps interaction content at most that many days. It needs governanceProfile north-star, which creates the key and the container. It does not turn capture on: that still needs the stored interaction_capture setting and an approved capture policy.')
@minValue(0)
@maxValue(3650)
param interactionContentRetentionDays int = 0

@description('Monthly budget amount for the resource group, in the billing currency.')
@minValue(1)
param budgetAmount int = 200

@description('First day of the budget period, yyyy-MM-01.')
param budgetStartDate string

@description('Email addresses notified by the budget thresholds.')
param budgetContactEmails array

@description('Value of the owner tag.')
param tagOwner string

@description('Value of the delete-after tag (a review date, yyyy-MM-dd).')
param tagDeleteAfter string

@description('Value of the neurosphere:deployment-id tag; the ownership register key.')
param deploymentId string

@description('Value of the neurosphere:created-by tag.')
param createdBy string

// ---------------------------------------------------------------------------------------------
// Names, tags and derived values
// ---------------------------------------------------------------------------------------------

var unique = uniqueString(resourceGroup().id)
var cosmosName = '${prefix}-cosmos-${take(unique, 6)}'
var eventHubsName = '${prefix}-ehns-${take(unique, 6)}'
var storageName = take('${prefix}${unique}', 24)
var keyVaultNameValue = take('${prefix}kv${unique}', 24)
var logAnalyticsName = '${prefix}-law'
var databaseName = 'neurosphere'
var pseudonymSecret = 'ns-auth-pseudonym-key'
var eventHubName = 'telemetry'
var consumerGroupName = 'normalizer'
var archiveContainer = 'ns-archive'
var checkpointContainer = 'ns-ingestion-checkpoints'
var quarantineContainer = 'ns-quarantine'
var cloudName = startsWith(environment().name, 'AzureUSGovernment') ? 'government' : 'commercial'
var apiScope = 'api://${entraClientId}/access_as_user'

// The default site host suffix is the hub zone name without its privatelink prefix, so no Azure
// host is spelled out here and the frontend can name the API before the API site exists.
var webAppsSuffix = replace(last(split(webAppsDnsZoneId, '/')), 'privatelink.', '')
var apiUpstream = 'https://${prefix}-api.${webAppsSuffix}'

var tags = {
  owner: tagOwner
  project: 'neurosphere'
  env: 'demo'
  'delete-after': tagDeleteAfter
  'neurosphere:created-by': createdBy
  'neurosphere:deployment-id': deploymentId
}

var pseudonymSecretUri = 'https://${keyVaultNameValue}${environment().suffixes.keyvaultDns}/secrets/${pseudonymSecret}'
var keyVaultReferences = deployKeyVault
  ? {
      NS_AUTH_PSEUDONYM_KEY: pseudonymSecretUri
      NS_ARCHIVE_PSEUDONYM_KEY: pseudonymSecretUri
    }
  : {}
var keyVaultPlainSettings = deployKeyVault ? { NS_AUTH_PSEUDONYM_KEY_REFERENCE: pseudonymSecretUri } : {}

// ---------------------------------------------------------------------------------------------
// Core service modules (data services are private; shared keys are off in the modules)
// ---------------------------------------------------------------------------------------------

module cosmos '../bicep/modules/cosmos.bicep' = {
  name: '${prefix}-cosmos'
  params: {
    name: cosmosName
    location: location
    tags: tags
    publicNetworkAccess: 'Disabled'
    capacityMode: 'Serverless'
  }
}

module eventHubs '../bicep/modules/eventhubs.bicep' = {
  name: '${prefix}-eventhubs'
  params: {
    name: eventHubsName
    location: location
    tags: tags
    publicNetworkAccess: 'Disabled'
    skuName: 'Standard'
  }
}

module storage '../bicep/modules/storage.bicep' = {
  name: '${prefix}-storage'
  params: {
    name: storageName
    location: location
    tags: tags
    publicNetworkAccess: 'Disabled'
  }
}

// dailyQuotaGb is an int in the module, so the 0.1 GB/day target of the plan is not expressible;
// 1 GB/day is the smallest positive cap. Ingestion must stay reachable for diagnostic settings
// (no private link scope in this demo), which the module's single switch also applies to query.
module logAnalytics '../bicep/modules/loganalytics.bicep' = {
  name: '${prefix}-loganalytics'
  params: {
    name: logAnalyticsName
    location: location
    tags: tags
    publicNetworkAccess: 'Enabled'
    retentionInDays: 30
    dailyQuotaGb: 1
  }
}

module keyVault '../bicep/modules/keyvault.bicep' = if (deployKeyVault) {
  name: '${prefix}-keyvault'
  params: {
    name: keyVaultNameValue
    location: location
    tags: tags
    publicNetworkAccess: 'Disabled'
  }
}

// ---------------------------------------------------------------------------------------------
// Sites
// ---------------------------------------------------------------------------------------------

var commonSettings = union(
  {
    NS_ENV: 'prod'
    NS_CLOUD: cloudName
    NS_STORE_COSMOS_ACCOUNT: cosmosName
    NS_STORE_DATABASE: databaseName
    NS_AUTH_TENANT_ID: entraTenantId
    NS_AUTH_CUSTOMER_ID: customerId
    NS_ARCHIVE_STORAGE_ACCOUNT: storageName
    NS_ARCHIVE_CONTAINER: archiveContainer
    // Both sites: the workers write quarantined events, the API reads them for
    // /admin/quarantine. With these on the workers only, the API reported
    // quarantine_unconfigured and the page answered 503 (issue 560).
    NS_QUARANTINE_STORAGE_ACCOUNT: storageName
    NS_QUARANTINE_CONTAINER: quarantineContainer
  },
  keyVaultPlainSettings
)

// PRP-82: the everything-on hosted profile. It composes the existing parameters (dataMode,
// customerId, connectorRoles, recommendationsEnabled, searchProvider, searchService, copilotMode,
// writeTargetsFromStore) and defines no second copy of them. Bicep cannot evaluate parameter
// values at 'az bicep build', so the guards are fail() calls that surface at what-if/deploy.
var everythingOn = hostedProfile == 'everything-on'
var profileChecks = !everythingOn
  ? 'baseline'
  : empty(copilotEndpoint)
      ? fail('hostedProfile everything-on needs a non-empty copilotEndpoint: the copilot is never silently disabled.')
      : copilotMode == 'disabled'
          ? fail('hostedProfile everything-on needs copilotMode approved_endpoint or foundry_agent, not disabled.')
          : dataMode != 'real-tenant'
              ? fail('hostedProfile everything-on exists only on dataMode real-tenant (PRP-139); demo data is never hosted.')
              : customerId == 'synthco'
                  ? fail('hostedProfile everything-on needs the deployment own customerId, never the synthetic synthco.')
                  : 'everything-on'
var profileConnectorRoles = everythingOn
  ? ['foundry_discovery', 'gateway_poll', 'billing_export', 'azure_monitor_ai']
  : []
var apiMcpUrl = '${apiUpstream}/mcp'
// NS_SCAN_ENABLED reads profileChecks so the guards are evaluated whenever the profile is on.
var profileApiSettings = everythingOn
  ? {
      NS_SCAN_ENABLED: profileChecks == 'everything-on' ? 'true' : 'false'
      NS_LIFECYCLE_MODE: 'dry_run'
      NS_MCP_RESOURCE_SERVER_URL: apiMcpUrl
      // NS_MCP_AUDIENCES is deliberately unset: the server defaults it to the resource URL, and a
      // JSON-list value starting with '[' is re-evaluated as an ARM expression inside the nested
      // app service module (InvalidTemplate at deploy, 2026-12-02).
    }
  : {}
var profileWorkerSettings = everythingOn ? { NS_LIFECYCLE_MODE: 'dry_run' } : {}
// Azure AI Search when a service is named, else the fixture provider (visible in NS_SEARCH_PROVIDER).
var profileSearchSettings = everythingOn
  ? { NS_SEARCH_PROVIDER: empty(searchService) ? 'fixture' : 'azure' }
  : {}

// PRP-109: the north-star governance profile. Names are stable on purpose: Key Vault purge
// protection blocks re-creating a deleted key name, so the key name never derives from a parameter.
// Bicep cannot evaluate parameter values at 'az bicep build', so the guards are fail() calls that
// surface at what-if/deploy; NS_GOVPOLICY_ENABLED reads governanceChecks so they always evaluate.
var northStar = governanceProfile == 'north-star'
var interactionContentContainer = 'ns-interaction-content'
var interactionKeyName = 'ns-interaction-kek'
var governanceChecks = !northStar
  ? 'off'
  : !deployKeyVault
      ? fail('governanceProfile north-star needs deployKeyVault true: the interaction content key lives in the Key Vault.')
      : customerId == 'synthco'
          ? fail('governanceProfile north-star needs the deployment own customerId, never the synthetic synthco.')
          : 'north-star'
var governanceRoles = northStar ? ['policy_eval', 'notifications', 'actions'] : []
// Issue 560: an App Service site gets settings, not files, so the retention policy travels as
// inline JSON (NS_LIFECYCLE_POLICY_JSON). The value starts with '{', never '[': a setting that
// starts with '[' is re-evaluated as an ARM expression in the nested app service module.
var retentionOptIn = interactionContentRetentionDays > 0
var retentionChecks = !retentionOptIn
  ? 'off'
  : !northStar
      ? fail('interactionContentRetentionDays above 0 needs governanceProfile north-star: the content key and container come from that profile.')
      : 'on'
var retentionPolicySettings = retentionOptIn
  ? {
      NS_LIFECYCLE_POLICY_JSON: string({
        policy_version: 'hosted-interaction-content-${interactionContentRetentionDays}d'
        retain_prompt_response_bodies: retentionChecks == 'on'
        rules: [
          {
            data_class: 'interaction_content'
            min_retention_days: 0
            max_retention_days: interactionContentRetentionDays
          }
        ]
      })
    }
  : {}
var governanceApiSettings = northStar
  ? {
      NS_GOVPOLICY_ENABLED: governanceChecks == 'north-star' ? 'true' : 'false'
      NS_GOVPOLICY_BACKEND: 'cosmos'
      NS_PLATFORM_CONTROL_ENABLED: 'true'
    }
  : {}
var governanceWorkerSettings = northStar
  ? {
      NS_GOVPOLICY_ENABLED: governanceChecks == 'north-star' ? 'true' : 'false'
      NS_GOVPOLICY_BACKEND: 'cosmos'
      NS_PLATFORM_CONTROL_ENABLED: 'true'
      NS_INTERACTION_CONTENT_CONTAINER: interactionContentContainer
      NS_INTERACTION_CONTENT_STORAGE_ACCOUNT: storageName
    }
  : {}

// PRP-58: the hosted data path. IaC only starts roles and points them at the API; what each
// connector polls lives in stored connector configuration (PRP-42), never in app settings.
// PRP-139: real-tenant always runs the four connector roles; demo runs what connectorRoles names.
// NS_HOSTED_DATA_MODE is set on the API and workers by the appservice module (dataMode parameter).
var effectiveConnectorRoles = dataMode == 'real-tenant'
  ? union(connectorRoles, ['foundry_discovery', 'gateway_poll', 'billing_export', 'azure_monitor_ai'])
  : connectorRoles
var workerRoles = union(
  concat(
    ['ingestion', 'projections', 'aggregates', 'actions', 'hitl_timers', 'lifecycle', 'evaluation'],
    (recommendationsEnabled || everythingOn) ? ['recommendations'] : [],
    effectiveConnectorRoles
  ),
  profileConnectorRoles,
  governanceRoles
)
var recommendationsSettings = (recommendationsEnabled || everythingOn) ? { NS_WORKER_REC_SOURCE: 'archive' } : {}
var connectorSettings = empty(effectiveConnectorRoles) ? {} : { NS_API_BASE_URL: apiUpstream }

var writeTargetSettings = writeTargetsFromStore ? { NS_WRITE_TARGETS_FROM_STORE: 'true' } : {}

var apiSettings = {
  NS_INGEST_PRODUCER_STORE: 'true'
  NS_AUTH_AUDIENCES: entraClientId
  NS_EVALUATION_PILOT_DATASET_IDS: evaluationPilotDatasetIds
  NS_INGEST_EVENTHUBS_NAMESPACE: eventHubsName
  NS_INGEST_EVENTHUB_NAME: eventHubName
  NS_COPILOT_MODE: copilotMode
  NS_COPILOT_ENDPOINT: copilotEndpoint
  NS_COPILOT_DEPLOYMENT: copilotDeployment
  NS_COPILOT_API_VERSION: '2024-10-21'
  NS_COPILOT_REGION: location
  NS_COPILOT_MODEL_FEATURE: 'model_gpt_4_1_mini'
  NS_COPILOT_SKU: 'Global Standard'
}

// PRP-138: API only. Omitted when the parameter is empty, so the rendered settings are unchanged.
var roleMappingSettings = empty(entraRoleMappings)
  ? {}
  : { NS_AUTH_ROLE_MAPPINGS: string(entraRoleMappings) }

var apiSettingsWithWriteTargets = union(
  union(apiSettings, writeTargetSettings),
  roleMappingSettings,
  profileApiSettings,
  profileSearchSettings,
  governanceApiSettings,
  retentionPolicySettings
)


// NS_WORKER_OBJECT_ID is the workers' own system-assigned principal id, which exists only after
// the site does (D8). The sites are therefore declared twice with identical resources: the
// bootstrap pass creates them and their identities, the second pass adds the object id (to the
// workers, which run as it, and to the API, which plans as it). Both
// passes target the same resources, so the result is one plan, three sites.
// Not 'all': the recommendations role is opt-in (recommendationsEnabled, PRP-58) and reads the
// lakehouse archive (NS_WORKER_REC_SOURCE=archive), because the sandbox files of
// NS_WORKER_REC_DATA_DIR are not in the hosted image; with it off the seeder writes the hosted
// recommendations instead. The connector roles are opt-in too (connectorRoles). The evaluation role IS enabled: the workers image carries the SYNTHETIC
// benchmark registry at /app/evaluation-data (services/workers/Dockerfile), with the fixture judge.
// The offline pilot stays idle unless evaluationPilotDomainId and evaluationPilotSubjectId are set.
var evaluationPilotSettings = empty(evaluationPilotDomainId) || empty(evaluationPilotSubjectId)
  ? {}
  : {
      NS_WORKER_EVAL_PILOT_DATASET_IDS: evaluationPilotDatasetIds
      NS_WORKER_EVAL_PILOT_DOMAIN_ID: evaluationPilotDomainId
      NS_WORKER_EVAL_PILOT_SUBJECT_ID: evaluationPilotSubjectId
    }

var workersBaseSettings = union(
  {
    NS_WORKER_ROLES: join(workerRoles, ',')
    NS_WORKER_CONNECTOR_CONFIG_SOURCE: 'auto'
    NS_WORKER_EVAL_DATA_DIR: '/app/evaluation-data'
    NS_WORKER_EVAL_JUDGE: 'fixture'
    NS_WORKER_TENANT_ID: entraTenantId
    NS_INGESTION_EVENTHUBS_NAMESPACE: eventHubsName
    NS_INGESTION_EVENTHUB_NAME: eventHubName
    NS_INGESTION_CONSUMER_GROUP: consumerGroupName
    NS_INGESTION_STORAGE_ACCOUNT: storageName
    NS_INGESTION_CHECKPOINT_CONTAINER: checkpointContainer
  },
  recommendationsSettings,
  connectorSettings,
  evaluationPilotSettings,
  writeTargetSettings,
  profileWorkerSettings,
  governanceWorkerSettings,
  retentionPolicySettings
)

var frontendSettings = {
  NS_UI_CLOUD: cloudName
  NS_UI_TENANT_ID: entraTenantId
  NS_UI_CLIENT_ID: entraClientId
  NS_UI_API_SCOPE: apiScope
  NS_UI_API_UPSTREAM: apiUpstream
}

// /readyz probes (neurosphere_api/health/probes.py) default to the local emulators on localhost,
// which always fail in Azure and keep the API out of readiness. Point them at the real private
// hosts, read from the module outputs so the template stays cloud-agnostic. Cosmos answers an
// unauthenticated GET with 401 (< 500, reachable); Event Hubs on AMQPS. Only the second site pass
// carries them (it replaces the bootstrap pass's settings), so the bootstrap ordering is unchanged.
var probeCosmosUrl = cosmos.outputs.documentEndpoint
var probeEventHubsHostPort = '${replace(replace(replace(eventHubs.outputs.serviceBusEndpoint, 'https://', ''), ':443', ''), '/', '')}:5671'
var probeBlobHostPort = '${storageName}.blob.${environment().suffixes.storage}:443'

module appServiceBootstrap '../appservice/main.bicep' = {
  name: '${prefix}-appservice-bootstrap'
  params: {
    location: location
    namePrefix: prefix
    imageRegistry: imageRegistry
    imageTag: imageTag
    apiRepository: 'api'
    workersRepository: 'workers'
    frontendRepository: 'frontend'
    registryAuth: 'anonymous'
    skuName: appServiceSkuName
    capacity: 1
    commonAppSettings: commonSettings
    keyVaultSecretUris: keyVaultReferences
    apiAppSettings: apiSettingsWithWriteTargets
    searchProvider: searchProvider
    searchService: searchService
    searchRegion: location
    dataMode: dataMode
    hostedProfile: hostedProfile
    governanceProfile: governanceProfile
    mcpResourceServerUrl: everythingOn ? apiMcpUrl : ''
    workersAppSettings: workersBaseSettings
    frontendAppSettings: frontendSettings
    virtualNetworkSubnetId: integrationSubnetId
    vnetRouteAllEnabled: true
    apiPublicNetworkAccess: 'Disabled'
    workersPublicNetworkAccess: 'Disabled'
    frontendPublicNetworkAccess: 'Enabled'
    tags: tags
  }
}

module appService '../appservice/main.bicep' = {
  name: '${prefix}-appservice'
  params: {
    enableAutoscale: enableAppServiceAutoscale
    autoscaleMinInstances: appServiceAutoscaleMinInstances
    autoscaleMaxInstances: appServiceAutoscaleMaxInstances
    autoscaleDefaultInstances: appServiceAutoscaleDefaultInstances
    location: location
    namePrefix: prefix
    imageRegistry: imageRegistry
    imageTag: imageTag
    apiRepository: 'api'
    workersRepository: 'workers'
    frontendRepository: 'frontend'
    registryAuth: 'anonymous'
    skuName: appServiceSkuName
    capacity: 1
    commonAppSettings: commonSettings
    keyVaultSecretUris: keyVaultReferences
    // The API plans platform-control changes under the workers' identity (PRP-108); without the
    // id every dry run is refused worker_scope_unavailable.
    apiAppSettings: union(apiSettingsWithWriteTargets, {
      NS_WORKER_OBJECT_ID: appServiceBootstrap.outputs.workersPrincipalId
    })
    probeCosmosUrl: probeCosmosUrl
    probeEventHubsHostPort: probeEventHubsHostPort
    probeBlobHostPort: probeBlobHostPort
    searchProvider: searchProvider
    searchService: searchService
    searchRegion: location
    dataMode: dataMode
    hostedProfile: hostedProfile
    governanceProfile: governanceProfile
    mcpResourceServerUrl: everythingOn ? apiMcpUrl : ''
    workersAppSettings: union(workersBaseSettings, {
      NS_WORKER_OBJECT_ID: appServiceBootstrap.outputs.workersPrincipalId
    })
    frontendAppSettings: frontendSettings
    virtualNetworkSubnetId: integrationSubnetId
    vnetRouteAllEnabled: true
    apiPublicNetworkAccess: 'Disabled'
    workersPublicNetworkAccess: 'Disabled'
    frontendPublicNetworkAccess: 'Enabled'
    tags: tags
  }
}

// ---------------------------------------------------------------------------------------------
// Data plane objects and role assignments (principals come from the bootstrap pass)
// ---------------------------------------------------------------------------------------------

module cosmosData 'modules/cosmos-data.bicep' = {
  name: '${prefix}-cosmos-data'
  dependsOn: [
    cosmos
  ]
  params: {
    accountName: cosmosName
    databaseName: databaseName
  }
}

module cosmosRbac 'modules/cosmos-rbac.bicep' = {
  name: '${prefix}-cosmos-rbac'
  dependsOn: [
    cosmos
  ]
  params: {
    accountName: cosmosName
    databaseName: cosmosData.outputs.databaseName
    apiPrincipalId: appServiceBootstrap.outputs.apiPrincipalId
    workersPrincipalId: appServiceBootstrap.outputs.workersPrincipalId
  }
}

module messaging 'modules/messaging-data.bicep' = {
  name: '${prefix}-messaging'
  dependsOn: [
    eventHubs
    storage
  ]
  params: {
    namespaceName: eventHubsName
    storageAccountName: storageName
    eventHubName: eventHubName
    consumerGroupName: consumerGroupName
    checkpointContainerName: checkpointContainer
    archiveContainerName: archiveContainer
    quarantineContainerName: quarantineContainer
    apiPrincipalId: appServiceBootstrap.outputs.apiPrincipalId
    workersPrincipalId: appServiceBootstrap.outputs.workersPrincipalId
  }
}

module keyVaultRbac 'modules/keyvault-rbac.bicep' = if (deployKeyVault) {
  name: '${prefix}-keyvault-rbac'
  dependsOn: [
    keyVault
  ]
  params: {
    vaultName: keyVaultNameValue
    principalIds: [
      appServiceBootstrap.outputs.apiPrincipalId
      appServiceBootstrap.outputs.workersPrincipalId
    ]
  }
}

// PRP-109: north-star governance resources, all conditional on governanceProfile. The key and the
// container are created here; their role assignments live in modules/governance-rbac.bicep, which
// names them from the principal ids, so this file holds no role assignment resource.

resource governanceVault 'Microsoft.KeyVault/vaults@2023-07-01' existing = if (northStar && deployKeyVault) {
  name: keyVaultNameValue
}

// RSA key for RSA-OAEP-256 wrap of the per-interaction data keys; ARM returns the existing key
// unchanged when the name exists, so a re-deploy never rotates it.
resource interactionKey 'Microsoft.KeyVault/vaults/keys@2023-07-01' = if (northStar && deployKeyVault) {
  parent: governanceVault
  name: interactionKeyName
  tags: tags
  dependsOn: [
    keyVault
  ]
  properties: {
    kty: 'RSA'
    keySize: 3072
    keyOps: [
      'wrapKey'
      'unwrapKey'
    ]
  }
}

resource governanceStorage 'Microsoft.Storage/storageAccounts@2023-05-01' existing = if (northStar) {
  name: storageName
}

resource governanceBlobService 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' existing = if (northStar) {
  parent: governanceStorage
  name: 'default'
}

resource interactionContent 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = if (northStar) {
  parent: governanceBlobService
  name: interactionContentContainer
  dependsOn: [
    storage
  ]
}

module governanceRbac 'modules/governance-rbac.bicep' = if (northStar) {
  name: '${prefix}-governance-rbac'
  dependsOn: [
    interactionContent
    interactionKey
  ]
  params: {
    apiPrincipalId: appServiceBootstrap.outputs.apiPrincipalId
    workersPrincipalId: appServiceBootstrap.outputs.workersPrincipalId
    vaultName: deployKeyVault ? keyVaultNameValue : ''
    keyName: deployKeyVault ? interactionKeyName : ''
    storageAccountName: storageName
    containerName: interactionContentContainer
  }
}

// PRP-58: per-account Foundry reader and export-storage reader for the workers identity. One
// deployment per resource at that resource's own group (it may be in another subscription); the
// assignment scope is the resource itself, never the group or the subscription.
var billingExportSubscriptionId = empty(billingExportStorageAccountId)
  ? subscription().subscriptionId
  : split(billingExportStorageAccountId, '/')[2]
var billingExportResourceGroup = empty(billingExportStorageAccountId)
  ? resourceGroup().name
  : split(billingExportStorageAccountId, '/')[4]

module foundryRbac 'modules/connector-rbac.bicep' = [
  for accountId in foundryAccountIds: {
    name: '${prefix}-foundry-rbac-${take(uniqueString(accountId), 8)}'
    scope: resourceGroup(split(accountId, '/')[2], split(accountId, '/')[4])
    params: {
      workersPrincipalId: appServiceBootstrap.outputs.workersPrincipalId
      foundryAccountName: last(split(accountId, '/'))
    }
  }
]

// PRP-139: Log Analytics Data Reader for the workers identity on each named workspace and API
// Management Service Reader for the API identity on each named service, each at that one
// resource's scope (it may be in another subscription), never the group or the subscription.
module workspaceRbac 'modules/connector-rbac.bicep' = [
  for workspaceId in logAnalyticsWorkspaceIds: {
    name: '${prefix}-workspace-rbac-${take(uniqueString(workspaceId), 8)}'
    scope: resourceGroup(split(workspaceId, '/')[2], split(workspaceId, '/')[4])
    params: {
      workersPrincipalId: appServiceBootstrap.outputs.workersPrincipalId
      logAnalyticsWorkspaceName: last(split(workspaceId, '/'))
    }
  }
]

module apimRbac 'modules/connector-rbac.bicep' = [
  for serviceId in apimServiceIds: {
    name: '${prefix}-apim-rbac-${take(uniqueString(serviceId), 8)}'
    scope: resourceGroup(split(serviceId, '/')[2], split(serviceId, '/')[4])
    params: {
      workersPrincipalId: appServiceBootstrap.outputs.workersPrincipalId
      apiPrincipalId: appServiceBootstrap.outputs.apiPrincipalId
      apimServiceName: last(split(serviceId, '/'))
    }
  }
]

module billingExportRbac 'modules/connector-rbac.bicep' = if (!empty(billingExportStorageAccountId)) {
  name: '${prefix}-billing-export-rbac'
  scope: resourceGroup(billingExportSubscriptionId, billingExportResourceGroup)
  params: {
    workersPrincipalId: appServiceBootstrap.outputs.workersPrincipalId
    exportStorageAccountName: last(split(billingExportStorageAccountId, '/'))
  }
}

module budget 'modules/budget.bicep' = {
  name: '${prefix}-budget'
  params: {
    name: '${prefix}-monthly'
    amount: budgetAmount
    startDate: budgetStartDate
    contactEmails: budgetContactEmails
  }
}

// ---------------------------------------------------------------------------------------------
// Hub private endpoints (NICs in the hub endpoint subnet, A records in the hub zones)
// ---------------------------------------------------------------------------------------------

module cosmosEndpoint 'modules/hub-private-endpoint.bicep' = {
  name: '${prefix}-pe-cosmos'
  params: {
    name: '${prefix}-pe-cosmos'
    location: location
    privateLinkServiceId: cosmos.outputs.id
    groupId: 'Sql'
    subnetId: privateEndpointSubnetId
    privateDnsZoneId: cosmosDnsZoneId
    tags: tags
  }
}

module eventHubsEndpoint 'modules/hub-private-endpoint.bicep' = {
  name: '${prefix}-pe-eventhubs'
  params: {
    name: '${prefix}-pe-eventhubs'
    location: location
    privateLinkServiceId: eventHubs.outputs.id
    groupId: 'namespace'
    subnetId: privateEndpointSubnetId
    privateDnsZoneId: eventHubsDnsZoneId
    tags: tags
  }
}

module blobEndpoint 'modules/hub-private-endpoint.bicep' = {
  name: '${prefix}-pe-blob'
  params: {
    name: '${prefix}-pe-blob'
    location: location
    privateLinkServiceId: storage.outputs.id
    groupId: 'blob'
    subnetId: privateEndpointSubnetId
    privateDnsZoneId: blobDnsZoneId
    tags: tags
  }
}

module apiEndpoint 'modules/hub-private-endpoint.bicep' = {
  name: '${prefix}-pe-api'
  params: {
    name: '${prefix}-pe-api'
    location: location
    privateLinkServiceId: appService.outputs.apiSiteId
    groupId: 'sites'
    subnetId: privateEndpointSubnetId
    privateDnsZoneId: webAppsDnsZoneId
    tags: tags
  }
}

module keyVaultEndpoint 'modules/hub-private-endpoint.bicep' = if (deployKeyVault) {
  name: '${prefix}-pe-keyvault'
  params: {
    name: '${prefix}-pe-keyvault'
    location: location
    privateLinkServiceId: keyVault!.outputs.id
    groupId: 'vault'
    subnetId: privateEndpointSubnetId
    privateDnsZoneId: keyVaultDnsZoneId
    tags: tags
  }
}

// ---------------------------------------------------------------------------------------------
// Diagnostics: the three sites into Log Analytics
// ---------------------------------------------------------------------------------------------

resource apiSite 'Microsoft.Web/sites@2023-12-01' existing = {
  name: '${prefix}-api'
}

resource workersSite 'Microsoft.Web/sites@2023-12-01' existing = {
  name: '${prefix}-workers'
}

resource frontendSite 'Microsoft.Web/sites@2023-12-01' existing = {
  name: '${prefix}-web'
}

var siteLogCategories = [
  'AppServiceHTTPLogs'
  'AppServiceConsoleLogs'
  'AppServicePlatformLogs'
]

resource apiDiagnostics 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: '${prefix}-api-logs'
  scope: apiSite
  dependsOn: [
    appService
  ]
  properties: {
    workspaceId: logAnalytics.outputs.id
    logs: [for category in siteLogCategories: { category: category, enabled: true }]
    metrics: [{ category: 'AllMetrics', enabled: true }]
  }
}

resource workersDiagnostics 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: '${prefix}-workers-logs'
  scope: workersSite
  dependsOn: [
    appService
  ]
  properties: {
    workspaceId: logAnalytics.outputs.id
    logs: [for category in siteLogCategories: { category: category, enabled: true }]
    metrics: [{ category: 'AllMetrics', enabled: true }]
  }
}

resource frontendDiagnostics 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: '${prefix}-web-logs'
  scope: frontendSite
  dependsOn: [
    appService
  ]
  properties: {
    workspaceId: logAnalytics.outputs.id
    logs: [for category in siteLogCategories: { category: category, enabled: true }]
    metrics: [{ category: 'AllMetrics', enabled: true }]
  }
}

// ---------------------------------------------------------------------------------------------
// Outputs (names and ids only; no secret material)
// ---------------------------------------------------------------------------------------------

@description('Name of the API site.')
output apiSiteName string = appService.outputs.apiSiteName

@description('Name of the workers site.')
output workersSiteName string = appService.outputs.workersSiteName

@description('Name of the frontend site.')
output frontendSiteName string = appService.outputs.frontendSiteName

@description('Default host name of the frontend site (the only public surface).')
output frontendHostName string = appService.outputs.frontendHostName

@description('Default host name of the API site (private; reached through its private endpoint).')
output apiHostName string = appService.outputs.apiHostName

@description('Object id of the API managed identity.')
output apiPrincipalId string = appServiceBootstrap.outputs.apiPrincipalId

@description('Object id of the workers managed identity.')
output workersPrincipalId string = appServiceBootstrap.outputs.workersPrincipalId

@description('Cosmos DB account name.')
output cosmosAccountName string = cosmosName

@description('Cosmos DB document endpoint (https URL; the host resolves to the private endpoint).')
output cosmosEndpoint string = cosmos.outputs.documentEndpoint

@description('Cosmos DB database name.')
output cosmosDatabaseName string = cosmosData.outputs.databaseName

@description('Event Hubs namespace name.')
output eventHubsNamespaceName string = eventHubsName

@description('Event Hubs fully qualified namespace host name (no scheme or port).')
output eventHubsFqdn string = replace(
  replace(replace(eventHubs.outputs.serviceBusEndpoint, 'https://', ''), ':443', ''),
  '/',
  ''
)

@description('Event hub name for telemetry.')
output eventHubName string = messaging.outputs.eventHubName

@description('Storage account name (archive, quarantine and checkpoints).')
output storageAccountName string = storageName

@description('Archive container name.')
output archiveContainerName string = messaging.outputs.archiveContainerName

@description('Key Vault name; empty when no vault is deployed.')
output keyVaultName string = deployKeyVault ? keyVaultNameValue : ''

@description('PRP-109: name of the interaction content key (not its value); empty unless governanceProfile is north-star.')
output interactionKekName string = (northStar && deployKeyVault) ? interactionKeyName : ''

@description('PRP-109: interaction content blob container name; empty unless governanceProfile is north-star.')
output interactionContentContainerName string = northStar ? interactionContentContainer : ''

@description('Name (not value) of the pseudonym key secret the deploy script creates once.')
output pseudonymSecretName string = pseudonymSecret

@description('Resource ids of the hub private endpoints created by this deployment.')
output privateEndpointIds array = concat(
  [
    cosmosEndpoint.outputs.id
    eventHubsEndpoint.outputs.id
    blobEndpoint.outputs.id
    apiEndpoint.outputs.id
  ],
  deployKeyVault ? [keyVaultEndpoint!.outputs.id] : []
)
