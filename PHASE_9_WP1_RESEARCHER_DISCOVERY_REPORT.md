# Phase 9 product discovery and market validation

**WP-9.1 preparation complete. Researcher validation pending.** Repository facts, a public shortlist, interview instruments and an initial competitor desk review are available. Interviews completed: **0**. Design partners enrolled: **0**. Prototype sessions: **0**. No workflow has been selected for implementation and no evidence-ranked feature backlog exists yet.

## Repository inspection

I inventoried the repository and reviewed the frontend feature, routing and transport boundaries, backend router and persistence layout, quality gates, and the Phase 8 and 8.1 handovers. The frontend is a React/TypeScript/Vite application with local demo storage by default. Its feature areas include library, evidence, hypotheses, decisions, experiments, runs and notebooks. These surfaces are candidates for study materials. Their presence does not establish adoption or production availability. [Transport](src/services/transport/index.ts) · [Phase 8 baseline](PHASE_8_BASELINE_REPORT.md) · [Phase 8 cutover](PHASE_8_WP12_CUTOVER_REPORT.md)

The FastAPI backend uses PostgreSQL, SQLAlchemy and Alembic. It exposes workspace resources, atomic batches, cursor sync, collaboration, data jobs, integrations and operations. The opt-in cutover covers 20 writable streams, one read-only mirror and 23 local-only classifications. Browser write-through and rollback, restricted database role, synthetic reconciliation and local recovery were exercised in Phase 8.1. Production authentication and object storage remain unavailable, integrations are simulated, and continuous or cross-device sync is unverified. Phase 9 discovery can use anonymized materials and a constrained prototype without relying on those capabilities. [Backend router](backend/app/api/router.py) · [Coverage test](src/services/cutover/coverage.test.ts) · [Phase 8.1 completion](PHASE_8_1_COMPLETION_REPORT.md) · [Limitations](PHASE_8_1_LIMITATIONS.md)

## Initial ICP and assumptions

The first-user hypothesis is a thesis-based engineering or CS master's researcher or PhD student actively comparing papers to make a near-term research decision. The initial shortlist uses 12 public academic profiles across four labs and two Indian institutions. It is purposive, and candidates have not been contacted. Geography, stage and degree quotas are recruitment choices, not market findings. [Recruitment plan and shortlist](PHASE_9_WP1_RESEARCHER_DISCOVERY_PLAN.md)

| Unvalidated assumption | Evidence to seek | Evidence that would challenge it |
| --- | --- | --- |
| Reconstructing paper comparisons is a recurring, consequential problem. | Repeated recent incidents with real rework or delay. | Incidents are rare or limited to one milestone. |
| Researchers lose provenance between a paper and a decision. | Participants cannot recover the source or reason, or must repeat a search. | Their current workflow reliably preserves the link. |
| A narrow workflow can complement existing reference managers. | Participants can try it without duplicating substantial work. | The new handoff costs more time than it saves or conflicts with institutional practice. |
| Masters and PhD researchers share a job worth serving first. | A comparable trigger, recurring output and cost across segments. | Needs differ materially by stage or degree. |
| Interest translates into repeat use. | Participants bring a real task and independently return with another. | Use depends on prompting or one deadline. |
| Students can choose the workflow and share adequate material. | They can use shareable examples without permissions or procurement friction. | Lab mandates, embargoes or supervisor approvals block use. |

## Conduct the interviews

Recruit 10–15 eligible researchers, pilot the 40-minute guide twice, and ask each participant to reconstruct a recent incident using their existing workflow. Capture procedure, tools, evidence loss and consequences separately from investigator interpretations. Compare incidents across disciplines and stages, preserve counterexamples and keep identities separate from notes. [Interview guide](PHASE_9_RESEARCHER_INTERVIEW_GUIDE.md) · [Workflow observation](PHASE_9_WORKFLOW_OBSERVATION_TEMPLATE.md) · [Feedback capture](PHASE_9_RESEARCHER_FEEDBACK_TEMPLATE.md) · [Problem scoring](PHASE_9_PROBLEM_PRIORITIZATION.md) · [Discovery report template](PHASE_9_DISCOVERY_REPORT_TEMPLATE.md)

## Phase 9 work-package reports

| Package | Status | Remaining decision or evidence |
| --- | --- | --- |
| WP-9.1 Researcher interviews | Plan, shortlist and instruments ready | Recruit and complete interviews. |
| [WP-9.2 Workflow mapping](PHASE_9_WP2_WORKFLOW_MAPPING_REPORT.md) | Mapping protocol ready | Map observed sequences and handoffs. |
| [WP-9.3 Competitor analysis](PHASE_9_WP3_COMPETITOR_ANALYSIS_REPORT.md) | Desk research on four tools complete | Compare them on observed participant tasks. |
| [WP-9.4 Problem prioritization](PHASE_9_WP4_PROBLEM_PRIORITIZATION_REPORT.md) | Framework and decision gate ready | Score incidents and prioritize the product backlog. |
| [WP-9.5 Value proposition](PHASE_9_WP5_VALUE_PROPOSITION_REPORT.md) | Draft hypothesis ready | Test differentiation and repeat-use intent through behavior. |
| [WP-9.6 Design partners](PHASE_9_WP6_DESIGN_PARTNER_RECRUITMENT_REPORT.md) | Recruitment protocol ready | Enroll participants and agree on a field trial. |
| [WP-9.7 Usability testing](PHASE_9_WP7_PROTOTYPE_USABILITY_REPORT.md) | Testing protocol ready | Run task-based sessions and measure repeat use. |

## Acceptance checklist

- [x] Reviewed repository architecture and Phase 8/8.1 evidence and limitations.
- [x] Defined a testable ICP and identified 12 public prospects to screen.
- [x] Prepared interview, observation, feedback, scoring and report materials.
- [x] Produced a status report for each Phase 9 work package and sourced competitor claims.
- [x] Kept application source, schemas, dependencies and authentication outside the documentation change.
- [ ] Conduct 10–15 consented interviews with concrete workflow evidence.
- [ ] Select one repeated problem, validate the proposition and enter an evidence-backed backlog.
- [ ] Recruit design partners and test task completion and repeat use before Phase 10.

**Next work package** — finish WP-9.1 fieldwork by inviting and screening prospects, then start WP-9.2 using the completed observation records. Outbound contact requires the project owner's authorization.
