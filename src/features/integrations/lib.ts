import type { IntegrationId } from "@/types";

export interface IntegrationDefinition {
  id: IntegrationId;
  name: string;
  mark: string;
  description: string;
  dataAccess: string;
  scopes: string[];
  category: "reference" | "identity" | "storage" | "code" | "communication";
}

export const integrationDefinitions: IntegrationDefinition[] = [
  {
    id: "zotero",
    name: "Zotero",
    mark: "Z",
    description:
      "Import references and collections from a Zotero library into the research library.",
    dataAccess: "Library items, collections, tags, and attachment metadata.",
    scopes: ["library:read", "collections:read"],
    category: "reference",
  },
  {
    id: "orcid",
    name: "ORCID",
    mark: "iD",
    description:
      "Display a verified researcher identity and publication record on the profile.",
    dataAccess: "Public profile, employment, and works metadata.",
    scopes: ["profile:read", "works:read"],
    category: "identity",
  },
  {
    id: "google-drive",
    name: "Google Drive",
    mark: "G",
    description:
      "Reference datasets and documents stored in a shared Drive folder.",
    dataAccess: "File names, folder structure, and selected file metadata.",
    scopes: ["drive.metadata:read", "drive.file:read"],
    category: "storage",
  },
  {
    id: "github",
    name: "GitHub",
    mark: "GH",
    description:
      "Link analysis repositories and commits to experiments and snapshots.",
    dataAccess: "Repository metadata, branches, and commit summaries.",
    scopes: ["repo:read", "metadata:read"],
    category: "code",
  },
  {
    id: "slack",
    name: "Slack",
    mark: "#",
    description:
      "Post review and import summaries to a lab channel. Not connected in this demo.",
    dataAccess: "Channel list and the ability to post messages.",
    scopes: ["channels:read", "chat:write"],
    category: "communication",
  },
];

export const integrationEventOptions = [
  "review.requested",
  "review.approved",
  "review.changes_requested",
  "comment.created",
  "import.completed",
  "member.invited",
  "trash.restored",
];

export const apiKeyScopeOptions = [
  "papers:read",
  "papers:write",
  "experiments:read",
  "reviews:read",
  "comments:read",
  "imports:write",
];

export function integrationById(id: IntegrationId): IntegrationDefinition {
  const definition = integrationDefinitions.find((item) => item.id === id);
  if (!definition) throw new Error("Unknown integration");
  return definition;
}
