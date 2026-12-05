import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import {
  Activity,
  ArrowRight,
  Bell,
  BookPlus,
  Camera,
  CheckSquare,
  ClipboardCheck,
  CloudUpload,
  Database,
  Download,
  FileText,
  FlaskConical,
  FolderKanban,
  FolderOpen,
  Keyboard,
  KeyRound,
  LayoutTemplate,
  Library,
  Lightbulb,
  Loader2,
  Microscope,
  Moon,
  Network,
  NotebookPen,
  Plug,
  Rss,
  RotateCcw,
  Scale,
  Search,
  Settings,
  ShieldCheck,
  Sparkles,
  SquareCheckBig,
  Trash2,
  TrendingUp,
  Upload,
  Users,
  Webhook,
} from "lucide-react";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { useUiStore } from "@/store/ui-store";
import { usePermissions } from "@/services/identity/use-identity";
import { searchApi } from "@/features/search/api";
import { cn } from "@/lib/utils";
import type { SearchResultType } from "@/types/search";
import { useCreateDialogs, type CreateKind } from "./create-dialogs-provider";
import {
  availableCommands,
  type CommandDescriptor,
  type CommandIconName,
} from "./command-palette-commands";

interface CommandItem {
  id: string;
  label: string;
  sublabel?: string;
  group: string;
  icon: typeof Search;
  keywords?: string;
  action: () => void;
}

const typeIcons: Record<SearchResultType, typeof Search> = {
  project: FolderKanban,
  task: CheckSquare,
  notebook: NotebookPen,
  paper: Library,
  file: FileText,
};

const commandIcons: Record<CommandIconName, typeof Search> = {
  activity: Activity,
  bell: Bell,
  "book-plus": BookPlus,
  camera: Camera,
  "check-square": CheckSquare,
  clipboard: ClipboardCheck,
  "cloud-upload": CloudUpload,
  database: Database,
  download: Download,
  file: FileText,
  flask: FlaskConical,
  folder: FolderKanban,
  "folder-open": FolderOpen,
  keyboard: Keyboard,
  key: KeyRound,
  "layout-template": LayoutTemplate,
  library: Library,
  lightbulb: Lightbulb,
  microscope: Microscope,
  moon: Moon,
  network: Network,
  notebook: NotebookPen,
  plug: Plug,
  "rotate-ccw": RotateCcw,
  rss: Rss,
  scale: Scale,
  settings: Settings,
  sparkles: Sparkles,
  "square-check": SquareCheckBig,
  trash: Trash2,
  "trending-up": TrendingUp,
  upload: Upload,
  users: Users,
  webhook: Webhook,
};

