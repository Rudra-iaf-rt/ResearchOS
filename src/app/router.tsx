import { lazy, Suspense, useEffect } from "react";
import {
  Navigate,
  Outlet,
  Route,
  Routes,
  useLocation,
} from "react-router-dom";
import { AppShell } from "@/components/layout/app-shell";
import { ScreenFallback } from "@/components/shared/route-fallback";
import { LandingPage } from "@/features/auth/pages/landing-page";
import { LoginPage } from "@/features/auth/pages/login-page";
import { RegisterPage } from "@/features/auth/pages/register-page";
import { NotFoundPage } from "./not-found-page";
import { useAuthStore } from "@/store/auth-store";

// Feature screens are split into their own chunks; the shell and the public
// landing/auth pages stay eager so first paint stays snappy.
const ActivityPage = lazy(() =>
  import("@/features/activity/pages/activity-page").then((module) => ({
    default: module.ActivityPage,
  })),
);
const ProjectDAGPage = lazy(() =>
  import("@/features/graph/pages/project-dag-page").then((module) => ({
    default: module.ProjectDAGPage,
  })),
);
const ProjectTreePage = lazy(() =>
  import("@/features/graph/pages/project-tree-page").then((module) => ({
    default: module.ProjectTreePage,
  })),
);
const KnowledgeGraphPage = lazy(() =>
  import("@/features/graph/pages/knowledge-graph-page").then((module) => ({
    default: module.KnowledgeGraphPage,
  })),
);
const DashboardPage = lazy(() =>
  import("@/features/dashboard/pages/dashboard-page").then((module) => ({
    default: module.DashboardPage,
  })),
);
const AssistantPage = lazy(() => import("@/features/assistant/assistant-page").then(({ AssistantPage }) => ({ default: AssistantPage })));
const FilesPage = lazy(() =>
  import("@/features/files/pages/files-page").then((module) => ({
    default: module.FilesPage,
  })),
);
const ResearchFeedPage = lazy(() =>
  import("@/features/feed/pages/research-feed-page").then((module) => ({
    default: module.ResearchFeedPage,
  })),
);
const ResearchLogPage = lazy(() =>
  import("@/features/research-log/pages/research-log-page").then((module) => ({
    default: module.ResearchLogPage,
  })),
);
const NotificationsPage = lazy(() =>
  import("@/features/notifications/pages/notifications-page").then((module) => ({
    default: module.NotificationsPage,
  })),
);
const LibraryPage = lazy(() =>
  import("@/features/library/pages/library-page").then((module) => ({
    default: module.LibraryPage,
  })),
);
const NotebookEditorPage = lazy(() =>
  import("@/features/notebooks/pages/notebook-editor-page").then((module) => ({
    default: module.NotebookEditorPage,
  })),
);
const NotebooksPage = lazy(() =>
  import("@/features/notebooks/pages/notebooks-page").then((module) => ({
    default: module.NotebooksPage,
  })),
);
const OnboardingPage = lazy(() =>
  import("@/features/onboarding/pages/onboarding-page").then((module) => ({
    default: module.OnboardingPage,
  })),
);
const ProjectDetailPage = lazy(() =>
  import("@/features/projects/pages/project-detail-page").then((module) => ({
    default: module.ProjectDetailPage,
  })),
);
const ProjectsPage = lazy(() =>
  import("@/features/projects/pages/projects-page").then((module) => ({
    default: module.ProjectsPage,
  })),
);
const SettingsPage = lazy(() =>
  import("@/features/settings/pages/settings-page").then((module) => ({
    default: module.SettingsPage,
  })),
);
const DataPage = lazy(() =>
  import("@/features/settings/pages/data-page").then((module) => ({
    default: module.DataPage,
  })),
);
const TasksPage = lazy(() =>
  import("@/features/tasks/pages/tasks-page").then((module) => ({
    default: module.TasksPage,
  })),
);
const ExperimentsPage = lazy(() =>
  import("@/features/experiments/pages/experiments-page").then((module) => ({
    default: module.ExperimentsPage,
  })),
);
const ExperimentDetailPage = lazy(() =>
  import("@/features/experiments/pages/experiment-detail-page").then((module) => ({
    default: module.ExperimentDetailPage,
  })),
);
const HypothesesBoardPage = lazy(() =>
  import("@/features/hypotheses/pages/hypotheses-board-page").then((module) => ({
    default: module.HypothesesBoardPage,
  })),
);
const DecisionsPage = lazy(() =>
  import("@/features/decisions/pages/decisions-page").then((module) => ({
    default: module.DecisionsPage,
  })),
);
const SnapshotsPage = lazy(() =>
  import("@/features/snapshots/pages/snapshots-page").then((module) => ({
    default: module.SnapshotsPage,
  })),
);
const ReviewsPage = lazy(() =>
  import("@/features/reviews/pages/reviews-page").then((module) => ({
    default: module.ReviewsPage,
  })),
);
const ImportWizardPage = lazy(() =>
  import("@/features/import/pages/import-wizard-page").then((module) => ({
    default: module.ImportWizardPage,
  })),
);
const TrashPage = lazy(() =>
  import("@/features/trash/pages/trash-page").then((module) => ({
    default: module.TrashPage,
  })),
);
const MembersPage = lazy(() =>
  import("@/features/members/pages/members-page").then((module) => ({
    default: module.MembersPage,
  })),
);
const IntegrationsPage = lazy(() =>
  import("@/features/integrations/pages/integrations-page").then((module) => ({
    default: module.IntegrationsPage,
  })),
);
const InsightsPage = lazy(() =>
  import("@/features/insights/pages/insights-page").then((module) => ({
    default: module.InsightsPage,
  })),
);
const TemplatesPage = lazy(() =>
  import("@/features/templates/pages/templates-page").then((module) => ({
    default: module.TemplatesPage,
  })),
);

