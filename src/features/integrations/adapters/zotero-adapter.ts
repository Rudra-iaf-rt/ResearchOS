import type { IntegrationAdapter, IntegrationDefinition, SyncInput } from "../types";
import type { AdapterContext, SyncPreview, ValidationResult } from "../types";
import {
  buildPreview,
  requiredConfig,
  simulatedSyncNotice,
  type DemoRawItem,
} from "./base-adapter";

export const zoteroDefinition: IntegrationDefinition = {
  id: "zotero",
  name: "Zotero",
  mark: "Z",
  description:
    "Import references and collections from a Zotero library into the research library.",
  dataAccess: "Library items, collections, tags, and attachment metadata.",
  scopes: ["library:read", "collections:read"],
  category: "reference",
  capabilities: ["import", "sync_preview"],
  demoAccount: "Northlight Cognitive Neuroscience (demo library)",
  demoNote:
    "Bundled demo library with four references, collections, and item metadata. No Zotero account is accessed.",
  configFields: [
    {
      key: "apiKey",
      label: "Zotero API key",
      placeholder: "Paste a demo key (never stored in full)",
      help: "Only the last four characters are kept. The value is not sent anywhere.",
      required: true,
      secret: true,
    },
    {
      key: "libraryId",
      label: "Library ID or username",
      placeholder: "e.g. 1234567",
      required: true,
    },
    {
      key: "libraryType",
      label: "Library type",
      type: "select",
      options: [
        { value: "user", label: "User library" },
        { value: "group", label: "Group library" },
      ],
      required: true,
    },
  ],
};

const collections = [
  "Working Memory",
  "Methods & Pipelines",
  "Climate & Cities",
  "Catalysis",
];

const demoItems: DemoRawItem[] = [
  {
    externalId: "ZOTERO-DEMO-0001",
    title: "Oscillatory mechanisms of visual working memory",
    kind: "paper",
    collection: "Working Memory",
    doi: "10.1016/j.tics.2024.01.004",
    sourceUrl: "https://doi.org/10.1016/j.tics.2024.01.004",
    metadata: {
      provider: "Zotero (demo)",
      itemType: "journalArticle",
      authors: "Jensen, Ole; Bonnefond, Mathilde",
      year: 2024,
      journal: "Trends in Cognitive Sciences",
      doi: "10.1016/j.tics.2024.01.004",
      tags: "working memory; oscillations; review",
      citation: "Jensen, O., & Bonnefond, M. (2024). Trends in Cognitive Sciences.",
    },
  },
  {
    externalId: "ZOTERO-DEMO-0002",
    title: "A reproducible pipeline for high-density EEG preprocessing",
    kind: "paper",
    collection: "Methods & Pipelines",
    doi: "10.1016/j.jneumeth.2025.110012",
    sourceUrl: "https://doi.org/10.1016/j.jneumeth.2025.110012",
    metadata: {
      provider: "Zotero (demo)",
      itemType: "journalArticle",
      authors: "Rao, Arjun; Chen, Maya",
      year: 2025,
      journal: "Journal of Neuroscience Methods",
      doi: "10.1016/j.jneumeth.2025.110012",
      tags: "EEG; preprocessing; reproducibility",
      citation: "Rao, A., & Chen, M. (2025). Journal of Neuroscience Methods.",
    },
  },
  {
    externalId: "ZOTERO-DEMO-0003",
    title: "Urban heat exposure and canopy intervention priorities",
    kind: "paper",
    collection: "Climate & Cities",
    doi: "10.1016/j.uclim.2026.100221",
    sourceUrl: "https://doi.org/10.1016/j.uclim.2026.100221",
    metadata: {
      provider: "Zotero (demo)",
      itemType: "journalArticle",
      authors: "Nair, Priya; Alvarez, Tomas",
      year: 2026,
      journal: "Urban Climate",
      doi: "10.1016/j.uclim.2026.100221",
      tags: "urban heat; remote sensing; climate",
      citation: "Nair, P., & Alvarez, T. (2026). Urban Climate.",
    },
  },
  {
    externalId: "ZOTERO-DEMO-0004",
    title: "Photocatalytic hydrogen evolution on doped oxide heterostructures",
    kind: "paper",
    collection: "Catalysis",
    doi: "10.1021/acscatal.5b00421",
    sourceUrl: "https://doi.org/10.1021/acscatal.5b00421",
    metadata: {
      provider: "Zotero (demo)",
      itemType: "journalArticle",
      authors: "Fischer, Lena; Okafor, Samuel",
      year: 2025,
      journal: "ACS Catalysis",
      doi: "10.1021/acscatal.5b00421",
      tags: "catalysis; hydrogen; materials",
      citation: "Fischer, L., & Okafor, S. (2025). ACS Catalysis.",
    },
  },
];

export function zoteroPreview(
  input: SyncInput,
  context: AdapterContext,
): SyncPreview {
  const blocked = input.folderId && !collections.includes(input.folderId);
  const raw = blocked
    ? []
    : demoItems.filter(
        (item) => !input.folderId || item.collection === input.folderId,
      );
  return buildPreview({
    providerId: "zotero",
    kind: "import",
    label: "Demo Zotero library",
    collections,
    library: {
      name: zoteroDefinition.demoAccount,
      itemCount: demoItems.length,
      collectionCount: collections.length,
    },
    raw,
    context,
    warnings: [
      simulatedSyncNotice,
      ...(blocked ? [`Unknown collection "${input.folderId}".`] : []),
    ],
  });
}

export const zoteroAdapter: IntegrationAdapter = {
  id: "zotero",
  definition: zoteroDefinition,
  capabilities: ["import", "sync_preview"],
  validateConfig(config): ValidationResult {
    return requiredConfig(config, zoteroDefinition.configFields);
  },
  previewSync(input, context) {
    return zoteroPreview(input, context);
  },
};