export function CommandPalette() {
  const open = useUiStore((state) => state.commandOpen);
  const setOpen = useUiStore((state) => state.setCommandOpen);
  const setShortcutsOpen = useUiStore((state) => state.setShortcutsOpen);
  const theme = useUiStore((state) => state.theme);
  const setTheme = useUiStore((state) => state.setTheme);
  const navigate = useNavigate();
  const { openCreate } = useCreateDialogs();
  const { can } = usePermissions();
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const listRef = useRef<HTMLDivElement>(null);

  const { data, isFetching } = useQuery({
    queryKey: ["search", query.trim()],
    queryFn: () => searchApi.search(query.trim()),
    enabled: open && query.trim().length > 1,
  });

  useEffect(() => {
    if (open) {
      setQuery("");
      setActiveIndex(0);
    }
  }, [open]);

  const close = useCallback(() => setOpen(false), [setOpen]);

  const go = useCallback(
    (href: string) => {
      close();
      navigate(href);
    },
    [close, navigate],
  );

  const create = useCallback(
    (kind: CreateKind) => {
      close();
      window.setTimeout(() => openCreate(kind), 140);
    },
    [close, openCreate],
  );

  const runCommand = useCallback(
    (descriptor: CommandDescriptor) => {
      const action = descriptor.action;
      if (action.type === "navigate") {
        go(action.href);
      } else if (action.type === "create") {
        create(action.kind);
      } else if (action.type === "shortcuts") {
        close();
        window.setTimeout(() => setShortcutsOpen(true), 140);
      } else if (action.type === "theme") {
        setTheme(theme === "dark" ? "light" : "dark");
        close();
      }
    },
    [close, create, go, setShortcutsOpen, setTheme, theme],
  );

  const commands = useMemo<CommandItem[]>(() => {
    const base: CommandItem[] = availableCommands(can).map((descriptor) => ({
      id: descriptor.id,
      label: descriptor.label,
      sublabel: descriptor.sublabel,
      group: descriptor.group,
      icon: commandIcons[descriptor.icon],
      keywords: descriptor.keywords,
      action: () => runCommand(descriptor),
    }));

    if (data) {
      const searchItems: CommandItem[] = [
        ...data.projects.map((item) => ({
          id: `search-project-${item.id}`,
          label: item.title,
          sublabel: `Project · ${item.subtitle}`,
          group: "Projects",
          icon: typeIcons.project,
          action: () => go(item.href),
        })),
        ...data.notebooks.map((item) => ({
          id: `search-notebook-${item.id}`,
          label: item.title,
          sublabel: `Notebook · ${item.subtitle}`,
          group: "Notebooks",
          icon: typeIcons.notebook,
          action: () => go(item.href),
        })),
        ...data.papers.map((item) => ({
          id: `search-paper-${item.id}`,
          label: item.title,
          sublabel: `Paper · ${item.subtitle}`,
          group: "Research papers",
          icon: typeIcons.paper,
          action: () => go(item.href),
        })),
        ...data.files.map((item) => ({
          id: `search-file-${item.id}`,
          label: item.title,
          sublabel: `File · ${item.subtitle}`,
          group: "Files",
          icon: typeIcons.file,
          action: () => go(item.href),
        })),
        ...data.tasks.map((item) => ({
          id: `search-task-${item.id}`,
          label: item.title,
          sublabel: `Task · ${item.subtitle}`,
          group: "Tasks",
          icon: typeIcons.task,
          action: () => go(item.href),
        })),
      ];
      return [...searchItems, ...base];
    }

    return base;
  }, [data, can, go, runCommand]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return commands;
    if (data) return commands;
    return commands.filter(
      (item) =>
        item.label.toLowerCase().includes(q) ||
        item.sublabel?.toLowerCase().includes(q) ||
        item.keywords?.toLowerCase().includes(q),
    );
  }, [commands, query, data]);

  useEffect(() => {
    setActiveIndex(0);
  }, [query, open]);

  useEffect(() => {
    const node = listRef.current?.querySelector<HTMLElement>(
      `[data-command-index="${activeIndex}"]`,
    );
    node?.scrollIntoView?.({ block: "nearest" });
  }, [activeIndex]);

  const groups = filtered.reduce<{ name: string; items: CommandItem[] }[]>((acc, item) => {
    const group = acc.find((entry) => entry.name === item.group);
    if (group) group.items.push(item);
    else acc.push({ name: item.group, items: [item] });
    return acc;
  }, []);

  const flatItems = groups.flatMap((group) => group.items);

  useEffect(() => {
    setActiveIndex((index) =>
      flatItems.length === 0 ? 0 : Math.min(index, flatItems.length - 1),
    );
  }, [flatItems.length]);

  const showEmpty = query.trim().length > 1 && !isFetching && flatItems.length === 0;

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent
        hideClose
        className="top-[15%] max-w-2xl translate-y-0 gap-0 overflow-hidden p-0"
        aria-describedby={undefined}
        onKeyDown={(event) => {
          if (event.key === "ArrowDown") {
            event.preventDefault();
            setActiveIndex((index) => (index + 1) % Math.max(flatItems.length, 1));
          } else if (event.key === "ArrowUp") {
            event.preventDefault();
            setActiveIndex((index) =>
              (index - 1 + Math.max(flatItems.length, 1)) % Math.max(flatItems.length, 1),
            );
          } else if (event.key === "Enter") {
            event.preventDefault();
            flatItems[activeIndex]?.action();
          }
        }}
      >
        <DialogTitle className="sr-only">Search ResearchOS</DialogTitle>
        <div className="flex items-center gap-3 border-b border-border px-4">
          <Search className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
          <input
            autoFocus
            role="combobox"
            aria-expanded={open}
            aria-controls="command-palette-listbox"
            aria-activedescendant={
              flatItems[activeIndex]
                ? `command-option-${flatItems[activeIndex].id}`
                : undefined
            }
            aria-autocomplete="list"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Home" && flatItems.length > 0) {
                event.preventDefault();
                setActiveIndex(0);
              } else if (event.key === "End" && flatItems.length > 0) {
                event.preventDefault();
                setActiveIndex(flatItems.length - 1);
              }
            }}
            placeholder="Search projects, notebooks, papers, files…"
            aria-label="Search workspace"
            className="h-14 flex-1 bg-transparent text-[14px] outline-none placeholder:text-muted-foreground"
          />
          {isFetching && <Loader2 className="size-4 animate-spin text-muted-foreground" />}
          <kbd className="rounded border border-border bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
            Esc
          </kbd>
        </div>

        <div
          ref={listRef}
          id="command-palette-listbox"
          role="listbox"
          aria-label="Commands and search results"
          className="max-h-[min(460px,60vh)] overflow-y-auto p-2 scrollbar-thin"
        >
          {showEmpty ? (
            <div className="flex flex-col items-center justify-center px-6 py-14 text-center">
              <Search className="mb-3 size-6 text-muted-foreground/60" aria-hidden="true" />
              <p className="text-[13.5px] font-medium">No results for “{query}”</p>
              <p className="mt-1 max-w-xs text-[12px] text-muted-foreground">
                Try a project title, author name, notebook, or file. You can also create
                something new from the actions above.
              </p>
            </div>
          ) : (
            groups.map((group) => (
              <div key={group.name} role="group" aria-label={group.name} className="mb-1.5">
                <p
                  aria-hidden="true"
                  className="px-2.5 pb-1 pt-2 text-[10.5px] font-semibold uppercase tracking-[0.1em] text-muted-foreground"
                >
                  {group.name}
                </p>
                {group.items.map((item) => {
                  const index = flatItems.findIndex((entry) => entry.id === item.id);
                  const Icon = item.icon;
                  const isActive = index === activeIndex;
                  return (
                    <button
                      key={item.id}
                      id={`command-option-${item.id}`}
                      type="button"
                      role="option"
                      aria-selected={isActive}
                      tabIndex={-1}
                      data-command-index={index}
                      onMouseEnter={() => setActiveIndex(index)}
                      onClick={item.action}
                      className={cn(
                        "flex w-full items-center gap-3 rounded-lg px-2.5 py-2.5 text-left transition-colors",
                        isActive ? "bg-muted" : "hover:bg-muted/60",
                      )}
                    >
                      <span
                        aria-hidden="true"
                        className={cn(
                          "flex size-7 shrink-0 items-center justify-center rounded-md border border-border bg-card text-muted-foreground",
                          isActive && "border-teal-200 text-teal-700 dark:border-teal-500/30 dark:text-teal-300",
                        )}
                      >
                        <Icon className="size-3.5" />
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-[13px] font-medium">
                          {item.label}
                        </span>
                        {item.sublabel && (
                          <span className="block truncate text-[11.5px] text-muted-foreground">
                            {item.sublabel}
                          </span>
                        )}
                      </span>
                      <ArrowRight
                        aria-hidden="true"
                        className={cn(
                          "size-3.5 shrink-0 text-muted-foreground opacity-0 transition-opacity",
                          isActive && "opacity-100",
                        )}
                      />
                    </button>
                  );
                })}
              </div>
            ))
          )}
        </div>

        <div className="flex items-center justify-between border-t border-border bg-muted/30 px-4 py-2.5 text-[10.5px] text-muted-foreground">
          <div className="flex items-center gap-3">
            <span className="flex items-center gap-1">
              <kbd className="rounded border border-border bg-card px-1 py-0.5">↑</kbd>
              <kbd className="rounded border border-border bg-card px-1 py-0.5">↓</kbd>
              navigate
            </span>
            <span className="flex items-center gap-1">
              <kbd className="rounded border border-border bg-card px-1 py-0.5">↵</kbd>
              open
            </span>
          </div>
          <span className="flex items-center gap-1">
            <ShieldCheck className="size-3" /> Local demo
          </span>
        </div>
      </DialogContent>
    </Dialog>
  );
}
