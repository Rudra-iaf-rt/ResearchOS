#!/usr/bin/env node
/**
 * Dependency audit gate.
 *
 * Runs `npm audit --json` and fails when a vulnerability is reported that is
 * not recorded in `scripts/audit-baseline.json`, or when a known package's
 * severity increases. Known advisories are accepted explicitly at the Phase 8
 * WP-1 baseline; refreshing the baseline is a reviewed dependency decision,
 * not a way to make CI pass.
 */

import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");

const SEVERITY_RANK = { info: 0, low: 1, moderate: 2, high: 3, critical: 4 };

function readBaseline() {
  const path = join(root, "scripts", "audit-baseline.json");
  return JSON.parse(readFileSync(path, "utf8"));
}

function runAudit() {
  const npm = process.platform === "win32" ? "npm.cmd" : "npm";
  try {
    return execFileSync(npm, ["audit", "--json"], {
      cwd: root,
      encoding: "utf8",
      shell: process.platform === "win32",
      stdio: ["ignore", "pipe", "pipe"],
    });
  } catch (error) {
    // npm audit exits non-zero whenever vulnerabilities exist; the JSON body
    // is still on stdout.
    if (typeof error.stdout === "string" && error.stdout.trim()) {
      return error.stdout;
    }
    throw error;
  }
}

function parseAudit(raw) {
  const start = raw.indexOf("{");
  if (start < 0) {
    throw new Error("npm audit did not return JSON");
  }
  return JSON.parse(raw.slice(start));
}

function advisoriesFor(entry) {
  const ids = new Set();
  for (const via of entry.via ?? []) {
    if (via && typeof via === "object" && via.url) {
      ids.add(via.url);
    }
  }
  return ids;
}

function main() {
  const baseline = readBaseline();
  const audit = parseAudit(runAudit());

  if (audit.error) {
    console.error(`npm audit error: ${JSON.stringify(audit.error)}`);
    process.exit(1);
  }

  const current = audit.vulnerabilities ?? {};
  const baselinePackages = baseline.packages ?? {};
  const failures = [];

  for (const [name, entry] of Object.entries(current)) {
    const known = baselinePackages[name];
    if (!known) {
      failures.push(`new vulnerable package: ${name} (${entry.severity})`);
      continue;
    }

    if (SEVERITY_RANK[entry.severity] > SEVERITY_RANK[known.severity]) {
      failures.push(
        `severity increased: ${name} ${known.severity} -> ${entry.severity}`,
      );
    }

    const knownIds = new Set((known.advisories ?? []).map((advisory) => advisory.id));
    for (const id of advisoriesFor(entry)) {
      if (!knownIds.has(id)) {
        failures.push(`new advisory for ${name}: ${id}`);
      }
    }
  }

  for (const name of Object.keys(baselinePackages)) {
    if (!(name in current)) {
      console.log(`info: baseline entry no longer reported: ${name} (consider refreshing baseline)`);
    }
  }

  const counts = audit.metadata?.vulnerabilities ?? {};
  const summary = ["info", "low", "moderate", "high", "critical"]
    .filter((level) => counts[level])
    .map((level) => `${counts[level]} ${level}`)
    .join(", ");
  console.log(`npm audit: ${counts.total ?? 0} advisories${summary ? ` (${summary})` : ""}`);

  if (failures.length > 0) {
    console.error("dependency audit gate failed:");
    for (const failure of failures) {
      console.error(`  - ${failure}`);
    }
    console.error(
      "Review the new advisory. Do not refresh scripts/audit-baseline.json without an approved dependency decision.",
    );
    process.exit(1);
  }

  console.log(
    `OK: all ${counts.total ?? 0} advisories match the reviewed baseline; no new advisories.`,
  );
}

main();
