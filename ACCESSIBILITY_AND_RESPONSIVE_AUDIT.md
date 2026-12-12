# ResearchOS - Accessibility and Responsive Audit

Phase 7.0 audit deliverable | December 3, 2026
Method: source inspection, ARIA/landmark inventory, computed contrast, and responsive class review
Finding IDs refer to `TEST_COVERAGE_AND_RISK_REGISTER.md` (D-01 to D-08)

---

## 1. Summary

The application has a solid accessibility foundation for a prototype:

- Shared Radix primitives provide focus trapping, Escape handling, and labelled dialogs/sheets.
- Sidebar links use `aria-current="page"`; breadcrumbs use a labelled `<nav>`.
- Icon-only controls commonly have `aria-label`.
- Tables use semantic `<table>` markup and responsive wrappers.
- Insights charts already use `role="img"` with descriptive labels.
- Shortcuts sheet restores focus to the opener.

It is **not WCAG 2.1 AA ready**. The confirmed blockers are:

1. **No skip link and no `<main>` landmark** (D-01, Level A).
2. **Sidebar section labels at 2.25:1 contrast**, plus borderline muted text (D-02).
3. **Command palette lacks combobox/listbox semantics** (D-04).
4. **Avatars have no accessible name** (D-03).
5. **Two primary charts have no text alternative** (D-05).
6. **Reduced-motion preference is stored but not applied** (D-06).
7. **Graph exploration is not fully keyboard operable** (D-07).
8. **390/768/1280 px behaviour is unverified** (D-08, audit limitation).

Accessibility verdict: **NOT READY for an AA claim.** The fixes are mostly small and local; none require a redesign.

Responsive verdict: **LIKELY FUNCTIONAL but unverified.** The code uses responsive grids, scroll containers, and mobile sheets; real viewport testing is the missing evidence.

---

## 2. Method and limitations

### What was checked

- Landmarks and bypass blocks across `app-shell.tsx`, `header.tsx`, `sidebar.tsx`.
- ARIA attributes and roles across layout, navigation, graph, and charts (`grep` for `aria-*`, `role=`, `tabIndex`, `onKeyDown`).
- Keyboard handlers in graph nodes and the command palette.
- Computed WCAG contrast for the theme tokens and the sidebar.
- Responsive class patterns in feature pages (`overflow-x-auto`, `min-w-*`, `grid-cols-*`, `hidden md/lg`).
- Shared dialog/sheet implementations.

### What was not possible

- No real 390/768/1280 px browser session. The embedded browser content width is fixed at ~656 px.
- No screen reader (NVDA/JAWS/VoiceOver) session.
- No automated axe/Pa11y run (not configured).
- No zoom/text-spacing/reflow test.
- No formal keyboard-only walkthrough of every route.

Findings that depend on these are marked **Probable** or **Unknown**. Do not treat this document as a certification.

---

## 3. WCAG 2.1 AA checklist

