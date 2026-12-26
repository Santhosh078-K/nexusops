import { useCallback, useEffect, useState } from "react";
import { AppLayout, type NavSection } from "./layouts/AppLayout";
import { LoginPage } from "./pages/LoginPage";
import { DashboardPage } from "./dashboard/DashboardPage";
import { InventoryPage } from "./inventory/InventoryPage";
import { PlaybooksPage } from "./playbooks/PlaybooksPage";
import { PlaybookStudioPage } from "./playbooks/PlaybookStudioPage";
import { RecommendationsPage } from "./playbooks/RecommendationsPage";
import { SoftwarePage } from "./deployments/SoftwarePage";
import { ReportsPage } from "./reports/ReportsPage";
import { JobsPage } from "./jobs/JobsPage";
import { UsersPage } from "./admin/UsersPage";
import { AuditPage } from "./admin/AuditPage";
import { SettingsPage } from "./settings/SettingsPage";
import { MonitoringPage } from "./monitoring/MonitoringPage";
import { OnboardingPage } from "./onboarding/OnboardingPage";
import { AiAssistantPage } from "./ai/AiAssistantPage";
import { AiCommandCenterPage } from "./ai/AiCommandCenterPage";
import { RemoteAccessPage } from "./remote/RemoteAccessPage";
import { PublicLayout } from "./public/components/PublicLayout";
import { HomePage } from "./public/pages/HomePage";
import { FeaturesPage } from "./public/pages/FeaturesPage";
import { SolutionsPage } from "./public/pages/SolutionsPage";
import { ArchitecturePage } from "./public/pages/ArchitecturePage";
import { DocumentationPage } from "./public/pages/DocumentationPage";
import { AboutPage } from "./public/pages/AboutPage";
import { usePathname } from "./public/usePublicRoute";
import { ToastProvider } from "./components/glass";
import { clearToken, fetchMe, getToken } from "./services/api";
import type { User } from "./types";

const PUBLIC_PATHS = new Set([
  "/",
  "/features",
  "/solutions",
  "/architecture",
  "/documentation",
  "/about",
]);

