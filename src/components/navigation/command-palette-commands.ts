import type { Permission } from "@/services/identity/types";
import type { CreateKind } from "./create-dialogs-provider";

export type CommandIconName =
  | "activity"
  | "bell"
  | "book-plus"
  | "camera"
  | "check-square"
  | "clipboard"
  | "cloud-upload"
  | "database"
  | "download"
  | "file"
  | "flask"
  | "folder"
  | "folder-open"
  | "keyboard"
  | "key"
  | "layout-template"
  | "library"
  | "lightbulb"
  | "microscope"
  | "moon"
  | "network"
  | "notebook"
  | "plug"
  | "rotate-ccw"
  | "rss"
  | "scale"
  | "settings"
  | "sparkles"
  | "square-check"
  | "trash"
  | "trending-up"
  | "upload"
  | "users"
  | "webhook";

export type CommandAction =
  | { type: "navigate"; href: string }
  | { type: "create"; kind: CreateKind }
  | { type: "shortcuts" }
  | { type: "theme" };

export interface CommandDescriptor {
  id: string;
  label: string;
  sublabel?: string;
  group: string;
  icon: CommandIconName;
  keywords?: string;
  /** Hide the command when the current principal lacks this permission. */
  permission?: Permission;
  action: CommandAction;
}

/**
 * The complete command palette catalogue. Kept pure so navigation targets,
 * duplicate ids, and permission filtering can be tested without the UI.
 */
