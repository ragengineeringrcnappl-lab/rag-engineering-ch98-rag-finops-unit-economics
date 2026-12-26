// Azure deployment sketch for the RAG FinOps service (Chapter 98).
// NOT VALIDATED in this project: no Azure CLI was available when it was written, so `az bicep build` has not run.
// Resources: Log Analytics + Container Apps environment, Container Apps for the control and data planes,
// PostgreSQL Flexible Server with the VECTOR extension allow-listed, Azure OpenAI with text-embedding-3-large
// (dimensions 1536 are requested by the app) and a chat deployment. Feature flags are plain environment variables.

targetScope = 'resourceGroup'

@description('Azure region for the Container Apps, PostgreSQL and logs.')
param location string = resourceGroup().location

@description('Azure region for Azure OpenAI (must offer the chosen models).')
param openAiLocation string = location

@description('Short prefix for resource names (lowercase letters and digits).')
param namePrefix string = 'ragfinops'

@description('Container image for the backend (built from backend/Dockerfile and pushed to your registry).')
param backendImage string

@secure()
@description('PostgreSQL administrator password.')
param postgresAdminPassword string

@secure()
@description('HMAC key for demo or OIDC-issued identity tokens. 32+ characters outside development.')
param identitySecret string

@secure()
@description('Shared secret the data plane sends to the control plane for budget decisions. 32+ characters.')
param serviceSecret string

@description('FF_AZURE_EMBEDDINGS_ENABLED: use Azure text-embedding-3-large.')
param ffAzureEmbeddingsEnabled bool = false

@description('FF_AZURE_CHAT_ENABLED: use the Azure chat deployment for answers.')
param ffAzureChatEnabled bool = false

var tags = { project: 'chapter-98-rag-finops', data: 'synthetic' }

resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: '${namePrefix}-logs'
  location: location
  tags: tags
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 30
  }
}

resource env 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: '${namePrefix}-env'
  location: location
  tags: tags
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: logs.properties.customerId
        sharedKey: logs.listKeys().primarySharedKey
      }
    }
  }
}

resource pg 'Microsoft.DBforPostgreSQL/flexibleServers@2023-03-01-preview' = {
  name: '${namePrefix}-pg'
  location: location
  tags: tags
  sku: {
    name: 'Standard_B2s'
    tier: 'Burstable'
  }
  properties: {
    version: '17'
    administratorLogin: 'finopsadmin'
    administratorLoginPassword: postgresAdminPassword
    storage: { storageSizeGB: 64 }
    backup: { backupRetentionDays: 14, geoRedundantBackup: 'Disabled' }
    highAvailability: { mode: 'Disabled' }
  }
}

resource pgVector 'Microsoft.DBforPostgreSQL/flexibleServers/configurations@2023-03-01-preview' = {
  parent: pg
  name: 'azure.extensions'
  properties: {
    value: 'VECTOR'
    source: 'user-override'
  }
}

resource pgDb 'Microsoft.DBforPostgreSQL/flexibleServers/databases@2023-03-01-preview' = {
  parent: pg
  name: 'finops'
  properties: {
    charset: 'UTF8'
    collation: 'en_US.utf8'
  }
}

resource aoai 'Microsoft.CognitiveServices/accounts@2024-04-01-preview' = {
  name: '${namePrefix}-aoai'
  location: openAiLocation
  kind: 'OpenAI'
  tags: tags
  sku: { name: 'S0' }
  properties: {
    customSubDomainName: '${namePrefix}-aoai'
    publicNetworkAccess: 'Enabled'
  }
}

resource embeddingDeployment 'Microsoft.CognitiveServices/accounts/deployments@2024-04-01-preview' = {
  parent: aoai
  name: 'text-embedding-3-large'
  sku: { name: 'Standard', capacity: 50 }
  properties: {
    model: { format: 'OpenAI', name: 'text-embedding-3-large', version: '1' }
  }
}

