import { useEffect, useState } from "react";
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
import { RemoteAccessPage } from "./remote/RemoteAccessPage";
import { clearToken, fetchMe, getToken } from "./services/api";
import type { User } from "./types";

export function App() {
  const [user, setUser] = useState<User | null>(null);
  const [checkingAuth, setCheckingAuth] = useState(true);
  const [activeSection, setActiveSection] = useState<NavSection>("dashboard");

  const loadUser = async () => {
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
  };

  useEffect(() => {
    loadUser();
  }, []);

  const handleLogout = () => {
    clearToken();
    setUser(null);
  };

  if (checkingAuth) {
    return (
      <div className="min-h-screen bg-[#060b16] flex items-center justify-center text-slate-400 text-sm">
        Initializing NEXUSOPS...
      </div>
    );
  }

  if (!user) {
    return <LoginPage onLoginSuccess={loadUser} />;
  }

  return (
    <AppLayout
      user={user}
      activeSection={activeSection}
      onSelectSection={setActiveSection}
      onLogout={handleLogout}
    >
      {activeSection === "dashboard" && (
        <DashboardPage onNavigate={setActiveSection} />
      )}
      {activeSection === "inventory" && <InventoryPage />}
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
      {activeSection === "onboarding" && <OnboardingPage />}
      {activeSection === "ai" && <AiAssistantPage />}
      {(activeSection === "remote" || activeSection === "terminal") && (
        <RemoteAccessPage initialSection="ssh" />
      )}
      {activeSection === "rdp" && <RemoteAccessPage initialSection="rdp" />}
      {activeSection !== "dashboard" && activeSection !== "inventory" && activeSection !== "playbooks" && activeSection !== "studio" && activeSection !== "recommendations" && activeSection !== "deployments" && activeSection !== "reports" && activeSection !== "jobs" && activeSection !== "schedules" && activeSection !== "users" && activeSection !== "audit" && activeSection !== "settings" && activeSection !== "monitoring" && activeSection !== "onboarding" && activeSection !== "ai" && activeSection !== "remote" && activeSection !== "terminal" && activeSection !== "rdp" && (
        <div className="p-8 rounded-xl bg-[#0a1120] border border-slate-800/80 text-center">
          <h3 className="text-lg font-semibold text-white capitalize mb-2">
            {activeSection} Module
          </h3>
          <p className="text-sm text-slate-400">
            This module is scheduled for the upcoming implementation phase.
          </p>
        </div>
      )}
    </AppLayout>
  );
}

export default App;