| SC | Requirement | Status | Evidence / finding |
| --- | --- | --- | --- |
| 1.1.1 | Non-text content has a text alternative | **Partial** | Charts D-05; avatars D-03; icons generally labelled |
| 1.3.1 | Info and relationships programmatically determinable | **Partial** | Landmarks missing D-01; palette semantics D-04; tables use semantic markup |
| 1.3.2 | Meaningful sequence | **Likely pass** | DOM order follows layout; not formally tested |
| 1.3.3 | Sensory characteristics not sole instruction | **No known issue** | Copy reviewed incidentally |
| 1.3.4 | Orientation not restricted | **Pass** | No orientation lock |
| 1.3.5 | Identify input purpose | **Unknown** | No `autocomplete` audit |
| 1.4.1 | Colour not sole means | **Partial** | Status badges combine colour + text; graph legend has labels |
| 1.4.3 | Contrast (minimum) | **Fail** | D-02: 2.25:1 sidebar labels; 4.49:1 light muted; 2.71:1 placeholder |
| 1.4.4 | Resize text 200% | **Unknown** | Not tested |
| 1.4.5 | Images of text | **Pass** | No image-of-text found |
| 1.4.10 | Reflow at 320 CSS px | **Probable fail** | D-08: `min-w-[760px]` tables need horizontal scroll |
| 1.4.11 | Non-text contrast 3:1 | **Unknown** | Borders/focus rings not measured |
| 1.4.12 | Text spacing | **Unknown** | Not tested |
| 1.4.13 | Content on hover/focus | **Partial** | Tooltips exist; not tested for dismissal |
| 2.1.1 | Keyboard operable | **Partial** | D-04 palette, D-07 graph |
| 2.1.2 | No keyboard trap | **Likely pass** | Radix dialogs; not formally tested |
| 2.1.4 | Character key shortcuts can be turned off | **Partial** | Single-key `g` routes exist; no disable UI found |
| 2.2.2 | Pause/stop/hide moving content | **Partial** | D-06 motion; no auto-playing media |
| 2.3.1 | Three flashes or below | **Pass** | No flashing content |
| 2.4.1 | Bypass blocks | **Fail** | D-01 |
| 2.4.2 | Page titled | **Likely pass** | Router titles? Not verified per route |
| 2.4.3 | Focus order | **Unknown** | Not walked |
| 2.4.4 | Link purpose in context | **Likely pass** | Links have text; icon links labelled |
| 2.4.5 | Multiple ways to find a page | **Pass** | Sidebar + command palette + search |
| 2.4.6 | Headings and labels | **Partial** | Section labels are visual `<p>`, not headings |
| 2.4.7 | Focus visible | **Likely pass** | Tailwind focus-visible rings; not measured |
| 2.5.1 | Pointer gestures | **Unknown** | Graph drag/zoom; no alternative documented |
| 2.5.2 | Pointer cancellation | **Likely pass** | Buttons use click |
| 2.5.3 | Label in name | **Partial** | Icon buttons labelled; verify visible labels match |
| 2.5.4 | Motion actuation | **Unknown** | No device-motion features |
| 3.1.1 | Language of page | **Unknown** | `index.html` lang not verified |
| 3.2.1 | On focus | **Pass** | No focus-triggered navigation |
| 3.2.2 | On input | **Pass** | No auto-submit |
| 3.3.1 | Error identification | **Pass** | Forms show inline messages |
| 3.3.2 | Labels or instructions | **Likely pass** | Form labels present; verify every field |
| 3.3.3 | Error suggestion | **Partial** | Messages are descriptive; not audited field by field |
| 3.3.4 | Error prevention (legal/financial/data) | **Partial** | Destructive confirmations exist; restore confirmation uses typed text |
| 4.1.1 | Parsing | **Likely pass** | React output |
| 4.1.2 | Name, role, value | **Partial** | D-03 avatars, D-04 palette, D-05 charts |
| 4.1.3 | Status messages | **Likely pass** | Sonner toasts are ARIA live by default; not verified |

Legend: **Pass** = inspected and no issue; **Partial** = some instances pass, some fail; **Fail** = confirmed; **Unknown** = not tested.

---

## 4. Contrast measurements

Measured with WCAG relative luminance. Sidebar base colour `#0E1F37`; light background `hsl(210 40% 98%)` (`#F7F9FC`); white card `#FFFFFF`; dark background `hsl(220 43% 8%)` (`#0C1220`).

| Foreground | Background | Ratio | Requirement | Result |
| --- | --- | ---: | ---: | --- |
| Light `--muted-foreground` (`#65758B`) | White | **4.70:1** | 4.5:1 | Pass (barely) |
| Light `--muted-foreground` (`#65758B`) | Light background | **4.49:1** | 4.5:1 | **Fail** (0.01 below) |
| Dark `--muted-foreground` (`#94A2B8`) | Dark background | **7.29:1** | 4.5:1 | Pass |
| Sidebar muted (`#8FA3BF`) | Sidebar | **6.43:1** | 4.5:1 | Pass |
| Sidebar `text-white/30` | Sidebar | **2.25:1** | 4.5:1 | **Fail** |
| Sidebar `text-white/70` | Sidebar | **8.66:1** | 4.5:1 | Pass |
| Sidebar `text-white/80` | Sidebar | **10.91:1** | 4.5:1 | Pass |
| Placeholder `muted-foreground/70` | White | **2.71:1** | 4.5:1 (placeholder text is not exempt from readability, though 1.4.3 excludes inactive controls) | **Fail** |
| Placeholder `muted-foreground/60` | White | **2.29:1** | 4.5:1 | **Fail** |

### Affected locations

- `src/components/layout/sidebar.tsx:328,346,367,388` - section labels at `text-white/30`. These are uppercase 10 px labels ("WORKSPACE", "RESEARCH", "OPERATIONS", etc.).
- `src/styles/index.css:24` - light `--muted-foreground: 215 16% 47%` yields 4.49:1 on the page background.
- `src/components/shared/search-input.tsx:31` - `placeholder:text-muted-foreground/70` yields 2.71:1.

