export type ISODateString = string;

export type ProjectStatus = "active" | "planning" | "on-hold" | "completed";

export interface Person {
  id: string;
  name: string;
  initials: string;
  role?: string;
  color: string;
}

export interface Project {
  id: string;
  /** Phase 7.1 workspace ownership (backfilled from v7 by migration v8). */
  workspaceId?: string;
  createdBy?: string;
  updatedBy?: string;
  title: string;
  description: string;
  objectives: string[];
  status: ProjectStatus;
  progress: number;
  tags: string[];
  startDate: ISODateString;
  targetDate: ISODateString;
  createdAt: ISODateString;
  updatedAt: ISODateString;
  owner: Person;
  members: Person[];
  accent: "teal" | "indigo" | "amber" | "rose" | "sky";
}

export type TaskStatus = "todo" | "in-progress" | "completed";
export type TaskPriority = "low" | "medium" | "high" | "urgent";

export interface Task {
  id: string;
  workspaceId?: string;
  createdBy?: string;
  updatedBy?: string;
  title: string;
  description?: string;
  status: TaskStatus;
  priority: TaskPriority;
  projectId: string | null;
  assignee: Person | null;
  dueDate: ISODateString | null;
  tags: string[];
  createdAt: ISODateString;
  updatedAt: ISODateString;
  completedAt: ISODateString | null;
  /** Project milestone this task rolls up to (Phase 2 project tree). */
  milestoneId?: string | null;
  /** Parent task when this record is a subtask (Phase 2 project tree). */
  parentTaskId?: string | null;
}

export type MilestoneStatus = "upcoming" | "in-progress" | "at-risk" | "completed";

export interface Milestone {
  id: string;
  workspaceId?: string;
  createdBy?: string;
  updatedBy?: string;
  projectId: string;
  title: string;
  description: string;
  dueDate: ISODateString;
  status: MilestoneStatus;
  progress: number;
}

export interface NotebookEntry {
  id: string;
  title: string;
  content: string;
  createdAt: ISODateString;
  updatedAt: ISODateString;
  author: Person;
}

export interface Notebook {
  id: string;
  workspaceId?: string;
  createdBy?: string;
  updatedBy?: string;
  title: string;
  description: string;
  projectId: string | null;
  tags: string[];
  favorite: boolean;
  entries: NotebookEntry[];
  createdAt: ISODateString;
  updatedAt: ISODateString;
  author: Person;
}

export type PaperReadStatus = "unread" | "reading" | "read";

export interface Paper {
  id: string;
  workspaceId?: string;
  createdBy?: string;
  updatedBy?: string;
  title: string;
  authors: string[];
  year: number;
  journal: string;
  doi: string;
  abstract: string;
  tags: string[];
  projectId: string | null;
  readStatus: PaperReadStatus;
  favorite: boolean;
  citations: number;
  addedAt: ISODateString;
  notes?: string;
  /** External landing page or provider URL, when supplied. */
  url?: string;
  /** Citation text supplied by the source, when available. */
  citation?: string;
  /** Stable provider identifier used for deterministic duplicate detection. */
  externalId?: string;
  /** Optional provenance for papers created by the Phase 4/6 import wizard. */
  provenance?: PaperProvenance;
}

export interface PaperProvenance {
  source: string;
  sourceFile: string;
  importedAt: ISODateString;
  importJobId: string;
  /** Provider-native identifier, when the source supplied one. */
  sourceExternalId?: string;
  /** Source values exactly as parsed, for auditability. */
  originalValues?: Record<string, string>;
  /** Target field -> source column mapping used for this import. */
  mapping?: Record<string, string>;
}

export type FileKind =
  | "pdf"
  | "dataset"
  | "image"
  | "document"
  | "code"
  | "spreadsheet"
  | "archive";

export type UploadStatus = "completed" | "metadata_only";

