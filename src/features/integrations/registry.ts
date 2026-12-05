import type { IntegrationId } from "@/types";
import type { IntegrationAdapter, IntegrationDefinition } from "./types";
import { zoteroAdapter, zoteroDefinition } from "./adapters/zotero-adapter";
import { orcidAdapter, orcidDefinition } from "./adapters/orcid-adapter";
import { githubAdapter, githubDefinition } from "./adapters/github-adapter";
import {
  googleDriveAdapter,
  googleDriveDefinition,
} from "./adapters/google-drive-adapter";

export const slackDefinition: IntegrationDefinition = {
  id: "slack",
  name: "Slack",
  mark: "#",
  description:
    "Post review and import summaries to a lab channel. Not available in this demo.",
  dataAccess: "Channel list and the ability to post messages.",
  scopes: ["channels:read", "chat:write"],
  category: "communication",
  capabilities: [],
  demoAccount: "not configured",
  demoNote:
    "Slack messaging is deferred until the backend/webhook phase. Only the card is shown.",
  configFields: [
    {
      key: "channel",
      label: "Channel name",
      placeholder: "e.g. #lab-updates",
    },
  ],
};

const slackAdapter: IntegrationAdapter = {
  id: "slack",
  definition: slackDefinition,
  capabilities: [],
  validateConfig() {
    return { ok: true, issues: [] };
  },
  previewSync() {
    return {
      providerId: "slack",
      kind: "import",
      simulated: true,
      label: "Slack (not available)",
      collections: [],
      items: [],
      warnings: [
        "Slack message delivery is not implemented in this phase. No network request is made.",
      ],
    };
  },
};

const adapters: Record<IntegrationId, IntegrationAdapter> = {
  zotero: zoteroAdapter,
  orcid: orcidAdapter,
  github: githubAdapter,
  "google-drive": googleDriveAdapter,
  slack: slackAdapter,
};

export const providerRegistry: IntegrationAdapter[] = [
  zoteroAdapter,
  orcidAdapter,
  googleDriveAdapter,
  githubAdapter,
  slackAdapter,
];

export const integrationDefinitions: IntegrationDefinition[] = [
  zoteroDefinition,
  orcidDefinition,
  googleDriveDefinition,
  githubDefinition,
  slackDefinition,
];

export function integrationById(id: IntegrationId): IntegrationDefinition {
  const definition = integrationDefinitions.find((item) => item.id === id);
  if (!definition) throw new Error("Unknown integration");
  return definition;
}

export function adapterById(id: IntegrationId): IntegrationAdapter {
  const adapter = adapters[id];
  if (!adapter) throw new Error("Unknown integration adapter");
  return adapter;
}

export function isIntegrationId(value: string): value is IntegrationId {
  return integrationDefinitions.some((item) => item.id === value);
}

export const integrationEventOptions = [
  "project.created",
  "project.updated",
  "notebook.updated",
  "research_log.created",
  "experiment_run.completed",
  "hypothesis.updated",
  "decision.created",
  "snapshot.created",
  "review.approved",
  "comment.created",
  "import.completed",
  "export.completed",
  "backup.restored",
  "integration.connected",
  "integration.synced",
  "webhook.changed",
];

export const apiKeyScopeOptions = [
  "papers:read",
  "papers:write",
  "experiments:read",
  "reviews:read",
  "comments:read",
  "imports:write",
  "exports:read",
];
