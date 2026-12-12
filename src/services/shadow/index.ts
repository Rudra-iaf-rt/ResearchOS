export {
  SHADOW_FLAG_NAME,
  DEFAULT_SHADOW_RUNTIME_BUDGET_MS,
  readShadowConfig,
} from "./config";
export {
  createShadowClient,
  ShadowHttpError,
  type ShadowClientOptions,
} from "./client";
export { SHADOW_READ_PATHS, shadowPathFor } from "./paths";
export { compareCollection, recordKey } from "./compare";
export {
  canonicalizeRecord,
  canonicalizeValue,
  collectFieldDifferences,
  isIdentityKey,
  parseDateLike,
  recordsEquivalent,
  stableStringify,
  valuesEqual,
} from "./canonical";
export {
  DEFAULT_SHADOW_BUDGET_MS,
  DEFAULT_SHADOW_ITERATIONS,
  rowsForCollection,
  runShadowComparison,
} from "./runner";
export {
  resetShadowReadWindowForTests,
  startShadowReadWindow,
} from "./start";
export type {
  ShadowCollectionReport,
  ShadowFieldDifference,
  ShadowJson,
  ShadowListPage,
  ShadowLogger,
  ShadowReadClient,
  ShadowReadPath,
  ShadowReport,
  ShadowRequestStats,
  ShadowRow,
  ShadowRunOptions,
  ShadowRuntimeConfig,
  ShadowSummary,
  ShadowWindow,
} from "./types";
