export interface ShortcutItem {
  id: string;
  label: string;
  /** Keys shown as separate keycaps. Use "then" to imply a sequence. */
  keys: string[];
  /** Optional clarification, e.g. where the shortcut applies. */
  note?: string;
}

export interface ShortcutGroup {
  id: "navigation" | "create" | "editing" | "graphs";
  title: string;
  items: ShortcutItem[];
}

export const shortcutGroups: ShortcutGroup[] = [
  {
    id: "navigation",
    title: "Navigation",
    items: [
      { id: "command", label: "Open command palette", keys: ["⌘", "K"], note: "Ctrl K on Windows" },
      { id: "dashboard", label: "Go to dashboard", keys: ["G", "then", "D"] },
      { id: "projects", label: "Go to projects", keys: ["G", "then", "P"] },
      { id: "notebooks", label: "Go to notebooks", keys: ["G", "then", "N"] },
      { id: "log", label: "Go to research log", keys: ["G", "then", "L"] },
      { id: "insights", label: "Go to insights", keys: ["G", "then", "I"] },
      { id: "templates", label: "Go to templates", keys: ["G", "then", "T"] },
    ],
  },
  {
    id: "create",
    title: "Create",
    items: [
      { id: "quick-capture", label: "Log research activity", keys: ["C"] },
      { id: "palette-create", label: "Create anything from the palette", keys: ["⌘", "K"], note: "Then choose a create action" },
    ],
  },
  {
    id: "editing",
    title: "Editing",
    items: [
      { id: "close", label: "Close a dialog, sheet, or menu", keys: ["Esc"] },
      { id: "tag", label: "Commit a tag in a tag field", keys: ["Enter"] },
      { id: "help", label: "Show this shortcut guide", keys: ["?"] },
    ],
  },
  {
    id: "graphs",
    title: "Graphs",
    items: [
      { id: "zoom-in", label: "Zoom in", keys: ["+"] },
      { id: "zoom-out", label: "Zoom out", keys: ["−"] },
      { id: "fit", label: "Fit graph to view", keys: ["0"] },
    ],
  },
];

/** True when a keyboard event targets a text-entry or contenteditable element. */
export function isEditableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName.toLowerCase();
  const contentEditable =
    target.isContentEditable ||
    target.closest('[contenteditable="true"], [contenteditable=""]') !== null;
  return (
    tag === "input" ||
    tag === "textarea" ||
    tag === "select" ||
    contentEditable
  );
}

export function isShortcutHelpKey(event: KeyboardEvent): boolean {
  return (
    event.key === "?" &&
    !event.metaKey &&
    !event.ctrlKey &&
    !event.altKey
  );
}

/** Route map for the `g` prefix navigation shortcuts. */
export const goToRoutes: Record<string, string> = {
  d: "/app",
  p: "/app/projects",
  n: "/app/notebooks",
  l: "/app/log",
  i: "/app/insights",
  t: "/app/templates",
};