### Recommendation

| Token | Current | Proposed | Rationale |
| --- | --- | --- | --- |
| Sidebar section label | `text-white/30` | `text-white/60` (approx. 6.4:1) | Comfortably AA; still visually secondary |
| Light muted foreground | `215 16% 47%` | `215 18% 43%` (approx. 5.1:1 on white, 4.9:1 on bg) | AA on both backgrounds |
| Search placeholder | `muted-foreground/70` | `muted-foreground` (4.70:1 on white) | AA for placeholder; or keep `/80` and verify |
| Disabled text | `opacity-50` | keep, but add a non-colour cue | Disabled controls are exempt, but clarity matters |

Verify with a contrast tool after changing tokens; do not rely on these approximations alone.

---

## 5. Keyboard and focus

### Working

- Sidebar links are native `<Link>` elements with `aria-current="page"`.
- Command palette opens with `Ctrl/Cmd+K`; `Escape` closes; the dialog has a title and description.
- Graph node cards use `role="button"`, `tabIndex={0}`, and Enter/Space handlers.
- Shortcuts sheet stores the opener and restores focus on close (`shortcuts-sheet.tsx:22-35`).
- Radix Dialog/Sheet provide focus trapping and restore focus (shared `dialog.tsx` / `sheet.tsx`).
- `AppShell` closes the mobile sheet on route change and handles global shortcuts with editable-target guards.

### Gaps

| ID | Gap | Impact |
| --- | --- | --- |
| D-01 | No skip link; no `main` landmark | Every route requires tabbing through sidebar/header |
| D-04 | Palette results are not a listbox; no `aria-activedescendant` | Selection is visual only |
| D-07 | Graph pan/zoom and edges are not keyboard operable; focus order not managed | Keyboard users cannot explore the graph |
| - | Route changes are not announced | Screen-reader users may not know the page changed |
| - | Focus is not explicitly moved to the new page heading on navigation | Focus can remain on the sidebar link |

### Recommended pattern

```tsx
// AppShell
<a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-50 ...">
  Skip to content
</a>
...
<main id="main" tabIndex={-1} className="...">
  <Outlet />
</main>
```

On route change, focus `#main` (or the page `<h1>`) and announce the title in a polite live region.

---

## 6. Screen reader and ARIA

### 6.1 Avatars (D-03)

`PersonAvatar` renders only initials:

```tsx
<Avatar>
  <AvatarFallback aria-hidden="true">{person.initials}</AvatarFallback>
</Avatar>
```

Recommended:

```tsx
<Avatar role="img" aria-label={person.name}>
  <AvatarFallback aria-hidden="true">{person.initials}</AvatarFallback>
</Avatar>
```

For `AvatarGroup`, add an accessible summary such as `aria-label="3 collaborators: Maya Chen, …"` and label the overflow badge.

### 6.2 Command palette (D-04)

The input has `aria-label="Search workspace"` but no combobox relationship to the results. Recommended:

```tsx
<input
  role="combobox"
  aria-expanded="true"
  aria-controls="command-results"
  aria-activedescendant={activeId}
  aria-autocomplete="list"
/>
<div id="command-results" role="listbox" aria-label="Commands and results">
  <div role="option" id={item.id} aria-selected={index === activeIndex}>...</div>
</div>
```

Also expose the result count in a polite live region (`"8 results"`), and ensure `ArrowUp`/`ArrowDown` wrap predictably.

### 6.3 Charts (D-05)

Insights charts are already accessible:

```tsx
<div role="img" aria-label="...">
  <ResponsiveContainer>...</ResponsiveContainer>
</div>
```

The dashboard `AreaChart` and research-log `BarChart` lack this wrapper. Add a summary label that includes the period and key values, and keep a data table or textual summary for precise values.

### 6.4 Icons and buttons

Most icon-only buttons have `aria-label`. Continue this pattern. Avoid `title` as the only label. Decorative icons should be `aria-hidden="true"`.

### 6.5 Headings

Sidebar section labels are styled `<p>` elements, not headings. That is acceptable for visual grouping if the page has a proper heading hierarchy, but the labels are not exposed as structure. Consider `aria-label` on the `<nav>` and a visually hidden heading per group, or convert to `<h2>` with appropriate styling.

---

## 7. Motion

