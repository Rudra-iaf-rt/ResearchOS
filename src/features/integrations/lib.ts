/**
 * Backwards-compatible surface for existing Phase 4 imports.
 *
 * Provider metadata now lives in the registry so cards are generated from one
 * source of truth. `lib.ts` stays as the stable import path for older modules.
 */
export {
  adapterById,
  apiKeyScopeOptions,
  integrationById,
  integrationDefinitions,
  integrationEventOptions,
  isIntegrationId,
  providerRegistry,
  slackDefinition,
} from "./registry";

export type {
  IntegrationAdapter,
  IntegrationCategory,
  IntegrationDefinition,
  ProviderConfigField,
  SyncPreview,
  SyncPreviewItem,
} from "./types";

export {
  deriveProviderStatus,
  normalizeIntegrationError,
  providerStatusLabels,
} from "./types";