export interface ResearchFile {
  id: string;
  workspaceId?: string;
  createdBy?: string;
  updatedBy?: string;
  /** Optimistic-concurrency version returned by the server; absent on local demo rows. */
  version?: number;
  name: string;
  kind: FileKind;
  size: number;
  folderId: string | null;
  projectId: string | null;
  uploadedAt: ISODateString;
  uploadedBy: Person;
  starred: boolean;
  description?: string;
  /** Set when a file record was created from provider metadata only. */
  provenance?: FileProvenance;
  /**
   * WP-9.1 storage state. Local demo records and legacy rows are metadata-only;
   * `completed` means a validated binary is stored by the server.
   */
  uploadStatus?: UploadStatus;
  contentType?: string | null;
  checksumSha256?: string | null;
  storageProvider?: string | null;
  hasContent?: boolean;
}

export interface FileProvenance {
  source: string;
  sourceExternalId: string;
  importedAt: ISODateString;
  syncJobId: string;
  /** Metadata-only imports never contain the binary content. */
  metadataOnly: boolean;
  sourceUrl?: string;
}

export interface Folder {
  id: string;
  workspaceId?: string;
  createdBy?: string;
  updatedBy?: string;
  name: string;
  parentId: string | null;
  createdAt: ISODateString;
  /** Optional project association used by the Phase 2 file tree. */
  projectId?: string | null;
}

export type ActivityCategory =
  | "project"
  | "task"
  | "notebook"
  | "paper"
  | "file"
  | "milestone"
  | "research"
  | "experiment"
  | "hypothesis"
  | "decision"
  | "snapshot"
  | "share"
  | "review"
  | "comment"
  | "integration"
  | "import"
  | "trash"
  | "member";

/** The kind of work a researcher spent time on. */
export type ResearchMode =
  | "reading"
  | "writing"
  | "experiment"
  | "analysis"
  | "review"
  | "admin";

export type ArtifactType =
  | "project"
  | "task"
  | "notebook"
  | "paper"
  | "file"
  | "milestone";

export interface ArtifactRef {
  type: ArtifactType;
  id: string;
  label: string;
}

/** Node kinds rendered by the Phase 2 graph views. */
export type GraphNodeType =
  | "project"
  | "experiment"
  | "run"
  | "hypothesis"
  | "paper"
  | "notebook"
  | "dataset"
  | "decision";

/** Directional relationship kinds between graph nodes. */
export type GraphEdgeType =
  | "depends"
  | "derived_from"
  | "cites"
  | "tests"
  | "links"
  | "branches";

export interface GraphNodeMetadata {
  /** Optional sub-kind, e.g. `conclusion` for a hypothesis node. */
  kind?: string;
  description?: string;
  owner?: string;
  date?: string;
  artifactType?: ArtifactType;
  artifactId?: string;
  href?: string;
  projectId?: string | null;
  tags?: string[];
  metrics?: Array<{ label: string; value: string }>;
  /** Manual layout coordinates persisted with a node. */
  position?: { x: number; y: number };
  /** External citation nodes are not part of the local library. */
  inLibrary?: boolean;
  year?: number;
  journal?: string;
  authors?: string[];
  /** Limited Phase 2/3 hand-off action, resolved by the owning page. */
  action?: "open-experiment" | "open-run-logs" | "open-artifact";
  [key: string]: unknown;
}

export interface GraphNode {
  id: string;
  workspaceId?: string;
  type: GraphNodeType;
  label: string;
  status?: string;
  parentId?: string;
  metadata?: GraphNodeMetadata;
}

export interface GraphEdge {
  id: string;
  workspaceId?: string;
  from: string;
  to: string;
  type: GraphEdgeType;
}

export interface GraphData {
  nodes: GraphNode[];
  edges: GraphEdge[];
}

/** A citation edge between two library papers (mock, not externally verified). */
export interface CitationLink {
  id: string;
  workspaceId?: string;
  from: string;
  to: string;
}

export interface ResearchLogEntry {
  id: string;
  workspaceId: string;
  actorId: string;
  projectId: string | null;
  mode: ResearchMode;
  title: string;
  notes?: string;
  durationMinutes: number;
  artifact: ArtifactRef | null;
  /** When the work actually happened (ISO timestamp). */
  occurredAt: ISODateString;
  createdAt: ISODateString;
  updatedAt: ISODateString;
}

