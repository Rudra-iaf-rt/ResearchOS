import type { IntegrationAdapter, IntegrationDefinition, SyncInput } from "../types";
import type { AdapterContext, SyncPreview, ValidationResult } from "../types";
import {
  buildPreview,
  simulatedSyncNotice,
  type DemoRawItem,
} from "./base-adapter";

export const githubDefinition: IntegrationDefinition = {
  id: "github",
  name: "GitHub",
  mark: "GH",
  description:
    "Link analysis repositories and commit references to research projects.",
  dataAccess: "Repository metadata, default branch, and commit summaries.",
  scopes: ["repo:read", "metadata:read"],
  category: "code",
  capabilities: ["import", "repository_link", "sync_preview"],
  demoAccount: "northlight-lab (demo account)",
  demoNote:
    "Bundled demo repositories and commit metadata. No repository is cloned and no external code runs.",
  configFields: [
    {
      key: "username",
      label: "GitHub username or organisation",
      placeholder: "e.g. northlight-lab",
      required: true,
    },
    {
      key: "token",
      label: "Personal access token (demo)",
      placeholder: "Paste a demo token (never stored in full)",
      help: "Only the last four characters are kept. Nothing is sent to GitHub.",
      secret: true,
    },
  ],
};

const repositories: Array<{
  name: string;
  description: string;
  branch: string;
  commit: string;
  updated: string;
  license: string;
  url: string;
}> = [
  {
    name: "eeg-preprocessing-pipeline",
    description: "Deterministic preprocessing pipeline for high-density EEG.",
    branch: "main",
    commit: "9f3c2ab",
    updated: "2026-11-24",
    license: "MIT",
    url: "https://github.com/northlight-lab/eeg-preprocessing-pipeline",
  },
  {
    name: "working-memory-oscillations",
    description: "Analysis code for theta-gamma coupling experiments.",
    branch: "main",
    commit: "d41e77c",
    updated: "2026-11-18",
    license: "Apache-2.0",
    url: "https://github.com/northlight-lab/working-memory-oscillations",
  },
  {
    name: "urban-heat-priority-index",
    description: "Ward-level urban heat exposure and canopy prioritisation.",
    branch: "develop",
    commit: "a0b91de",
    updated: "2026-10-30",
    license: "BSD-3-Clause",
    url: "https://github.com/northlight-lab/urban-heat-priority-index",
  },
];

const demoItems: DemoRawItem[] = repositories.map((repo) => ({
  externalId: `gh:${repo.name}`,
  title: repo.name,
  kind: "repository",
  sourceUrl: repo.url,
  metadata: {
    provider: "GitHub (demo)",
    owner: "northlight-lab",
    repository: repo.name,
    defaultBranch: repo.branch,
    commitSha: repo.commit,
    lastUpdated: repo.updated,
    description: repo.description,
    license: repo.license,
    url: repo.url,
  },
}));

export function githubPreview(
  input: SyncInput,
  context: AdapterContext,
): SyncPreview {
  const raw = input.repository
    ? demoItems.filter(
        (item) =>
          item.externalId === input.repository ||
          item.title === input.repository,
      )
    : demoItems;
  return buildPreview({
    providerId: "github",
    kind: "repository_link",
    label: "Demo GitHub repositories",
    collections: ["northlight-lab"],
    raw,
    context,
    warnings: [
      simulatedSyncNotice,
      "Linking a repository stores metadata and a commit reference only.",
      ...(input.repository && raw.length === 0
        ? [`Repository "${input.repository}" was not found in the demo account.`]
        : []),
    ],
  });
}

export const githubAdapter: IntegrationAdapter = {
  id: "github",
  definition: githubDefinition,
  capabilities: ["import", "repository_link", "sync_preview"],
  validateConfig(config): ValidationResult {
    const username = (config.username ?? "").trim();
    if (!username) {
      return {
        ok: false,
        issues: [
          { field: "username", message: "A GitHub username or organisation is required." },
        ],
      };
    }
    if (!/^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$/.test(username)) {
      return {
        ok: false,
        issues: [
          {
            field: "username",
            message: "Use a valid GitHub username (letters, numbers, and hyphens).",
          },
        ],
      };
    }
    return { ok: true, issues: [] };
  },
  previewSync(input, context) {
    return githubPreview(input, context);
  },
};
