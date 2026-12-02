import { subDays } from "date-fns";
import type { ResearchTemplate } from "@/types";

const iso = (date: Date) => date.toISOString();
const daysAgo = (days: number) => iso(subDays(new Date(), days));

/**
 * System templates ship with the demo workspace. They are read-only and are
 * seeded idempotently by the v6 migration; user templates live beside them.
 */
const templates: ResearchTemplate[] = [
  {
    id: "tpl_sys_replication",
    workspaceId: "ws_northlight",
    kind: "project",
    name: "Replication study",
    description:
      "A focused project scaffold for reproducing a published finding with a pre-specified analysis plan.",
    system: true,
    accent: "teal",
    definition: {
      title: "Replication of [finding]",
      description:
        "Reproduce the target finding in an independent sample using a pre-registered analysis plan, then report whether the effect replicates and where it diverges.",
      objectives: [
        "State the original effect and the replication criterion before data collection.",
        "Collect or identify an independent sample with comparable measures.",
        "Run the pre-specified analysis and report effect sizes with uncertainty.",
      ],
      status: "planning",
      durationDays: 90,
      tags: ["Replication", "Pre-registration"],
    },
    createdBy: "user_maya",
    createdAt: daysAgo(150),
    updatedAt: daysAgo(150),
  },
  {
    id: "tpl_sys_pilot",
    workspaceId: "ws_northlight",
    kind: "project",
    name: "Exploratory pilot",
    description:
      "A short, low-commitment project for testing feasibility before a full study.",
    system: true,
    accent: "amber",
    definition: {
      title: "Pilot — [question]",
      description:
        "Test feasibility, recruitment, and measurement quality on a small sample. Success means a clear go/no-go decision for the full study.",
      objectives: [
        "Define the smallest sample that answers the feasibility question.",
        "Identify the riskiest assumption and design a check for it.",
        "Record a go/no-go decision with the evidence behind it.",
      ],
      status: "planning",
      durationDays: 30,
      tags: ["Pilot", "Feasibility"],
    },
    createdBy: "user_maya",
    createdAt: daysAgo(140),
    updatedAt: daysAgo(140),
  },
  {
    id: "tpl_sys_review",
    workspaceId: "ws_northlight",
    kind: "project",
    name: "Systematic review",
    description:
      "A project structure for screening literature, extracting evidence, and writing a review.",
    system: true,
    accent: "indigo",
    definition: {
      title: "Systematic review — [topic]",
      description:
        "Answer a focused review question with a reproducible search, explicit inclusion criteria, and a transparent evidence table.",
      objectives: [
        "Register the review question and inclusion criteria.",
        "Run and document the search strategy with dates and databases.",
        "Extract evidence into a shared table and assess risk of bias.",
      ],
      status: "planning",
      durationDays: 120,
      tags: ["Review", "Evidence"],
    },
    createdBy: "user_maya",
    createdAt: daysAgo(130),
    updatedAt: daysAgo(130),
  },
  {
    id: "tpl_sys_lab_meeting",
    workspaceId: "ws_northlight",
    kind: "notebook",
    name: "Lab meeting notes",
    description:
      "A recurring notebook with sections for agenda, decisions, and action items.",
    system: true,
    accent: "sky",
    definition: {
      title: "Lab meeting — [date]",
      description:
        "Notes from the weekly lab meeting, including decisions and owners for follow-up.",
      tags: ["Meeting", "Operations"],
      entries: [
        { title: "Agenda", content: "" },
        { title: "Decisions", content: "" },
        { title: "Action items", content: "" },
      ],
    },
    createdBy: "user_maya",
    createdAt: daysAgo(120),
    updatedAt: daysAgo(120),
  },
  {
    id: "tpl_sys_reading_log",
    workspaceId: "ws_northlight",
    kind: "notebook",
    name: "Literature reading log",
    description:
      "Capture a citation, the core claim, methods, and open questions for each paper.",
    system: true,
    accent: "indigo",
    definition: {
      title: "Reading log — [paper]",
      description:
        "A structured note for one paper, written so a collaborator can follow the argument without reading it first.",
      tags: ["Literature", "Reading"],
      entries: [
        { title: "Citation and context", content: "" },
        { title: "Core claim and evidence", content: "" },
        { title: "Methods notes", content: "" },
        { title: "Open questions", content: "" },
      ],
    },
    createdBy: "user_maya",
    createdAt: daysAgo(118),
    updatedAt: daysAgo(118),
  },
  {
    id: "tpl_sys_analysis_log",
    workspaceId: "ws_northlight",
    kind: "notebook",
    name: "Analysis log",
    description:
      "A reproducible trail from question to data version, steps, results, and next action.",
    system: true,
    accent: "teal",
    definition: {
      title: "Analysis log — [question]",
      description:
        "Document what was asked, which data and code were used, what was found, and what happens next.",
      tags: ["Analysis", "Reproducibility"],
      entries: [
        { title: "Question", content: "" },
        { title: "Data and code versions", content: "" },
        { title: "Steps", content: "" },
        { title: "Results", content: "" },
        { title: "Next action", content: "" },
      ],
    },
    createdBy: "user_maya",
    createdAt: daysAgo(110),
    updatedAt: daysAgo(110),
  },
  {
    id: "tpl_sys_eeg_preprocess",
    workspaceId: "ws_northlight",
    kind: "protocol",
    name: "EEG preprocessing protocol",
    description:
      "A versioned protocol for filtering, artifact rejection, ICA, and quality thresholds.",
    system: true,
    accent: "indigo",
    definition: {
      title: "EEG preprocessing protocol",
      description:
        "Step-by-step preprocessing with explicit parameters, quality thresholds, and sign-off criteria.",
      tags: ["EEG", "Protocol", "Preprocessing"],
      entries: [
        { title: "Scope and inputs", content: "" },
        { title: "Equipment and software", content: "" },
        { title: "Step-by-step procedure", content: "" },
        { title: "Quality-control thresholds", content: "" },
        { title: "Sign-off", content: "" },
      ],
    },
    createdBy: "user_maya",
    createdAt: daysAgo(100),
    updatedAt: daysAgo(100),
  },
  {
    id: "tpl_sys_synthesis",
    workspaceId: "ws_northlight",
    kind: "protocol",
    name: "Wet-lab synthesis protocol",
    description:
      "Safety, materials, procedure, characterization, and waste handling for a synthesis run.",
    system: true,
    accent: "amber",
    definition: {
      title: "Synthesis protocol — [material]",
      description:
        "A complete bench protocol with safety notes and characterization checkpoints.",
      tags: ["Wet lab", "Protocol", "Synthesis"],
      entries: [
        { title: "Safety and hazards", content: "" },
        { title: "Materials and equipment", content: "" },
        { title: "Procedure", content: "" },
        { title: "Characterization", content: "" },
        { title: "Waste handling", content: "" },
      ],
    },
    createdBy: "user_maya",
    createdAt: daysAgo(96),
    updatedAt: daysAgo(96),
  },
  {
    id: "tpl_sys_survey",
    workspaceId: "ws_northlight",
    kind: "protocol",
    name: "Survey data collection protocol",
    description:
      "Sampling, consent, instrument administration, field logging, and quality checks.",
    system: true,
    accent: "sky",
    definition: {
      title: "Survey protocol — [population]",
      description:
        "A field-ready protocol for recruiting participants and collecting survey data consistently.",
      tags: ["Survey", "Protocol", "Fieldwork"],
      entries: [
        { title: "Sampling plan", content: "" },
        { title: "Consent script", content: "" },
        { title: "Instrument and administration", content: "" },
        { title: "Field log", content: "" },
        { title: "Quality checks", content: "" },
      ],
    },
    createdBy: "user_maya",
    createdAt: daysAgo(90),
    updatedAt: daysAgo(90),
  },
  {
    id: "tpl_sys_parameter_sweep",
    workspaceId: "ws_northlight",
    kind: "experiment",
    name: "Parameter sweep",
    description:
      "An experiment scaffold for varying one factor across levels with a fixed readout.",
    system: true,
    accent: "teal",
    definition: {
      title: "Parameter sweep — [factor]",
      description:
        "Vary one factor across a small set of levels while holding the readout and stopping rule fixed.",
      tags: ["Experiment", "Sweep"],
      parameters: [
        { id: "tpl_param_factor", key: "factor", value: "primary factor" },
        { id: "tpl_param_levels", key: "levels", value: "low / medium / high" },
        { id: "tpl_param_replicates", key: "replicates", value: "3" },
        { id: "tpl_param_metric", key: "primary_metric", value: "define before running" },
        { id: "tpl_param_stopping", key: "stopping_rule", value: "fixed sample, no peeking" },
      ],
    },
    createdBy: "user_maya",
    createdAt: daysAgo(84),
    updatedAt: daysAgo(84),
  },
  {
    id: "tpl_sys_baseline",
    workspaceId: "ws_northlight",
    kind: "experiment",
    name: "Baseline replication run",
    description:
      "Re-run a known condition before changing anything, so later comparisons have a reference.",
    system: true,
    accent: "indigo",
    definition: {
      title: "Baseline replication — [condition]",
      description:
        "Establish a reference result under the current pipeline before introducing a change.",
      tags: ["Experiment", "Baseline"],
      parameters: [
        { id: "tpl_param_reference", key: "reference_condition", value: "current pipeline" },
        { id: "tpl_param_sample", key: "sample_size", value: "match original" },
        { id: "tpl_param_seed", key: "randomization_seed", value: "record exactly" },
        { id: "tpl_param_criterion", key: "success_criterion", value: "within 5% of reference" },
      ],
    },
    createdBy: "user_maya",
    createdAt: daysAgo(80),
    updatedAt: daysAgo(80),
  },
];

export function createSeedTemplates(): ResearchTemplate[] {
  return structuredClone(templates);
}