`preferences.reduceMotion` exists (`src/types/index.ts:396`) and is seeded (`false`). It is not applied. Only `getting-started-card.tsx:51` uses `motion-reduce:transition-none`.

Recommendation:

1. On app load and preference change, toggle a `reduce-motion` class on `document.documentElement` when the preference is true **or** `prefers-reduced-motion: reduce` matches.
2. Add a global CSS rule:
   ```css
   .reduce-motion *, .reduce-motion *::before, .reduce-motion *::after {
     animation-duration: 0.01ms !important;
     animation-iteration-count: 1 !important;
     transition-duration: 0.01ms !important;
     scroll-behavior: auto !important;
   }
   ```
3. Keep functional transitions (for example, progress bars) readable but non-animated.
4. Test the preference persists and applies after reload.

---

## 8. Responsive review

### 8.1 Breakpoints

Tailwind defaults: `sm 640`, `md 768`, `lg 1024`, `xl 1280`, `2xl 1536`.

The app shell:

- Sidebar is fixed on `lg+`; below `lg`, navigation moves into a `Sheet` triggered by a header button.
- Header is sticky, with breadcrumbs, search, create, notifications, help, and user menu.
- Main content uses responsive padding (`px-4 sm:px-6 lg:px-8`).

### 8.2 Patterns found

| Pattern | Where | Assessment |
| --- | --- | --- |
| `overflow-x-auto` + `min-w-[760px]` | Experiments table, others | Horizontal scroll on narrow screens; no card fallback |
| `grid gap-* sm:grid-cols-2 xl:grid-cols-3` | Experiments, decisions, dashboards | Good reflow |
| `hidden md:block` / `lg:hidden` | Sidebar, table columns | Good progressive disclosure |
| `max-h-[...] overflow-y-auto` | Dialogs/sheets | Good for small heights |
| Fixed control widths (`w-[92px]`, `w-[160px]`, `w-[232px]`) | Citation graph filters, graph node cards | Could overflow at 320/390 px |
| `ResponsiveContainer` | Charts | Reflows with container width |
| `min-w-0` / `truncate` | Breadcrumbs, headers | Good for long titles |

### 8.3 Expected behaviour by viewport

| Viewport | Expectation | Evidence |
| --- | --- | --- |
| 390 x 844 | Sidebar hidden, mobile sheet works; tables scroll horizontally; filters wrap; dialogs fit; no page-level horizontal overflow | Probable; not executed |
| 768 x 1024 | Sidebar hidden until `lg` (1024), so tablet uses sheet; two-column grids appear at `sm`/`md` | Probable |
| 1280 x 800 | Sidebar visible; three-column grids; graph canvas has room | Probable |
| 320 x 568 | Reflow likely fails for `min-w-[760px]` tables; horizontal scroll expected | Probable fail (1.4.10) |

### 8.4 Specific risks

1. **Wide tables.** A `min-w-[760px]` table inside a narrow container is acceptable if the container scrolls, but it fails 1.4.10 for the page as a whole if the scroll container is not constrained. Verify the parent has `min-w-0`.
2. **Graph node cards.** `w-[232px]` cards and fixed control widths can overlap at 390 px. The graph is inherently spatial; provide a list/table alternative.
3. **Header crowding.** At 390 px, breadcrumb + search + actions may overflow; verify `min-w-0` and hidden labels.
4. **Charts.** Tall charts with fixed `h-[230px]` are fine; verify axis labels do not collide at narrow widths.
5. **Dialogs.** `max-h` + `overflow-y-auto` is good; verify the footer remains reachable on short screens.

### 8.5 Recommended responsive tests

| Viewport | Checks |
| --- | --- |
| 390 x 844 | No page-level horizontal scroll on dashboard, projects, experiments, library, graph, settings/data; mobile nav opens/closes; dialogs fit; tables scroll inside their container |
| 768 x 1024 | Tablet layout; two-column grids; sidebar sheet; charts legible |
| 1280 x 800 | Desktop layout; sidebar; three-column grids; graph controls |
| 320 x 568 | Reflow; text spacing; no clipped controls |
| 200% zoom | Same as 320 CSS px; no loss of content |

Use Playwright projects and assert `document.documentElement.scrollWidth <= window.innerWidth` for page-level overflow. Do not treat an internal scroll container as a page failure.

---

## 9. Remediation plan

### P1 (must fix before an AA claim)

