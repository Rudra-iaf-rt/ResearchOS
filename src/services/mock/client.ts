import type { ResearchDatabase } from "@/types";
import { loadDatabase, saveDatabase } from "./storage";

/**
 * Local demo transport.
 *
 * Every write goes through this module so the rest of the app never talks
 * to localStorage directly. Feature services should depend on
 * `@/services/transport` (or `@/services/domain/events` for event helpers),
 * not on this module. The `readDb`/`mutateDb` exports remain as the local
 * adapter implementation used by the transport.
 */

const LATENCY_MS = import.meta.env.MODE === "test" ? 0 : 90;

export function wait(ms = LATENCY_MS) {
  return new Promise<void>((resolve) => {
    window.setTimeout(resolve, ms);
  });
}

export async function readDb<T>(selector: (db: ResearchDatabase) => T): Promise<T> {
  await wait();
  return selector(loadDatabase());
}

export async function mutateDb<T>(
  updater: (db: ResearchDatabase) => T,
): Promise<T> {
  await wait();
  const db = loadDatabase();
  const result = updater(db);
  saveDatabase(db);
  return result;
}

/** Domain event helpers live in a persistence-free module. */
export {
  currentPerson,
  logActivity,
  pushNotification,
} from "@/services/domain/events";