export type ResearchFeedSource = "activity" | "research-log";

/**
 * A normalized timeline event used by the research feed. Activity events and
 * research log entries are merged into one shape so the feed can filter across
 * both sources.
 */
export interface ResearchFeedItem {
  id: string;
  source: ResearchFeedSource;
  category: ActivityCategory;
  action: string;
  target: string;
  detail?: string;
  actor: Person;
  projectId: string | null;
  artifact: ArtifactRef | null;
  mode?: ResearchMode;
  durationMinutes?: number;
  createdAt: ISODateString;
}

export interface ActivityEvent {
  id: string;
  category: ActivityCategory;
  action: string;
  target: string;
  detail?: string;
  actor: Person;
  projectId: string | null;
  createdAt: ISODateString;
  /** Workspace boundary for records created after Phase 1. */
  workspaceId?: string;
  /** Research mode when the event came from a research log entry. */
  mode?: ResearchMode;
  /** Linked research artifact, when one was attached. */
  artifact?: ArtifactRef | null;
  /** Back-reference to the research log entry that produced the event. */
  researchLogId?: string;
}

export type NotificationKind =
  | "assignment"
  | "deadline"
  | "mention"
  | "review"
  | "comment"
  | "share"
  | "integration"
  | "import"
  | "member"
  | "system";

export interface AppNotification {
  id: string;
  workspaceId?: string;
  createdBy?: string;
  updatedBy?: string;
  kind: NotificationKind;
  title: string;
  description: string;
  createdAt: ISODateString;
  read: boolean;
  href?: string;
}

export interface Workspace {
  id: string;
  name: string;
  slug: string;
  plan: "Research Lab" | "Academic" | "Team";
  description: string;
  createdAt: ISODateString;
}

export interface UserProfile {
  id: string;
  name: string;
  email: string;
  initials: string;
  role: string;
  institution: string;
  field: string;
  bio: string;
  timezone: string;
  avatarColor: string;
}

export interface NotificationPreferences {
  taskAssignments: boolean;
  deadlineReminders: boolean;
  mentions: boolean;
  weeklyDigest: boolean;
  productUpdates: boolean;
}

export interface AppPreferences {
  theme: "light" | "dark" | "system";
  density: "comfortable" | "compact";
  reduceMotion: boolean;
  notifications: NotificationPreferences;
  /** When set, the dashboard Getting Started checklist stays dismissed. */
  gettingStartedDismissedAt?: ISODateString | null;
}

export interface AnalyticsPoint {
  week: string;
  tasks: number;
  notes: number;
  papers: number;
}

/* -------------------------------------------------------------------------- */
/* Phase 3 — Scientific Reasoning Engine                                      */
/* -------------------------------------------------------------------------- */

export type ExperimentStatus = "draft" | "queued" | "running" | "succeeded" | "failed";

export interface ParameterEntry {
  id: string;
  key: string;
  value: string;
}

export interface Experiment {
  id: string;
  workspaceId: string;
  projectId: string;
  hypothesisId: string | null;
  title: string;
  description: string;
  status: ExperimentStatus;
  parameters: ParameterEntry[];
  /** TipTap HTML scoped to this experiment. */
  notes: string;
  /** Linked notebooks and files (including datasets). */
  artifactRefs: ArtifactRef[];
  owner: Person;
  createdBy: string;
  createdAt: ISODateString;
  updatedAt: ISODateString;
}

export type RunStatus = "queued" | "running" | "succeeded" | "failed";

export interface ExperimentRun {
  id: string;
  workspaceId: string;
  experimentId: string;
  projectId: string;
  runNumber: number;
  label: string;
  status: RunStatus;
  /** Immutable snapshot of the experiment parameters at creation time. */
  parameters: ParameterEntry[];
  logs: string;
  artifactRefs: ArtifactRef[];
  startedAt: ISODateString | null;
  endedAt: ISODateString | null;
  durationSeconds: number | null;
  createdBy: string;
  createdAt: ISODateString;
  updatedAt: ISODateString;
}