function ScrollToTop() {
  const { pathname } = useLocation();

  useEffect(() => {
    window.scrollTo({ top: 0, left: 0, behavior: "auto" });
  }, [pathname]);

  return null;
}

function ProtectedRoute() {
  const location = useLocation();
  const session = useAuthStore((state) => state.session);
  const onboardingComplete = useAuthStore((state) => state.onboardingComplete);

  if (!session) {
    return <Navigate to="/login" replace state={{ from: location }} />;
  }

  if (!onboardingComplete) {
    return <Navigate to="/onboarding" replace />;
  }

  return <Outlet />;
}

function OnboardingRoute() {
  const location = useLocation();
  const session = useAuthStore((state) => state.session);
  const onboardingComplete = useAuthStore((state) => state.onboardingComplete);

  if (!session) {
    return <Navigate to="/login" replace state={{ from: location }} />;
  }

  if (onboardingComplete) {
    return <Navigate to="/app" replace />;
  }

  return <OnboardingPage />;
}

export function AppRouter() {
  return (
    <>
      <ScrollToTop />
      <Suspense fallback={<ScreenFallback />}>
        <Routes>
          <Route path="/" element={<LandingPage />} />
          <Route path="/login" element={<LoginPage />} />
          <Route path="/register" element={<RegisterPage />} />
          <Route path="/onboarding" element={<OnboardingRoute />} />

          <Route element={<ProtectedRoute />}>
            <Route path="/app" element={<AppShell />}>
              <Route index element={<DashboardPage />} />
              <Route path="log" element={<ResearchLogPage />} />
              <Route path="feed" element={<ResearchFeedPage />} />
              <Route path="notifications" element={<NotificationsPage />} />
              <Route path="projects" element={<ProjectsPage />} />
              <Route path="projects/:projectId" element={<ProjectDetailPage />} />
              <Route path="projects/:projectId/graph" element={<ProjectDAGPage />} />
              <Route path="projects/:projectId/tree" element={<ProjectTreePage />} />
              <Route path="insights" element={<InsightsPage />} />
              <Route path="templates" element={<TemplatesPage />} />
              <Route path="knowledge" element={<KnowledgeGraphPage />} />
              <Route path="tasks" element={<TasksPage />} />
              <Route path="experiments" element={<ExperimentsPage />} />
              <Route path="experiments/:id" element={<ExperimentDetailPage />} />
              <Route path="hypotheses" element={<HypothesesBoardPage />} />
              <Route path="decisions" element={<DecisionsPage />} />
              <Route path="snapshots" element={<SnapshotsPage />} />
              <Route path="reviews" element={<ReviewsPage />} />
              <Route path="import" element={<ImportWizardPage />} />
              <Route path="trash" element={<TrashPage />} />
              <Route path="settings/members" element={<MembersPage />} />
              <Route
                path="settings/integrations"
                element={<IntegrationsPage />}
              />
              <Route path="notebooks" element={<NotebooksPage />} />
              <Route path="notebooks/:notebookId" element={<NotebookEditorPage />} />
              <Route path="library" element={<LibraryPage />} />
              <Route path="files" element={<FilesPage />} />
              <Route path="assistant" element={<AssistantPage />} />
              <Route path="activity" element={<ActivityPage />} />
              <Route path="settings/data" element={<DataPage />} />
              <Route path="settings" element={<SettingsPage />} />
              <Route path="*" element={<NotFoundPage />} />
            </Route>
          </Route>

          <Route path="*" element={<NotFoundPage />} />
        </Routes>
      </Suspense>
    </>
  );
}
