import type {
  ExternalRecordKind,
  IntegrationCapability,
  IntegrationConnection,
  IntegrationError,
  IntegrationErrorCode,
  IntegrationId,
  IntegrationSyncKind,
  ProviderStatus,
} from "@/types";

export type IntegrationCategory =
  | "reference"
  | "identity"
  | "storage"
  | "code"
  | "communication";

export interface ProviderConfigField {
  key: string;
  label: string;
  placeholder?: string;
  help?: string;
  required?: boolean;
  /** Secret fields are never persisted in full; only the last four characters. */
  secret?: boolean;
  type?: "text" | "url" | "select";
  options?: Array<{ value: string; label: string }>;
}

export interface IntegrationDefinition {
  id: IntegrationId;
  name: string;
  mark: string;
  description: string;
  dataAccess: string;
  scopes: string[];
  category: IntegrationCategory;
  capabilities: IntegrationCapability[];
  configFields: ProviderConfigField[];
  /** Human-readable demo account label used in seeded/demo connections. */
  demoAccount: string;
  /** Short label explaining what the demo preview contains. */
  demoNote: string;
}

export interface ValidationIssue {
  field?: string;
  message: string;
}

export interface ValidationResult {
  ok: boolean;
  issues: ValidationIssue[];
}

export interface SyncPreviewItem {
  externalId: string;
  title: string;
  kind: ExternalRecordKind;
  metadata: Record<string, string | number | boolean | null>;
  sourceUrl?: string;
  collection?: string;
  duplicate: boolean;
  /** Suggestion for the default resolution. */
  action: "create" | "skip" | "update";
}

export interface SyncPreviewLibraryInfo {
  name: string;
  itemCount: number;
  collectionCount: number;
}

export interface SyncPreview {
  providerId: IntegrationId;
  kind: IntegrationSyncKind;
  simulated: true;
  label: string;
  collections: string[];
  library?: SyncPreviewLibraryInfo;
  items: SyncPreviewItem[];
  warnings: string[];
}

export interface SyncInput {
  projectId?: string | null;
  /** External IDs selected for the action. Empty means "everything previewed". */
  selection?: string[];
  folderId?: string | null;
  repository?: string | null;
}

export interface AdapterContext {
  /** Existing paper identifiers already in the workspace, used for duplicates. */
  existingPaperDois: string[];
  existingPaperTitles: string[];
  existingPaperExternalIds: string[];
}

/**
 * Pure provider contract. Persistence, permissions, and activity logging live
 * in `api.ts`; adapters only describe and validate a provider so they can be
 * tested without storage or network access.
 */
export interface IntegrationAdapter {
  id: IntegrationId;
  definition: IntegrationDefinition;
  capabilities: IntegrationCapability[];
  validateConfig(config: Record<string, string>): ValidationResult;
  previewSync(input: SyncInput, context: AdapterContext): SyncPreview;
}

export interface NormalizedIntegrationError extends IntegrationError {
  code: IntegrationErrorCode;
}

export function normalizeIntegrationError(error: unknown): NormalizedIntegrationError {
  if (typeof error === "object" && error !== null && "code" in error) {
    const candidate = error as Partial<NormalizedIntegrationError>;
    if (candidate.code && candidate.message) {
      return {
        code: candidate.code,
        message: candidate.message,
        field: candidate.field,
      };
    }
  }
  if (error instanceof Error) {
    return { code: "unknown", message: error.message };
  }
  return { code: "unknown", message: "An unexpected integration error occurred." };
}

/**
 * Derive the user-facing status from a stored connection and optional runtime
 * flags. A simulated connection is never returned as a plain "connected".
 */
export function deriveProviderStatus(
  connection: IntegrationConnection | undefined,
  options: { syncing?: boolean; configComplete?: boolean } = {},
): ProviderStatus {
  if (!connection) {
    return options.configComplete === false
      ? "configuration_required"
      : "not_connected";
  }
  if (options.syncing || connection.data?.syncState === "syncing") {
    return "syncing";
  }
  if (connection.status === "error") return "error";
  if (connection.status === "disconnected") return "disconnected";
  if (options.configComplete === false) return "configuration_required";
  return "connected_demo";
}

export const providerStatusLabels: Record<ProviderStatus, string> = {
  not_connected: "Not connected",
  configuration_required: "Configuration required",
  connected_demo: "Connected (demo)",
  syncing: "Syncing (simulated)",
  error: "Error",
  disconnected: "Disconnected",
};