export type HypothesisStatus = "proposed" | "testing" | "supported" | "refuted";

export interface Hypothesis {
  id: string;
  workspaceId: string;
  projectId: string;
  researchQuestion: string;
  statement: string;
  status: HypothesisStatus;
  owner: Person;
  createdBy: string;
  createdAt: ISODateString;
  updatedAt: ISODateString;
}

export type EvidenceStance = "supports" | "contradicts" | "neutral";

export interface HypothesisEvidence {
  id: string;
  workspaceId: string;
  hypothesisId: string;
  stance: EvidenceStance;
  description: string;
  artifact: ArtifactRef | null;
  createdBy: string;
  createdAt: ISODateString;
  updatedAt: ISODateString;
}

export type DecisionStatus = "proposed" | "accepted" | "superseded";

export interface DecisionAlternative {
  id: string;
  title: string;
  rationale: string;
}

/** A decision can reference experiment and hypothesis records as well as files. */
export type ResearchArtifactType =
  | ArtifactType
  | "experiment"
  | "hypothesis"
  | "decision";

export interface ResearchArtifactRef {
  type: ResearchArtifactType;
  id: string;
  label: string;
}

export interface ResearchDecision {
  id: string;
  workspaceId: string;
  projectId: string;
  title: string;
  context: string;
  decision: string;
  alternatives: DecisionAlternative[];
  artifacts: ResearchArtifactRef[];
  status: DecisionStatus;
  owner: Person;
  createdBy: string;
  createdAt: ISODateString;
  updatedAt: ISODateString;
}

export type SnapshotArtifactType =
  | "notebook"
  | "experiment"
  | "dataset"
  | "file"
  | "decision";

/**
 * A frozen copy of the metadata of a research artifact. Manifest entries are
 * written at snapshot creation time and are never re-queried live.
 */
export interface SnapshotManifestEntry {
  id: string;
  artifactId: string;
  artifactType: SnapshotArtifactType;
  title: string;
  projectId: string;
  /** Human-readable revision, e.g. `notebook v3` or `experiment parameter set a1b2`. */
  versionRef: string | null;
  selectedAt: ISODateString;
}

export interface ResearchSnapshot {
  id: string;
  workspaceId: string;
  projectId: string;
  label: string;
  description: string;
  manifest: SnapshotManifestEntry[];
  /** Only populated when a real DOI is supplied by the researcher. */
  doi: string | null;
  createdBy: string;
  createdAt: ISODateString;
}

export type VersionArtifactType = "notebook" | "experiment" | "project" | "document";

export interface VersionSnapshotData {
  notebook?: {
    title: string;
    description: string;
    tags: string[];
    entries: NotebookEntry[];
  };
  experiment?: {
    title: string;
    description: string;
    status: ExperimentStatus;
    parameters: ParameterEntry[];
    notes: string;
    artifactRefs: ArtifactRef[];
  };
  project?: {
    title: string;
    description: string;
    objectives: string[];
    tags: string[];
    status: ProjectStatus;
    progress: number;
  };
  document?: {
    title: string;
    content: string;
  };
}

export interface ArtifactVersion {
  id: string;
  workspaceId: string;
  artifactType: VersionArtifactType;
  artifactId: string;
  versionNumber: number;
  label: string;
  summary: string;
  /** Plain-text rendering used by the diff viewer. */
  content: string;
  /** Structured snapshot used for a lossless restore. */
  data: VersionSnapshotData;
  author: Person;
  createdAt: ISODateString;
}

/* -------------------------------------------------------------------------- */
/* Phase 4 — Collaboration & Trust                                            */
/* -------------------------------------------------------------------------- */

export type ShareRole = "owner" | "editor" | "commenter" | "viewer";

export type ShareArtifactType = "project" | "notebook" | "experiment" | "decision";

export interface Share {
  id: string;
  workspaceId: string;
  artifactType: ShareArtifactType;
  artifactId: string;
  personId: string;
  person: Person;
  /** Enriched from the member directory when available. */
  email?: string;
  role: ShareRole;
  invitedBy: string;
  createdAt: ISODateString;
  updatedAt: ISODateString;
}

