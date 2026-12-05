import type { IntegrationAdapter, IntegrationDefinition, SyncInput } from "../types";
import type { AdapterContext, SyncPreview, ValidationResult } from "../types";
import {
  buildPreview,
  simulatedSyncNotice,
  type DemoRawItem,
} from "./base-adapter";

export const orcidDefinition: IntegrationDefinition = {
  id: "orcid",
  name: "ORCID",
  mark: "iD",
  description:
    "Display a researcher identity and publication record from an ORCID iD.",
  dataAccess: "Public profile, employment, education, and works metadata.",
  scopes: ["profile:read", "works:read"],
  category: "identity",
  capabilities: ["import", "identity", "sync_preview"],
  demoAccount: "0000-0002-1825-0097 (demo profile)",
  demoNote:
    "Bundled demo researcher profile with employment, education, and works. No ORCID API is contacted.",
  configFields: [
    {
      key: "orcidId",
      label: "ORCID iD",
      placeholder: "0000-0000-0000-0000",
      help: "Formatted as four groups of four characters, ending in a digit or X.",
      required: true,
    },
  ],
};

const ORCID_PATTERN = /^\d{4}-\d{4}-\d{4}-\d{3}[\dX]$/;

export function isValidOrcid(value: string): boolean {
  return ORCID_PATTERN.test(value.trim().toUpperCase());
}

const demoRecords: DemoRawItem[] = [
  {
    externalId: "ORCID-EMPLOYMENT-1",
    title: "Principal Investigator, Northlight Institute",
    kind: "employment",
    metadata: {
      provider: "ORCID (demo)",
      organisation: "Northlight Institute",
      role: "Principal Investigator",
      startYear: 2021,
      endYear: null,
    },
  },
  {
    externalId: "ORCID-EDUCATION-1",
    title: "PhD, Cognitive Neuroscience",
    kind: "education",
    metadata: {
      provider: "ORCID (demo)",
      organisation: "University of Edinburgh",
      role: "Doctor of Philosophy",
      startYear: 2015,
      endYear: 2019,
    },
  },
  {
    externalId: "ORCID-WORK-1",
    title: "Theta-gamma coupling in working memory",
    kind: "work",
    metadata: {
      provider: "ORCID (demo)",
      title: "Theta-gamma coupling in working memory",
      year: 2026,
      journal: "Journal of Cognitive Neuroscience",
      doi: "10.1162/jocn.2026.0001",
      externalId: "doi:10.1162/jocn.2026.0001",
    },
    sourceUrl: "https://doi.org/10.1162/jocn.2026.0001",
  },
  {
    externalId: "ORCID-WORK-2",
    title: "Oscillatory mechanisms of visual working memory",
    kind: "work",
    metadata: {
      provider: "ORCID (demo)",
      title: "Oscillatory mechanisms of visual working memory",
      year: 2024,
      journal: "Trends in Cognitive Sciences",
      doi: "10.1016/j.tics.2024.01.004",
      externalId: "doi:10.1016/j.tics.2024.01.004",
    },
    sourceUrl: "https://doi.org/10.1016/j.tics.2024.01.004",
  },
];

const employment = demoRecords.filter((item) => item.kind === "employment");
const education = demoRecords.filter((item) => item.kind === "education");
const works = demoRecords.filter((item) => item.kind === "work");

export function orcidPreview(
  input: SyncInput,
  context: AdapterContext,
): SyncPreview {
  void input;
  void context;
  const profile: DemoRawItem = {
    externalId: "ORCID-PROFILE-0000-0002-1825-0097",
    title: "Maya Chen — researcher profile",
    kind: "profile",
    metadata: {
      provider: "ORCID (demo)",
      orcidId: "0000-0002-1825-0097",
      name: "Maya Chen",
      institution: "Northlight Institute",
      field: "Cognitive Neuroscience",
      employmentCount: employment.length,
      educationCount: education.length,
      workCount: works.length,
    },
  };
  return buildPreview({
    providerId: "orcid",
    kind: "profile",
    label: "Demo ORCID profile",
    collections: ["Employment", "Education", "Works"],
    raw: [profile, ...demoRecords],
    context,
    checkDuplicates: false,
    warnings: [
      simulatedSyncNotice,
      "ORCID identifiers are external identifiers. Matching names alone never merges researchers.",
    ],
  });
}

export const orcidAdapter: IntegrationAdapter = {
  id: "orcid",
  definition: orcidDefinition,
  capabilities: ["import", "identity", "sync_preview"],
  validateConfig(config): ValidationResult {
    const value = (config.orcidId ?? "").trim();
    if (!value) {
      return {
        ok: false,
        issues: [{ field: "orcidId", message: "ORCID iD is required." }],
      };
    }
    if (!isValidOrcid(value)) {
      return {
        ok: false,
        issues: [
          {
            field: "orcidId",
            message: "Use the ORCID format 0000-0000-0000-0000 (last character may be X).",
          },
        ],
      };
    }
    return { ok: true, issues: [] };
  },
  previewSync(input, context) {
    return orcidPreview(input, context);
  },
};
