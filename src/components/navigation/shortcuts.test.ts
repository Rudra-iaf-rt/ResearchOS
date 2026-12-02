import { describe, expect, it } from "vitest";
import {
  availableCommands,
  commandDescriptors,
  duplicateCommandIds,
  type CommandDescriptor,
} from "./command-palette-commands";
import {
  goToRoutes,
  isEditableTarget,
  isShortcutHelpKey,
  shortcutGroups,
} from "./shortcuts";

describe("keyboard shortcut catalogue", () => {
  it("groups only real shortcuts with unique ids", () => {
    const ids = shortcutGroups.flatMap((group) =>
      group.items.map((item) => item.id),
    );
    expect(new Set(ids).size).toBe(ids.length);
    expect(shortcutGroups.map((group) => group.id)).toEqual([
      "navigation",
      "create",
      "editing",
      "graphs",
    ]);
    shortcutGroups.forEach((group) => {
      expect(group.items.length).toBeGreaterThan(0);
      group.items.forEach((item) => {
        expect(item.keys.length).toBeGreaterThan(0);
        expect(item.label.length).toBeGreaterThan(0);
      });
    });
  });

  it("recognises text-entry targets so shortcuts do not fire while typing", () => {
    const input = document.createElement("input");
    const textarea = document.createElement("textarea");
    const select = document.createElement("select");
    const editable = document.createElement("div");
    editable.setAttribute("contenteditable", "true");
    const plain = document.createElement("div");

    expect(isEditableTarget(input)).toBe(true);
    expect(isEditableTarget(textarea)).toBe(true);
    expect(isEditableTarget(select)).toBe(true);
    expect(isEditableTarget(editable)).toBe(true);
    expect(isEditableTarget(plain)).toBe(false);
    expect(isEditableTarget(null)).toBe(false);
  });

  it("only treats an unmodified question mark as the help key", () => {
    expect(isShortcutHelpKey(new KeyboardEvent("keydown", { key: "?" }))).toBe(true);
    expect(
      isShortcutHelpKey(new KeyboardEvent("keydown", { key: "?", ctrlKey: true })),
    ).toBe(false);
    expect(isShortcutHelpKey(new KeyboardEvent("keydown", { key: "x" }))).toBe(false);
  });

  it("maps every g-prefix shortcut to an in-app route", () => {
    expect(goToRoutes).toEqual({
      d: "/app",
      p: "/app/projects",
      n: "/app/notebooks",
      l: "/app/log",
      i: "/app/insights",
      t: "/app/templates",
    });
    Object.values(goToRoutes).forEach((href) => {
      expect(href.startsWith("/app")).toBe(true);
    });
  });
});

describe("command palette catalogue", () => {
  it("has no duplicate command ids", () => {
    expect(duplicateCommandIds()).toEqual([]);
    expect(new Set(commandDescriptors.map((item) => item.id)).size).toBe(
      commandDescriptors.length,
    );
  });

  it("includes the Phase 5 navigation and workspace commands", () => {
    const byId = new Map(commandDescriptors.map((item) => [item.id, item]));
    expect(byId.get("nav-insights")?.action).toEqual({
      type: "navigate",
      href: "/app/insights",
    });
    expect(byId.get("nav-templates")?.action).toEqual({
      type: "navigate",
      href: "/app/templates",
    });
    expect(byId.get("nav-research-log")?.action).toEqual({
      type: "navigate",
      href: "/app/log",
    });
    expect(byId.get("nav-feed")?.action).toEqual({
      type: "navigate",
      href: "/app/feed",
    });
    expect(byId.get("nav-knowledge")?.action).toEqual({
      type: "navigate",
      href: "/app/knowledge",
    });
    expect(byId.get("create-snapshot")?.action).toEqual({
      type: "create",
      kind: "snapshot",
    });
    expect(byId.get("show-shortcuts")?.action).toEqual({ type: "shortcuts" });
    expect(byId.get("toggle-theme")?.action).toEqual({ type: "theme" });
  });

  it("points every navigation command at an in-app route", () => {
    commandDescriptors
      .filter((item) => item.action.type === "navigate")
      .forEach((item) => {
        if (item.action.type !== "navigate") return;
        expect(item.action.href.startsWith("/app")).toBe(true);
      });
  });

  it("filters create actions by permission", () => {
    const viewer = availableCommands(() => false);
    expect(viewer.some((item) => item.action.type === "create")).toBe(false);
    expect(viewer.some((item) => item.id === "nav-insights")).toBe(true);
    expect(viewer.some((item) => item.id === "show-shortcuts")).toBe(true);

    const editor = availableCommands((permission) => permission === "artifact:write");
    expect(editor.some((item) => item.id === "new-project")).toBe(true);
    expect(editor.some((item) => item.id === "new-notebook")).toBe(true);
    expect(editor.some((item) => item.id === "log-activity")).toBe(false);

    const writer = availableCommands(
      (permission) => permission === "artifact:write" || permission === "log:write",
    );
    expect(writer.some((item) => item.id === "log-activity")).toBe(true);
  });

  it("detects duplicate ids when given a broken catalogue", () => {
    const descriptor: CommandDescriptor = {
      id: "duplicate",
      label: "One",
      group: "Test",
      icon: "activity",
      action: { type: "navigate", href: "/app" },
    };
    expect(duplicateCommandIds([descriptor, { ...descriptor, label: "Two" }])).toEqual([
      "duplicate",
    ]);
  });
});