export type ShareLinkAccess = "view" | "comment";

export interface ShareLink {
  id: string;
  workspaceId: string;
  artifactType: ShareArtifactType;
  artifactId: string;
  enabled: boolean;
  access: ShareLinkAccess;
  /** Local demo token only. It is not an authorization credential. */
  token: string;
  expiresAt: ISODateString | null;
  createdAt: ISODateString;
  updatedAt: ISODateString;
}

export type InvitationStatus = "pending" | "cancelled" | "accepted";

export interface ShareInvitation {
  id: string;
  workspaceId: string;
  artifactType: ShareArtifactType;
  artifactId: string;
  email: string;
  role: ShareRole;
  status: InvitationStatus;
  invitedBy: string;
  createdAt: ISODateString;
  updatedAt: ISODateString;
}

export type ReviewStatus = "open" | "in_review" | "approved" | "changes_requested";

export type ReviewArtifactType = "notebook" | "experiment" | "decision" | "project";

export interface ReviewRequest {
  id: string;
  workspaceId: string;
  artifactType: ReviewArtifactType;
  artifactId: string;
  artifactLabel: string;
  projectId: string | null;
  requester: Person;
  reviewer: Person;
  message: string;
  dueDate: ISODateString | null;
  status: ReviewStatus;
  createdAt: ISODateString;
  updatedAt: ISODateString;
  completedAt: ISODateString | null;
}

export type CommentArtifactType =
  | "notebook"
  | "experiment"
  | "decision"
  | "project"
  | "graph_node"
  | "review";

export interface CommentAnchor {
  /** Notebook entry that owns the anchored text. */
  entryId: string;
  /** TipTap document positions (not browser offsets). */
  from: number;
  to: number;
  quote: string;
}

export interface Comment {
  id: string;
  workspaceId: string;
  artifactType: CommentArtifactType;
  artifactId: string;
  /** Root comments have `parentId: null`; replies point at a root comment. */
  parentId: string | null;
  author: Person;
  body: string;
  anchor: CommentAnchor | null;
  resolved: boolean;
  resolvedBy: string | null;
  resolvedAt: ISODateString | null;
  createdAt: ISODateString;
  updatedAt: ISODateString;
}

export type IntegrationId =
  | "zotero"
  | "orcid"
  | "google-drive"
  | "github"
  | "slack";

export type IntegrationStatus = "connected" | "error" | "disconnected";

export type IntegrationCapability =
  | "import"
  | "export"
  | "sync_preview"
  | "sync"
  | "identity"
  | "repository_link"
  | "file_metadata";

/** User-facing provider state. Demo connections are never labelled "Connected". */
export type ProviderStatus =
  | "not_connected"
  | "configuration_required"
  | "connected_demo"
  | "syncing"
  | "error"
  | "disconnected";

export type IntegrationErrorCode =
  | "invalid_config"
  | "not_connected"
  | "unsupported_capability"
  | "validation_failed"
  | "not_found"
  | "conflict"
  | "demo_only"
  | "unknown";

export interface IntegrationError {
  code: IntegrationErrorCode;
  message: string;
  field?: string;
}

export interface IntegrationData {
  /** Provider-native configuration. Never contains a secret stored elsewhere. */
  config: Record<string, string>;
  /** A write-only demo secret placeholder; only its last four characters persist. */
  secretLastFour?: string;
  syncState?: "idle" | "syncing";
  lastSyncAt?: ISODateString | null;
}

export interface IntegrationConnection {
  id: string;
  workspaceId: string;
  integrationId: IntegrationId;
  status: IntegrationStatus;
  accountLabel: string;
  scopes: string[];
  connectedAt: ISODateString;
  connectedBy: string;
  lastError?: string;
  /** Phase 6 provider configuration and safe demo metadata. */
  data?: IntegrationData;
}

export type IntegrationSyncKind = "import" | "repository_link" | "file_metadata" | "profile";

export type IntegrationSyncStatus = "simulated" | "completed" | "failed";

