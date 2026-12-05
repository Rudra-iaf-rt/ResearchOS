import { Suspense, useEffect, useRef } from "react";
import { Outlet, useLocation, useNavigate } from "react-router-dom";
import { motion } from "framer-motion";
import { Sidebar, SidebarContent } from "./sidebar";
import { Header } from "./header";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { RouteFallback } from "@/components/shared/route-fallback";
import { useCreateDialogs } from "@/components/navigation/create-dialogs-provider";
import { ShortcutsSheet } from "@/components/navigation/shortcuts-sheet";
import {
  goToRoutes,
  isEditableTarget,
  isShortcutHelpKey,
} from "@/components/navigation/shortcuts";
import { useUiStore } from "@/store/ui-store";
import { useAppReducedMotion } from "@/lib/use-reduced-motion";

export function AppShell() {
  const location = useLocation();
  const navigate = useNavigate();
  const collapsed = useUiStore((state) => state.sidebarCollapsed);
  const mobileNavOpen = useUiStore((state) => state.mobileNavOpen);
  const setMobileNavOpen = useUiStore((state) => state.setMobileNavOpen);
  const commandOpen = useUiStore((state) => state.commandOpen);
  const setCommandOpen = useUiStore((state) => state.setCommandOpen);
  const shortcutsOpen = useUiStore((state) => state.shortcutsOpen);
  const setShortcutsOpen = useUiStore((state) => state.setShortcutsOpen);
  const { openCreate } = useCreateDialogs();
  const reduceMotion = useAppReducedMotion();
  const goPrefixRef = useRef(false);
  const goTimerRef = useRef<number | null>(null);

  useEffect(() => {
    setMobileNavOpen(false);
  }, [location.pathname, setMobileNavOpen]);

  useEffect(() => {
    const clearGoPrefix = () => {
      goPrefixRef.current = false;
      if (goTimerRef.current !== null) {
        window.clearTimeout(goTimerRef.current);
        goTimerRef.current = null;
      }
    };

    const handler = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        clearGoPrefix();
        setCommandOpen(!commandOpen);
        return;
      }

      if (event.metaKey || event.ctrlKey || event.altKey) return;
      if (isEditableTarget(event.target)) return;

      const dialogOpen = Boolean(
        document.querySelector('[role="dialog"][data-state="open"]'),
      );

      if (isShortcutHelpKey(event)) {
        if (dialogOpen) return;
        event.preventDefault();
        clearGoPrefix();
        setShortcutsOpen(true);
        return;
      }

      if (dialogOpen) return;

      // `g` starts a two-key navigation sequence: g then d/p/n/l/i/t.
      if (event.key.toLowerCase() === "g") {
        event.preventDefault();
        goPrefixRef.current = true;
        if (goTimerRef.current !== null) window.clearTimeout(goTimerRef.current);
        goTimerRef.current = window.setTimeout(() => {
          goPrefixRef.current = false;
          goTimerRef.current = null;
        }, 1400);
        return;
      }

      if (goPrefixRef.current) {
        const route = goToRoutes[event.key.toLowerCase()];
        clearGoPrefix();
        if (route) {
          event.preventDefault();
          navigate(route);
        }
        return;
      }

      // Quick capture.
      if (event.key.toLowerCase() !== "c") return;
      event.preventDefault();
      openCreate("log");
    };
    window.addEventListener("keydown", handler);
    return () => {
      window.removeEventListener("keydown", handler);
      clearGoPrefix();
    };
  }, [commandOpen, setCommandOpen, setShortcutsOpen, openCreate, navigate]);

  return (
    <div className="min-h-screen bg-background">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-[100] focus:rounded-md focus:bg-background focus:px-4 focus:py-2 focus:text-sm focus:font-medium focus:text-foreground focus:shadow-lg focus:outline-none focus:ring-2 focus:ring-ring"
      >
        Skip to main content
      </a>
      <Sidebar />

      <ShortcutsSheet open={shortcutsOpen} onOpenChange={setShortcutsOpen} />

      <Sheet open={mobileNavOpen} onOpenChange={setMobileNavOpen}>
        <SheetContent
          side="left"
          hideClose
          className="w-[280px] border-r-0 bg-sidebar p-0 text-sidebar-foreground"
        >
          <SheetTitle className="sr-only">Workspace navigation</SheetTitle>
          <SidebarContent
            mobile
            onNavigate={() => setMobileNavOpen(false)}
          />
        </SheetContent>
      </Sheet>

      <div
        className="flex min-h-screen flex-col transition-[padding] duration-200 ease-out"
        style={
          {
            "--sidebar-width": collapsed ? "76px" : "260px",
          } as React.CSSProperties
        }
      >
        <div className="flex min-h-screen flex-col lg:pl-[var(--sidebar-width)]">
          <Header />
          <main id="main" tabIndex={-1} className="flex-1 focus:outline-none">
            <motion.div
              key={location.pathname}
              initial={reduceMotion ? false : { opacity: 0, y: 6 }}
              animate={{ opacity: 1, y: 0 }}
              transition={
                reduceMotion
                  ? { duration: 0 }
                  : { duration: 0.22, ease: [0.22, 1, 0.36, 1] }
              }
              className="mx-auto w-full max-w-[1440px] px-4 py-6 sm:px-6 lg:px-8 lg:py-8"
            >
              <Suspense fallback={<RouteFallback />}>
                <Outlet />
              </Suspense>
            </motion.div>
          </main>
        </div>
      </div>
    </div>
  );
}
