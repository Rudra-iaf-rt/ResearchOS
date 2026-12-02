import type {
  DemoApiKey,
  IntegrationConnection,
  IntegrationId,
  WebhookConfig,
} from "@/types";
import { uid } from "@/lib/format";
import {
  logActivity,
  mutateDb,
  pushNotification,
  readDb,
} from "@/services/mock/client";
import {
  assertPermissionFor,
  assertWorkspace,
  getCollaborationContext,
} from "@/features/collaboration/access";
import {
  apiKeyScopeOptions,
  integrationById,
  integrationDefinitions,
} from "./lib";

export interface DemoApiKeyInput {
  name: string;
  scopes: string[];
}

export interface WebhookInput {
  name: string;
  url: string;
  events: string[];
  enabled: boolean;
}

const DEMO_TOKEN_PREFIX = "demo_not_a_real_key";

function assertIntegrationId(id: string): asserts id is IntegrationId {
  if (!integrationDefinitions.some((item) => item.id === id)) {
    throw new Error("Unknown integration");
  }
}

export const integrationsApi = {
  list: (): Promise<IntegrationConnection[]> =>
    readDb((db) =>
      db.integrations.filter(
        (connection) => connection.workspaceId === db.workspace.id,
      ),
    ),

  get: (id: IntegrationId): Promise<IntegrationConnection | null> =>
    readDb(
      (db) =>
        db.integrations.find(
          (connection) =>
            connection.workspaceId === db.workspace.id &&
            connection.integrationId === id,
        ) ?? null,
    ),

  connectDemo: async (id: IntegrationId): Promise<IntegrationConnection> => {
    const { identity, actor } = await getCollaborationContext();
    assertPermissionFor(identity, "integration:manage");
    assertIntegrationId(id);
    const definition = integrationById(id);
    return mutateDb((db) => {
      if (
        db.integrations.some(
          (connection) =>
            connection.workspaceId === db.workspace.id &&
            connection.integrationId === id &&
            connection.status === "connected",
        )
      ) {
        throw new Error(`${definition.name} is already connected in this demo`);
      }
      const now = new Date().toISOString();
      const connection: IntegrationConnection = {
        id: uid("connection"),
        workspaceId: db.workspace.id,
        integrationId: id,
        status: "connected",
        accountLabel:
          id === "orcid" ? "0000-0002-1825-0097" : db.user.email,
        scopes: [...definition.scopes],
        connectedAt: now,
        connectedBy: actor.userId,
      };
      db.integrations = db.integrations.filter(
        (item) =>
          !(
            item.workspaceId === db.workspace.id && item.integrationId === id
          ),
      );
      db.integrations.push(connection);
      logActivity(db, {
        category: "integration",
        action: "connected an integration (demo)",
        target: definition.name,
        detail: "Simulated connection. No OAuth or network request was made.",
      });
      pushNotification(db, {
        kind: "integration",
        title: `${definition.name} connected (demo)`,
        description:
          "This is a simulated connection. No provider account was contacted.",
        href: "/app/settings/integrations",
      });
      return connection;
    });
  },

  updateConfig: async (
    id: IntegrationId,
    input: { scopes: string[] },
  ): Promise<IntegrationConnection> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "integration:manage");
    assertIntegrationId(id);
    return mutateDb((db) => {
      const connection = db.integrations.find(
        (item) =>
          item.workspaceId === db.workspace.id && item.integrationId === id,
      );
      if (!connection) throw new Error("Integration is not connected");
      if (input.scopes.length === 0) throw new Error("Keep at least one scope");
      connection.scopes = [...input.scopes];
      logActivity(db, {
        category: "integration",
        action: "updated integration scopes (demo)",
        target: integrationById(id).name,
      });
      return connection;
    });
  },

  disconnect: async (id: IntegrationId): Promise<{ id: IntegrationId }> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "integration:manage");
    assertIntegrationId(id);
    return mutateDb((db) => {
      const connection = db.integrations.find(
        (item) =>
          item.workspaceId === db.workspace.id && item.integrationId === id,
      );
      if (!connection) throw new Error("Integration is not connected");
      db.integrations = db.integrations.filter(
        (item) => item.id !== connection.id,
      );
      logActivity(db, {
        category: "integration",
        action: "disconnected an integration (demo)",
        target: integrationById(id).name,
      });
      return { id };
    });
  },

  listApiKeys: (): Promise<DemoApiKey[]> =>
    readDb((db) =>
      db.apiKeys
        .filter((key) => key.workspaceId === db.workspace.id)
        .sort((a, b) => b.createdAt.localeCompare(a.createdAt)),
    ),

  createDemoApiKey: async (
    input: DemoApiKeyInput,
  ): Promise<{ record: DemoApiKey; token: string }> => {
    const { identity, actor } = await getCollaborationContext();
    assertPermissionFor(identity, "integration:manage");
    const name = input.name.trim();
    if (name.length < 3) throw new Error("Give the key a name of at least 3 characters");
    if (input.scopes.length === 0) throw new Error("Select at least one scope");
    if (input.scopes.some((scope) => !apiKeyScopeOptions.includes(scope))) {
      throw new Error("Choose only supported demo scopes");
    }
    // Obvious nonfunctional token. Only the prefix and last four characters are
    // persisted; the full value is returned once and never logged.
    const token = `${DEMO_TOKEN_PREFIX}_${uid("token")}`;
    const record = await mutateDb((db) => {
      const key: DemoApiKey = {
        id: uid("api_key"),
        workspaceId: db.workspace.id,
        name,
        prefix: DEMO_TOKEN_PREFIX,
        lastFour: token.slice(-4),
        scopes: [...input.scopes],
        createdBy: actor.userId,
        createdAt: new Date().toISOString(),
        revokedAt: null,
      };
      db.apiKeys.unshift(key);
      logActivity(db, {
        category: "integration",
        action: "created a demo API key",
        target: name,
        detail: "Nonfunctional demo credential. The full token is never stored.",
      });
      pushNotification(db, {
        kind: "integration",
        title: "Demo API key created",
        description: `${name} is a nonfunctional demo key for interface testing.`,
        href: "/app/settings/integrations",
      });
      return key;
    });
    return { record, token };
  },

  revokeApiKey: async (id: string): Promise<DemoApiKey> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "integration:manage");
    return mutateDb((db) => {
      const key = db.apiKeys.find((item) => item.id === id);
      if (!key) throw new Error("API key not found");
      assertWorkspace(db, key.workspaceId);
      if (key.revokedAt) throw new Error("This key is already revoked");
      key.revokedAt = new Date().toISOString();
      logActivity(db, {
        category: "integration",
        action: "revoked a demo API key",
        target: key.name,
      });
      return key;
    });
  },

  listWebhooks: (): Promise<WebhookConfig[]> =>
    readDb((db) =>
      db.webhooks
        .filter((webhook) => webhook.workspaceId === db.workspace.id)
        .sort((a, b) => b.createdAt.localeCompare(a.createdAt)),
    ),

  createWebhook: async (input: WebhookInput): Promise<WebhookConfig> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "integration:manage");
    if (!input.url.startsWith("https://")) {
      throw new Error("Use an https:// endpoint");
    }
    if (input.events.length === 0) throw new Error("Select at least one event");
    return mutateDb((db) => {
      const now = new Date().toISOString();
      const webhook: WebhookConfig = {
        id: uid("webhook"),
        workspaceId: db.workspace.id,
        name: input.name.trim(),
        url: input.url.trim(),
        events: [...input.events],
        enabled: input.enabled,
        createdAt: now,
        updatedAt: now,
        lastTestedAt: null,
        lastTestResult: null,
      };
      db.webhooks.unshift(webhook);
      logActivity(db, {
        category: "integration",
        action: "created a demo webhook",
        target: webhook.name,
        detail: "No network delivery is configured in this local demo.",
      });
      return webhook;
    });
  },

  updateWebhook: async (
    id: string,
    input: Partial<WebhookInput>,
  ): Promise<WebhookConfig> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "integration:manage");
    return mutateDb((db) => {
      const webhook = db.webhooks.find((item) => item.id === id);
      if (!webhook) throw new Error("Webhook not found");
      assertWorkspace(db, webhook.workspaceId);
      if (input.url !== undefined && !input.url.startsWith("https://")) {
        throw new Error("Use an https:// endpoint");
      }
      if (input.events !== undefined && input.events.length === 0) {
        throw new Error("Select at least one event");
      }
      Object.assign(webhook, input, { updatedAt: new Date().toISOString() });
      logActivity(db, {
        category: "integration",
        action: "updated a demo webhook",
        target: webhook.name,
      });
      return webhook;
    });
  },

  testWebhookDemo: async (
    id: string,
  ): Promise<{ ok: true; simulated: true; message: string; webhook: WebhookConfig }> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "integration:manage");
    return mutateDb((db) => {
      const webhook = db.webhooks.find((item) => item.id === id);
      if (!webhook) throw new Error("Webhook not found");
      assertWorkspace(db, webhook.workspaceId);
      const now = new Date().toISOString();
      webhook.lastTestedAt = now;
      webhook.lastTestResult = "success";
      webhook.updatedAt = now;
      logActivity(db, {
        category: "integration",
        action: "ran a simulated webhook test",
        target: webhook.name,
        detail: "No network request was sent.",
      });
      return {
        ok: true,
        simulated: true,
        message:
          "Simulated delivery succeeded. No network request was sent and no endpoint was contacted.",
        webhook,
      };
    });
  },

  removeWebhook: async (id: string): Promise<{ id: string }> => {
    const { identity } = await getCollaborationContext();
    assertPermissionFor(identity, "integration:manage");
    return mutateDb((db) => {
      const webhook = db.webhooks.find((item) => item.id === id);
      if (!webhook) throw new Error("Webhook not found");
      assertWorkspace(db, webhook.workspaceId);
      db.webhooks = db.webhooks.filter((item) => item.id !== id);
      logActivity(db, {
        category: "integration",
        action: "deleted a demo webhook",
        target: webhook.name,
      });
      return { id };
    });
  },
};