export interface IntegrationSyncSummary {
  total: number;
  created: number;
  updated: number;
  skipped: number;
  failed: number;
}

export interface IntegrationSyncJob {
  id: string;
  workspaceId: string;
  providerId: IntegrationId;
  kind: IntegrationSyncKind;
  status: IntegrationSyncStatus;
  simulated: true;
  summary: IntegrationSyncSummary;
  externalRecordIds: string[];
  projectId: string | null;
  createdBy: string;
  createdAt: ISODateString;
  completedAt: ISODateString | null;
  error?: string;
}

export type ExternalRecordKind =
  | "paper"
  | "profile"
  | "employment"
  | "education"
  | "work"
  | "repository"
  | "commit"
  | "folder"
  | "file";

export interface IntegrationExternalRecord {
  id: string;
  workspaceId: string;
  providerId: IntegrationId;
  connectionId: string;
  syncJobId: string;
  kind: ExternalRecordKind;
  externalId: string;
  title: string;
  projectId: string | null;
  metadata: Record<string, string | number | boolean | null>;
  sourceUrl?: string;
  linkedAt: ISODateString;
}

export interface DemoApiKey {
  id: string;
  workspaceId: string;
  name: string;
  /** Public, obviously nonfunctional prefix. The full token is never stored. */
  prefix: string;
  lastFour: string;
  scopes: string[];
  createdBy: string;
  createdAt: ISODateString;
  revokedAt: ISODateString | null;
  /** Phase 6 safe lifecycle metadata. */
  expiresAt: ISODateString | null;
  lastUsedAt: ISODateString | null;
  usageCount: number;
}

export interface WebhookConfig {
  id: string;
  workspaceId: string;
  name: string;
  url: string;
  events: string[];
  enabled: boolean;
  createdAt: ISODateString;
  updatedAt: ISODateString;
  lastTestedAt: ISODateString | null;
  lastTestResult: "success" | "failure" | null;
}

export type WebhookDeliveryStatus = "simulated_success" | "simulated_failure";

export interface WebhookDelivery {
  id: string;
  workspaceId: string;
  webhookId: string;
  eventType: string;
  status: WebhookDeliveryStatus;
  responseStatus: number;
  attempt: number;
  simulated: true;
  requestedAt: ISODateString;
  completedAt: ISODateString;
  payloadPreview: string;
  error?: string;
}

export type ExportScope =
  | "workspace"
  | "project"
  | "notebook"
  | "library"
  | "experiments"
  | "hypotheses"
  | "decisions"
  | "snapshots"
  | "comments"
  | "files"
  | "activity";

export type ExportFormat = "json" | "csv" | "bibtex" | "markdown";

export interface ExportRecordCounts {
  /** Collection name → record count, so full backups can cover every collection. */
  [collection: string]: number | undefined;
  projects?: number;
  tasks?: number;
  milestones?: number;
  notebooks?: number;
  papers?: number;
  files?: number;
  experiments?: number;
  runs?: number;
  hypotheses?: number;
  evidence?: number;
  decisions?: number;
  snapshots?: number;
  comments?: number;
  reviews?: number;
  activity?: number;
  researchLog?: number;
}

export interface ExportJob {
  id: string;
  workspaceId: string;
  scope: ExportScope;
  format: ExportFormat;
  fileName: string;
  includedCollections: string[];
  recordCounts: ExportRecordCounts;
  bytes: number;
  checksum: string;
  createdBy: string;
  createdAt: ISODateString;
  simulated: true;
}

export interface BackupManifest {
  id: string;
  exportJobId: string;
  workspaceId: string;
  schemaVersion: number;
  appVersion: string;
  checksum: string;
  checksumAlgorithm: "SHA-256";
  fileName: string;
  includedCollections: string[];
  recordCounts: ExportRecordCounts;
  bytes: number;
  createdBy: string;
  createdAt: ISODateString;
  /** Phase 7.1 full-backup metadata. Absent on older manifests. */
  scope?: ExportScope;
  complete?: boolean;
  format?: string;
  workspace?: { id: string; name: string; slug: string };
  excludedCollections?: string[];
  excludedFields?: Record<string, string[]>;
  collectionChecksums?: Record<string, string>;
}