export const commandDescriptors: CommandDescriptor[] = [
  // Navigate
  {
    id: "nav-overview",
    label: "Overview",
    sublabel: "Dashboard",
    group: "Navigate",
    icon: "activity",
    action: { type: "navigate", href: "/app" },
  },
  {
    id: "nav-projects",
    label: "Projects",
    group: "Navigate",
    icon: "folder",
    action: { type: "navigate", href: "/app/projects" },
  },
  {
    id: "nav-experiments",
    label: "Experiments",
    sublabel: "Parameters, runs, and results",
    group: "Navigate",
    icon: "flask",
    action: { type: "navigate", href: "/app/experiments" },
  },
  {
    id: "nav-hypotheses",
    label: "Hypotheses",
    sublabel: "Evidence and status board",
    group: "Navigate",
    icon: "lightbulb",
    action: { type: "navigate", href: "/app/hypotheses" },
  },
  {
    id: "nav-decisions",
    label: "Decisions",
    sublabel: "ADR-style research records",
    group: "Navigate",
    icon: "scale",
    action: { type: "navigate", href: "/app/decisions" },
  },
  {
    id: "nav-snapshots",
    label: "Research snapshots",
    sublabel: "Frozen project manifests",
    group: "Navigate",
    icon: "camera",
    action: { type: "navigate", href: "/app/snapshots" },
  },
  {
    id: "nav-insights",
    label: "Insights",
    sublabel: "Trends, mode balance, stalled projects",
    group: "Navigate",
    icon: "trending-up",
    keywords: "analytics metrics reports",
    action: { type: "navigate", href: "/app/insights" },
  },
  {
    id: "nav-templates",
    label: "Templates",
    sublabel: "Reusable project, notebook, protocol, experiment",
    group: "Navigate",
    icon: "layout-template",
    keywords: "blueprint scaffold",
    action: { type: "navigate", href: "/app/templates" },
  },
  {
    id: "nav-tasks",
    label: "Tasks & Milestones",
    group: "Navigate",
    icon: "square-check",
    action: { type: "navigate", href: "/app/tasks" },
  },
  {
    id: "nav-notebooks",
    label: "Notebooks",
    group: "Navigate",
    icon: "notebook",
    action: { type: "navigate", href: "/app/notebooks" },
  },
  {
    id: "nav-library",
    label: "Research Library",
    group: "Navigate",
    icon: "library",
    action: { type: "navigate", href: "/app/library" },
  },
  {
    id: "nav-files",
    label: "Files",
    group: "Navigate",
    icon: "folder-open",
    action: { type: "navigate", href: "/app/files" },
  },
  {
    id: "nav-knowledge",
    label: "Knowledge Graph",
    sublabel: "Links between artifacts",
    group: "Navigate",
    icon: "network",
    action: { type: "navigate", href: "/app/knowledge" },
  },
  {
    id: "nav-activity",
    label: "Activity",
    group: "Navigate",
    icon: "activity",
    action: { type: "navigate", href: "/app/activity" },
  },
  {
    id: "nav-research-log",
    label: "Today's research log",
    sublabel: "Daily research time and history",
    group: "Navigate",
    icon: "microscope",
    action: { type: "navigate", href: "/app/log" },
  },
  {
    id: "nav-feed",
    label: "Research Feed",
    sublabel: "Timeline of research events",
    group: "Navigate",
    icon: "rss",
    action: { type: "navigate", href: "/app/feed" },
  },
  {
    id: "nav-notifications",
    label: "Notifications",
    sublabel: "Mentions, reviews, and deadlines",
    group: "Navigate",
    icon: "bell",
    action: { type: "navigate", href: "/app/notifications" },
  },
  {
    id: "nav-settings",
    label: "Settings",
    group: "Navigate",
    icon: "settings",
    action: { type: "navigate", href: "/app/settings" },
  },
  {
    id: "nav-reviews",
    label: "Reviews",
    sublabel: "Assigned, requested, and completed reviews",
    group: "Navigate",
    icon: "clipboard",
    action: { type: "navigate", href: "/app/reviews" },
  },
  {
    id: "nav-import",
    label: "Import research data",
    sublabel: "BibTeX, CSV, demo Zotero, folders",
    group: "Navigate",
    icon: "upload",
    action: { type: "navigate", href: "/app/import" },
  },
  {
    id: "nav-trash",
    label: "Trash",
    sublabel: "Restore deleted items within 30 days",
    group: "Navigate",
    icon: "trash",
    action: { type: "navigate", href: "/app/trash" },
  },
  {
    id: "nav-members",
    label: "Workspace members",
    sublabel: "Roles and pending invitations",
    group: "Navigate",
    icon: "users",
    action: { type: "navigate", href: "/app/settings/members" },
  },
  {
    id: "nav-integrations",
    label: "Open integrations",
    sublabel: "Demo connections, sync previews, provider data",
    group: "Navigate",
    icon: "plug",
    action: { type: "navigate", href: "/app/settings/integrations" },
  },
  {
    id: "nav-data",
    label: "Data & exports",
    sublabel: "Export, backup, and restore workspace data",
    group: "Navigate",
    icon: "database",
    permission: "data:export",
    action: { type: "navigate", href: "/app/settings/data" },
  },

  // Data & integrations
  {
    id: "export-workspace",
    label: "Export workspace",
    sublabel: "JSON, CSV, BibTeX, or Markdown",
    group: "Data & integrations",
    icon: "download",
    keywords: "download backup json csv bibtex markdown",
    permission: "data:export",
    action: { type: "navigate", href: "/app/settings/data?tab=export" },
  },
  {
    id: "create-backup",
    label: "Create backup",
    sublabel: "Versioned JSON with a SHA-256 checksum",
    group: "Data & integrations",
    icon: "database",
    keywords: "snapshot archive integrity",
    permission: "data:export",
    action: { type: "navigate", href: "/app/settings/data?tab=backup" },
  },
  {
    id: "restore-backup",
    label: "Restore backup",
    sublabel: "Verified merge or explicit clean restore",
    group: "Data & integrations",
    icon: "rotate-ccw",
    keywords: "import merge rollback checksum",
    permission: "data:restore",
    action: { type: "navigate", href: "/app/settings/data?tab=restore" },
  },
  {
    id: "manage-api-keys",
    label: "Manage API keys",
    sublabel: "Demo keys, scopes, expiry, and simulated usage",
    group: "Data & integrations",
    icon: "key",
    keywords: "token credential scopes",
    permission: "integration:manage",
    action: { type: "navigate", href: "/app/settings/integrations#api-keys" },
  },
  {
    id: "manage-webhooks",
    label: "Manage webhooks",
    sublabel: "Events, simulated deliveries, retries, payloads",
    group: "Data & integrations",
    icon: "webhook",
    keywords: "endpoint delivery retry payload",
    permission: "integration:manage",
    action: { type: "navigate", href: "/app/settings/integrations#webhooks" },
  },

  // Quick actions
  {
    id: "log-activity",
    label: "Log research activity",
    sublabel: "Quick capture · press C",
    group: "Quick actions",
    icon: "microscope",
    permission: "log:write",
    action: { type: "create", kind: "log" },
  },
  {
    id: "new-project",
    label: "New project",
    sublabel: "Start a research project",
    group: "Quick actions",
    icon: "sparkles",
    permission: "artifact:write",
    action: { type: "create", kind: "project" },
  },
  {
    id: "new-task",
    label: "New task",
    sublabel: "Capture the next action",
    group: "Quick actions",
    icon: "check-square",
    permission: "artifact:write",
    action: { type: "create", kind: "task" },
  },
  {
    id: "new-notebook",
    label: "New notebook",
    sublabel: "Open a writing space",
    group: "Quick actions",
    icon: "notebook",
    permission: "artifact:write",
    action: { type: "create", kind: "notebook" },
  },
  {
    id: "new-paper",
    label: "Add research paper",
    sublabel: "Save a citation",
    group: "Quick actions",
    icon: "book-plus",
    permission: "artifact:write",
    action: { type: "create", kind: "paper" },
  },
  {
    id: "upload",
    label: "Upload file",
    sublabel: "Add a dataset or document",
    group: "Quick actions",
    icon: "cloud-upload",
    permission: "artifact:write",
    action: { type: "create", kind: "upload" },
  },
  {
    id: "new-experiment",
    label: "New experiment",
    sublabel: "Capture parameters and queue runs",
    group: "Quick actions",
    icon: "flask",
    permission: "artifact:write",
    action: { type: "create", kind: "experiment" },
  },
  {
    id: "new-hypothesis",
    label: "New hypothesis",
    sublabel: "Add a testable prediction",
    group: "Quick actions",
    icon: "lightbulb",
    permission: "artifact:write",
    action: { type: "create", kind: "hypothesis" },
  },
  {
    id: "new-decision",
    label: "New decision",
    sublabel: "Record context and alternatives",
    group: "Quick actions",
    icon: "scale",
    permission: "artifact:write",
    action: { type: "create", kind: "decision" },
  },
  {
    id: "create-snapshot",
    label: "Create snapshot",
    sublabel: "Freeze a project manifest",
    group: "Quick actions",
    icon: "camera",
    permission: "artifact:write",
    action: { type: "create", kind: "snapshot" },
  },

  // Workspace
  {
    id: "show-shortcuts",
    label: "Show keyboard shortcuts",
    sublabel: "Press ? anywhere outside a text field",
    group: "Workspace",
    icon: "keyboard",
    action: { type: "shortcuts" },
  },
  {
    id: "toggle-theme",
    label: "Toggle theme",
    sublabel: "Switch between light and dark",
    group: "Workspace",
    icon: "moon",
    action: { type: "theme" },
  },
];

export function canRunCommand(
  descriptor: CommandDescriptor,
  can: (permission: Permission) => boolean,
): boolean {
  return descriptor.permission ? can(descriptor.permission) : true;
}

export function availableCommands(
  can: (permission: Permission) => boolean,
): CommandDescriptor[] {
  return commandDescriptors.filter((descriptor) => canRunCommand(descriptor, can));
}

export function duplicateCommandIds(
  descriptors: CommandDescriptor[] = commandDescriptors,
): string[] {
  const seen = new Set<string>();
  const duplicates = new Set<string>();
  descriptors.forEach((descriptor) => {
    if (seen.has(descriptor.id)) duplicates.add(descriptor.id);
    seen.add(descriptor.id);
  });
  return [...duplicates];
}