export function App() {
  const { pathname, navigate } = usePathname();
  const [user, setUser] = useState<User | null>(null);
  const [checkingAuth, setCheckingAuth] = useState(true);
  const [activeSection, setActiveSection] = useState<NavSection>("dashboard");
  const [globalSearch, setGlobalSearch] = useState("");
  const [onboardingOs, setOnboardingOs] = useState<"windows" | "linux">("windows");
  const [aiInitialPrompt, setAiInitialPrompt] = useState("");

  const isAppRoute = pathname === "/app" || pathname.startsWith("/app/");

  const loadUser = useCallback(async () => {
    const token = getToken();
    if (!token) {
      setUser(null);
      setCheckingAuth(false);
      return;
    }
    try {
      const me = await fetchMe();
      setUser(me);
    } catch {
      clearToken();
      setUser(null);
    } finally {
      setCheckingAuth(false);
    }
  }, []);

  useEffect(() => {
    loadUser();
  }, [loadUser]);

  // Keep /login and /app auth redirects deterministic once auth check finishes
  useEffect(() => {
    if (checkingAuth) return;
    if (isAppRoute && !user) {
      navigate("/login", { replace: true });
    } else if (pathname === "/login" && user) {
      navigate("/app", { replace: true });
    }
  }, [checkingAuth, isAppRoute, pathname, user, navigate]);

  const handleLogout = () => {
    clearToken();
    setUser(null);
    navigate("/");
  };

  const handleLoginSuccess = async () => {
    await loadUser();
    navigate("/app", { replace: true });
  };

  if (checkingAuth && (isAppRoute || pathname === "/login")) {
    return (
      <div className="nexus-app-canvas min-h-screen flex items-center justify-center text-nx-muted text-sm">
        Initializing NEXUSOPS...
      </div>
    );
  }

  // Public marketing/documentation pages
  if (PUBLIC_PATHS.has(pathname)) {
    return (
      <PublicLayout
        currentPath={pathname}
        isAuthenticated={Boolean(user)}
        onNavigate={navigate}
      >
        {pathname === "/" && (
          <HomePage isAuthenticated={Boolean(user)} onNavigate={navigate} />
        )}
        {pathname === "/features" && <FeaturesPage onNavigate={navigate} />}
        {pathname === "/solutions" && <SolutionsPage onNavigate={navigate} />}
        {pathname === "/architecture" && <ArchitecturePage />}
        {pathname === "/documentation" && <DocumentationPage />}
        {pathname === "/about" && <AboutPage />}
      </PublicLayout>
    );
  }

  // Authentication route
  if (pathname === "/login") {
    return (
      <LoginPage
        onLoginSuccess={handleLoginSuccess}
        onBackHome={() => navigate("/")}
      />
    );
  }

  // Fallback unknown public routes to the homepage
  if (!isAppRoute) {
    return (
      <PublicLayout
        currentPath="/"
        isAuthenticated={Boolean(user)}
        onNavigate={navigate}
      >
        <HomePage isAuthenticated={Boolean(user)} onNavigate={navigate} />
      </PublicLayout>
    );
  }

  // Protected authenticated dashboard console (/app)
  if (!user) {
    return (
      <LoginPage
        onLoginSuccess={handleLoginSuccess}
        onBackHome={() => navigate("/")}
      />
    );
  }

  return (
    <ToastProvider>
      <AppLayout
        user={user}
        activeSection={activeSection}
        onSelectSection={setActiveSection}
        onGlobalSearch={(q) => {
          setGlobalSearch(q);
          setActiveSection("inventory");
        }}
        onLogout={handleLogout}
      >
        {activeSection === "dashboard" && (
          <DashboardPage
            username={user.username}
            onNavigate={setActiveSection}
            onQuickOnboard={(os) => {
              setOnboardingOs(os);
              setActiveSection("onboarding");
            }}
            onAskAi={(prompt) => {
              setAiInitialPrompt(prompt);
              setActiveSection("ai");
            }}
          />
        )}
        {activeSection === "inventory" && <InventoryPage initialSearch={globalSearch} />}
        {activeSection === "playbooks" && <PlaybooksPage user={user} />}
        {activeSection === "studio" && <PlaybookStudioPage />}
        {activeSection === "recommendations" && <RecommendationsPage />}
        {activeSection === "deployments" && <SoftwarePage user={user} />}
        {activeSection === "reports" && <ReportsPage />}
        {activeSection === "jobs" && <JobsPage user={user} initialTab="jobs" />}
        {activeSection === "schedules" && <JobsPage user={user} initialTab="schedules" />}
        {activeSection === "users" && <UsersPage />}
        {activeSection === "audit" && <AuditPage />}
        {activeSection === "settings" && <SettingsPage />}
        {activeSection === "monitoring" && <MonitoringPage user={user} />}
        {activeSection === "onboarding" && <OnboardingPage initialOs={onboardingOs} />}
        {activeSection === "ai" && <AiAssistantPage initialPrompt={aiInitialPrompt} />}
        {activeSection === "ai_center" && (
          <AiCommandCenterPage user={user} initialPrompt={aiInitialPrompt} />
        )}
        {(activeSection === "remote" || activeSection === "terminal") && (
          <RemoteAccessPage initialSection="ssh" />
        )}
        {activeSection === "rdp" && <RemoteAccessPage initialSection="rdp" />}
        {activeSection !== "dashboard" && activeSection !== "inventory" && activeSection !== "playbooks" && activeSection !== "studio" && activeSection !== "recommendations" && activeSection !== "deployments" && activeSection !== "reports" && activeSection !== "jobs" && activeSection !== "schedules" && activeSection !== "users" && activeSection !== "audit" && activeSection !== "settings" && activeSection !== "monitoring" && activeSection !== "onboarding" && activeSection !== "ai" && activeSection !== "ai_center" && activeSection !== "remote" && activeSection !== "terminal" && activeSection !== "rdp" && (
          <div className="glass-panel p-8 rounded-2xl text-center">
            <h3 className="text-lg font-semibold text-nx-text capitalize mb-2">
              {activeSection} Module
            </h3>
            <p className="text-sm text-nx-muted">
              This module is scheduled for the upcoming implementation phase.
            </p>
          </div>
        )}
      </AppLayout>
    </ToastProvider>
  );
}

export default App;