export type ImportSource =
  | "zotero"
  | "bibtex"
  | "csv"
  | "json"
  | "researchos"
  | "folder";

export type ImportJobStatus =
  | "ready"
  | "importing"
  | "completed"
  | "cancelled"
  | "failed";

export type ImportRecordStatus =
  | "valid"
  | "invalid"
  | "duplicate"
  | "imported"
  | "skipped"
  | "failed";

export interface ImportMappedRecord {
  title: string;
  authors: string[];
  year: number | null;
  journal: string;
  doi: string;
  abstract: string;
  tags: string[];
  projectId: string | null;
  notes: string;
  /** Phase 6 optional metadata used for provenance and duplicate matching. */
  url: string;
  citation: string;
  externalId: string;
}

export interface ImportRecord {
  id: string;
  sourceIndex: number;
  values: Record<string, string>;
  mapped: ImportMappedRecord;
  status: ImportRecordStatus;
  messages: string[];
}

export interface ImportSummary {
  total: number;
  valid: number;
  invalid: number;
  duplicates: number;
  imported: number;
  skipped: number;
  failed: number;
}

export interface ImportJob {
  id: string;
  workspaceId: string;
  source: ImportSource;
  fileName: string;
  status: ImportJobStatus;
  /** Target ResearchOS field -> source column. */
  mapping: Record<string, string>;
  records: ImportRecord[];
  summary: ImportSummary;
  createdBy: string;
  createdAt: ISODateString;
  completedAt: ISODateString | null;
  overwriteDuplicates: boolean;
}

export type TrashArtifactType =
  | "project"
  | "notebook"
  | "experiment"
  | "decision"
  | "paper"
  | "file"
  | "task"
  | "hypothesis";

export interface TrashRelatedRecords {
  tasks?: Task[];
  milestones?: Milestone[];
  versions?: ArtifactVersion[];
  runs?: ExperimentRun[];
  comments?: Comment[];
  reviews?: ReviewRequest[];
  shares?: Share[];
  shareLinks?: ShareLink[];
  shareInvitations?: ShareInvitation[];
  /** Project-owned reasoning records captured by the B-01 cascade policy. */
  experiments?: Experiment[];
  hypotheses?: Hypothesis[];
  decisions?: ResearchDecision[];
  snapshots?: ResearchSnapshot[];
  /** Persisted graph records owned by a deleted project. */
  graphNodes?: GraphNode[];
  graphEdges?: GraphEdge[];
  citations?: CitationLink[];
  /** Original project links cleared while a project sat in Trash. */
  projectLinks?: {
    notebooks: Array<{ id: string; projectId: string | null }>;
    papers: Array<{ id: string; projectId: string | null }>;
    files: Array<{ id: string; projectId: string | null }>;
    folders?: Array<{ id: string; projectId: string | null }>;
  };
  /** Original parents of subtasks promoted when a task was trashed. */
  promotedSubtasks?: Array<{ id: string; parentTaskId: string | null }>;
  evidence?: HypothesisEvidence[];
  hypothesisExperimentLinks?: Array<{
    experimentId: string;
    hypothesisId: string | null;
  }>;
  decisionArtifacts?: Array<{
    decisionId: string;
    artifact: ResearchArtifactRef;
  }>;
}

export interface TrashItem {
  id: string;
  workspaceId: string;
  artifactType: TrashArtifactType;
  artifactId: string;
  label: string;
  projectId: string | null;
  deletedBy: Person;
  deletedAt: ISODateString;
  expiresAt: ISODateString;
  /** Serialized original record, used for a lossless restore. */
  artifact: unknown;
  related: TrashRelatedRecords;
}

export interface WorkspaceMember {
  id: string;
  workspaceId: string;
  userId: string;
  name: string;
  email: string;
  initials: string;
  role: ShareRole;
  joinedAt: ISODateString;
  status: "active" | "suspended";
  avatarColor: string;
}

