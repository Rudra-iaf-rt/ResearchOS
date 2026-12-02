import { useEffect, useRef } from "react";
import { Keyboard } from "lucide-react";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { shortcutGroups } from "./shortcuts";

export function ShortcutsSheet({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const restoreRef = useRef<HTMLElement | null>(null);

  // Remember the element that opened the guide and return focus when it closes.
  useEffect(() => {
    if (open) {
      restoreRef.current =
        document.activeElement instanceof HTMLElement
          ? document.activeElement
          : null;
      return;
    }
    const target = restoreRef.current;
    restoreRef.current = null;
    if (target && document.contains(target)) {
      target.focus();
    }
  }, [open]);

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent
        side="right"
        className="w-full overflow-y-auto sm:max-w-md"
        aria-describedby="shortcuts-description"
      >
        <SheetHeader>
          <SheetTitle className="flex items-center gap-2">
            <Keyboard className="size-4 text-teal-600 dark:text-teal-300" aria-hidden="true" />
            Keyboard shortcuts
          </SheetTitle>
          <SheetDescription id="shortcuts-description">
            Every shortcut listed here works in this workspace. Press Escape to close.
          </SheetDescription>
        </SheetHeader>

        <div className="space-y-5 px-6 pb-6">
          {shortcutGroups.map((group) => (
            <section key={group.id} aria-labelledby={`shortcut-group-${group.id}`}>
              <h3
                id={`shortcut-group-${group.id}`}
                className="mb-2 text-[10.5px] font-semibold uppercase tracking-[0.09em] text-muted-foreground"
              >
                {group.title}
              </h3>
              <ul className="divide-y divide-border/60 rounded-lg border border-border">
                {group.items.map((item) => (
                  <li
                    key={item.id}
                    className="flex items-center justify-between gap-3 px-3 py-2"
                  >
                    <span className="min-w-0">
                      <span className="block text-[12px] font-medium leading-snug">
                        {item.label}
                      </span>
                      {item.note && (
                        <span className="mt-0.5 block text-[10.5px] text-muted-foreground">
                          {item.note}
                        </span>
                      )}
                    </span>
                    <span className="flex shrink-0 items-center gap-1">
                      {item.keys.map((key, index) =>
                        key === "then" ? (
                          <span
                            key={`then-${index}`}
                            className="px-0.5 text-[10px] text-muted-foreground"
                          >
                            then
                          </span>
                        ) : (
                          <kbd
                            key={`${key}-${index}`}
                            className="inline-flex h-5 min-w-5 items-center justify-center rounded border border-border bg-muted px-1.5 font-sans text-[10.5px] font-medium text-foreground shadow-[0_1px_0_hsl(var(--border))]"
                          >
                            {key}
                          </kbd>
                        ),
                      )}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
      </SheetContent>
    </Sheet>
  );
}