resource chatDeployment 'Microsoft.CognitiveServices/accounts/deployments@2024-04-01-preview' = {
  parent: aoai
  name: 'gpt-4o-mini'
  sku: { name: 'Standard', capacity: 30 }
  properties: {
    model: { format: 'OpenAI', name: 'gpt-4o-mini', version: '2024-07-18' }
  }
  dependsOn: [ embeddingDeployment ]
}

var commonEnv = [
  { name: 'ENVIRONMENT', value: 'production' }
  { name: 'DATABASE_URL', value: 'postgresql://finopsadmin:${postgresAdminPassword}@${pg.properties.fullyQualifiedDomainName}:5432/finops?sslmode=require' }
  { name: 'IDENTITY_SECRET', secretRef: 'identity-secret' }
  { name: 'SERVICE_SECRET', secretRef: 'service-secret' }
  { name: 'DEMO_IDENTITY_ENABLED', value: 'false' }
  { name: 'EMBEDDING_MODEL_ID', value: ffAzureEmbeddingsEnabled ? 'text-embedding-3-large' : 'local-hash-1536' }
  { name: 'EMBEDDING_DIMENSIONS', value: '1536' }
  { name: 'FF_AZURE_EMBEDDINGS_ENABLED', value: string(ffAzureEmbeddingsEnabled) }
  { name: 'FF_AZURE_CHAT_ENABLED', value: string(ffAzureChatEnabled) }
  { name: 'FF_BUDGET_ROUTING_ENABLED', value: 'true' }
  { name: 'FF_BUDGET_ACTIONS_ENABLED', value: 'true' }
  { name: 'AZURE_OPENAI_ENDPOINT', value: aoai.properties.endpoint }
  { name: 'AZURE_OPENAI_API_KEY', secretRef: 'aoai-key' }
  { name: 'AZURE_EMBEDDING_DEPLOYMENT', value: 'text-embedding-3-large' }
  { name: 'AZURE_CHAT_DEPLOYMENT', value: 'gpt-4o-mini' }
]

resource controlPlane 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${namePrefix}-control'
  location: location
  tags: tags
  properties: {
    managedEnvironmentId: env.id
    configuration: {
      ingress: { external: true, targetPort: 8001, transport: 'auto' }
      secrets: [
        { name: 'identity-secret', value: identitySecret }
        { name: 'service-secret', value: serviceSecret }
        { name: 'aoai-key', value: aoai.listKeys().key1 }
      ]
    }
    template: {
      containers: [
        {
          name: 'control-plane'
          image: backendImage
          command: [ 'uvicorn', 'app.control_plane.api:app', '--host', '0.0.0.0', '--port', '8001' ]
          env: concat(commonEnv, [ { name: 'SERVICE_NAME', value: 'control-plane' } ])
          resources: { cpu: json('0.5'), memory: '1Gi' }
        }
      ]
      scale: { minReplicas: 1, maxReplicas: 3 }
    }
  }
}

resource dataPlane 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${namePrefix}-data'
  location: location
  tags: tags
  properties: {
    managedEnvironmentId: env.id
    configuration: {
      ingress: { external: true, targetPort: 8000, transport: 'auto' }
      secrets: [
        { name: 'identity-secret', value: identitySecret }
        { name: 'service-secret', value: serviceSecret }
        { name: 'aoai-key', value: aoai.listKeys().key1 }
      ]
    }
    template: {
      containers: [
        {
          name: 'data-plane'
          image: backendImage
          command: [ 'uvicorn', 'app.data_plane.api:app', '--host', '0.0.0.0', '--port', '8000' ]
          env: concat(commonEnv, [
            { name: 'SERVICE_NAME', value: 'data-plane' }
            { name: 'CONTROL_PLANE_URL', value: 'http://${namePrefix}-control' }
            { name: 'SEED_ON_START', value: 'false' }
          ])
          resources: { cpu: json('0.5'), memory: '1Gi' }
        }
      ]
      scale: { minReplicas: 1, maxReplicas: 3 }
    }
  }
}

output controlUrl string = 'https://${controlPlane.properties.configuration.ingress.fqdn}'
output dataUrl string = 'https://${dataPlane.properties.configuration.ingress.fqdn}'
output postgresHost string = pg.properties.fullyQualifiedDomainName