export interface MemberInvitation {
  id: string;
  workspaceId: string;
  email: string;
  role: ShareRole;
  status: "pending" | "cancelled" | "accepted";
  invitedBy: string;
  createdAt: ISODateString;
  updatedAt: ISODateString;
  resendCount: number;
  lastSentAt: ISODateString | null;
}

/* -------------------------------------------------------------------------- */
/* Phase 5 — Insights, Templates & Productivity                               */
/* -------------------------------------------------------------------------- */

export type TemplateKind = "project" | "notebook" | "protocol" | "experiment";

export interface TemplateEntrySeed {
  title: string;
  content?: string;
}

/**
 * Editable values carried by a template. Only the fields relevant to the
 * template's `kind` are read by the matching creation dialog.
 */
export interface TemplateDefinition {
  title: string;
  description: string;
  tags: string[];
  /** Project templates. */
  objectives?: string[];
  status?: ProjectStatus;
  durationDays?: number;
  /** Notebook and protocol templates. */
  entries?: TemplateEntrySeed[];
  /** Experiment templates. */
  parameters?: ParameterEntry[];
}

export interface ResearchTemplate {
  id: string;
  workspaceId?: string;
  kind: TemplateKind;
  name: string;
  description: string;
  /** System templates ship with the demo and cannot be edited or deleted. */
  system: boolean;
  accent: "teal" | "indigo" | "amber" | "rose" | "sky";
  definition: TemplateDefinition;
  createdBy?: string;
  createdAt: ISODateString;
  updatedAt: ISODateString;
}

export interface ResearchDatabase {
  version: number;
  user: UserProfile;
  workspace: Workspace;
  preferences: AppPreferences;
  projects: Project[];
  tasks: Task[];
  milestones: Milestone[];
  notebooks: Notebook[];
  papers: Paper[];
  files: ResearchFile[];
  folders: Folder[];
  activity: ActivityEvent[];
  researchLog: ResearchLogEntry[];
  notifications: AppNotification[];
  analytics: AnalyticsPoint[];
  /** Phase 2 persisted graph records (experiments, runs, hypotheses, links). */
  graphNodes: GraphNode[];
  graphEdges: GraphEdge[];
  /** Mock citation relationships between library papers. */
  citations: CitationLink[];
  /** Phase 3 scientific reasoning collections. */
  experiments: Experiment[];
  experimentRuns: ExperimentRun[];
  hypotheses: Hypothesis[];
  evidence: HypothesisEvidence[];
  decisions: ResearchDecision[];
  snapshots: ResearchSnapshot[];
  versions: ArtifactVersion[];
  /** Phase 4 collaboration and trust collections. */
  shares: Share[];
  shareLinks: ShareLink[];
  shareInvitations: ShareInvitation[];
  reviews: ReviewRequest[];
  comments: Comment[];
  integrations: IntegrationConnection[];
  apiKeys: DemoApiKey[];
  webhooks: WebhookConfig[];
  importJobs: ImportJob[];
  trash: TrashItem[];
  members: WorkspaceMember[];
  memberInvitations: MemberInvitation[];
  /** Phase 5 reusable project, notebook, protocol, and experiment templates. */
  templates: ResearchTemplate[];
  /** Phase 6 integration sync jobs and provider-native records. */
  integrationSyncJobs: IntegrationSyncJob[];
  integrationExternalRecords: IntegrationExternalRecord[];
  /** Phase 6 export history, backup manifests, and simulated webhook deliveries. */
  exportJobs: ExportJob[];
  backupManifests: BackupManifest[];
  webhookDeliveries: WebhookDelivery[];
}

export interface ProjectSummary {
  project: Project;
  taskCount: number;
  completedTaskCount: number;
  notebookCount: number;
  paperCount: number;
  fileCount: number;
  nextMilestone: Milestone | null;
}

export interface DashboardStats {
  activeProjects: number;
  completedProjects: number;
  pendingTasks: number;
  documents: number;
  notebookEntries: number;
  libraryPapers: number;
  overdueTasks: number;
  storageUsed: number;
}