1. **D-01** - Add a skip link and `<main id="main" tabIndex={-1}>`; move focus on route change.
2. **D-02** - Raise sidebar label contrast and light muted foreground; fix the placeholder token.
3. **D-04** - Implement the combobox/listbox pattern in the command palette.

### P2

4. **D-03** - Accessible names for avatars and groups.
5. **D-05** - Text alternatives for the dashboard and research-log charts.
6. **D-06** - Apply `reduceMotion` globally and respect `prefers-reduced-motion`.
7. **D-07** - Keyboard graph navigation + list alternative.
8. **D-08** - Viewport tests and card/list fallbacks for wide tables.

### P3

9. Announce route changes and async status in a polite live region.
10. Verify every form field has a programmatic label and error association (`aria-describedby`, `aria-invalid`).
11. Verify focus-visible rings and non-text contrast (borders, chart lines).
12. Add `lang="en"` (or the correct language) and a descriptive document title per route.

---

## 10. Acceptance criteria

Accessibility is ready for an AA claim when:

- [ ] Skip link is the first focusable element and targets `<main>`.
- [ ] Every route has one `<h1>` and a logical heading order.
- [ ] All text meets 4.5:1; large text meets 3:1; non-text UI meets 3:1.
- [ ] The command palette passes the ARIA combobox pattern.
- [ ] Every avatar has an accessible name.
- [ ] Every chart has a `role="img"` label or a data-table alternative.
- [ ] Reduced motion is honoured globally.
- [ ] The graph has a keyboard-operable alternative view.
- [ ] Axe reports zero serious/critical issues on the main routes.
- [ ] Keyboard-only walkthrough succeeds for dashboard, projects, notebook editor, library, graph, data, and settings.
- [ ] 390/768/1280 and 200% zoom pass without page-level horizontal overflow.

---

## 11. Audit limitations

- No screen reader, no real device lab, no axe run. Several checklist rows are **Unknown**, not "pass".
- Contrast values are computed from theme tokens; gradients, overlays, and images can change the effective ratio.
- Responsive findings are based on class inspection and a 656 px session; they are **Probable**, not Verified.
- Accessibility is a continuous property, not a one-time audit. Add automated checks to CI and re-audit after the Phase 8 UI changes.

---

## 12. Phase 7.2 remediation record (December 2026)

Phase 7.2 closed the local accessibility findings that did not require a dependency install.

| Finding | Change | Evidence |
| --- | --- | --- |
| D-02 contrast | Light `--muted-foreground` darkened to `215 18% 43%` (≈5.24:1 on background, 5.48:1 on card); placeholder/muted text opacity raised in inputs, search, tag input, palette, notifications, feed, research log, tasks, landing; sidebar section labels raised from `text-white/30` to `text-white/60`. | Computed WCAG ratios; `src/styles/index.css`; component classes |
| D-03 avatars | `PersonAvatar` is `role="img"` with `aria-label={person.name}`; `AvatarGroup` has a labelled group and an overflow label. | `src/components/shared/avatar-group.tsx` |
| D-04 command palette | Combobox/listbox/option roles, `aria-expanded`, `aria-controls`, `aria-selected`, `aria-activedescendant`, Home/End, option ids, guarded `scrollIntoView`. | `src/components/navigation/command-palette.tsx`; `phase7-2.test.tsx` |
| D-05 charts | Dashboard activity chart and research-log bar chart wrapped in `role="img"` with summary labels (insights already had them). | `dashboard-page.tsx`, `research-log-page.tsx` |
| D-06 reduced motion | `useAppReducedMotion` combines OS + preference; `MotionSync` toggles `reduce-motion`; CSS collapses animations; `AppShell` page transition opts out. | `src/lib/use-reduced-motion.ts`, `providers.tsx`, `index.css`, `app-shell.tsx`; `phase7-2.test.tsx` |
| D-07 graph keyboard | Arrow keys move focus between `data-graph-node` siblings; Escape blurs; canvas is a labelled `group`; `nodesFocusable`; instructions in an `sr-only` paragraph. | `graph-node-card.tsx`, `graph-canvas.tsx` |

Still open: a table alternative for the graph (D-07 remainder), Playwright viewport tests (D-08), and axe automation (G-04). These require the E2E dependency decision recorded in `PHASE_8_MIGRATION_ROADMAP.md`.

The AA checklist in section 10 is now partially satisfied: skip link/main, palette combobox, avatar names, chart alternatives, and reduced motion are done. Axe and the viewport matrix remain the blocking evidence for an AA claim.
