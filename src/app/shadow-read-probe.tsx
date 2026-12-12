import { useEffect } from "react";
import { startShadowReadWindow } from "@/services/shadow";

/**
 * WP-11 shadow probe.
 *
 * Inert unless `VITE_SHADOW_READ` is enabled with a server URL and workspace.
 * It never renders UI and never blocks local reads; a failed shadow window is
 * logged and the app continues on local data.
 */
export function ShadowReadProbe() {
  useEffect(() => {
    const window = startShadowReadWindow();
    if (!window) return;
    void window.catch((error: unknown) => {
      console.warn("[shadow] window failed", error);
    });
  }, []);

  return null;
}
