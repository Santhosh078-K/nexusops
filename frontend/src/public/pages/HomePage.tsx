import { ArrowRight, Play, Rocket, Zap } from "lucide-react";
import { GitHubIcon } from "../components/GitHubIcon";
import { ArchitectureDiagram } from "../components/ArchitectureDiagram";
import { DashboardPreview } from "../components/DashboardPreview";
import { DashboardShowcase } from "../components/DashboardShowcase";
import { FEATURES, GITHUB_REPO_URL, WORKFLOW_STEPS } from "../siteData";

interface HomePageProps {
  isAuthenticated: boolean;
  onNavigate: (path: string) => void;
}

export function HomePage({ isAuthenticated, onNavigate }: HomePageProps) {
  const getStartedTarget = isAuthenticated ? "/app" : "/login";

  return (
    <div className="space-y-20 sm:space-y-24 pb-20">
      {/* B. Hero Section */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 pt-12 sm:pt-16 lg:pt-20">
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-10 lg:gap-8 items-center">
          {/* Left Column */}
          <div className="lg:col-span-5 space-y-6">
            <div className="inline-flex items-center gap-2 px-3 py-1.5 rounded-full bg-blue-500/10 border border-blue-400/25 text-xs font-medium text-sky-200">
              <span className="h-2 w-2 rounded-full bg-emerald-400" />
              Open Source • Self-Hosted • Modern
            </div>

            <h1 className="text-4xl sm:text-5xl xl:text-[54px] font-extrabold tracking-tight text-nx-text leading-[1.08]">
              One Platform.
              <br />
              Complete Infrastructure
              <br />
              <span className="bg-gradient-to-r from-sky-400 via-blue-400 to-purple-400 bg-clip-text text-transparent">
                Control.
              </span>
            </h1>

            <p className="text-sm sm:text-base text-nx-secondary leading-relaxed max-w-xl">
              Automate, monitor and manage your entire IT infrastructure from one intelligent
              platform. NexusOps brings infrastructure automation, remote access and centralized
              operations together.
            </p>

            <div className="flex flex-wrap items-center gap-3 pt-1">
              <a
                href="#features"
                className="inline-flex items-center gap-2 px-5 py-2.5 rounded-full text-sm font-semibold text-white bg-gradient-to-r from-blue-600 to-sky-500 hover:from-blue-500 hover:to-sky-400 shadow-lg shadow-blue-600/25 transition-all"
              >
                <Rocket size={15} />
                Explore Features
                <ArrowRight size={15} />
              </a>

              <button
                type="button"
                onClick={() => onNavigate(getStartedTarget)}
                className="inline-flex items-center gap-2 px-5 py-2.5 rounded-full text-sm font-semibold text-nx-text bg-nx-subtle hover:bg-nx-chip border border-nx hover:border-blue-400/50 transition-all"
              >
                <Play size={14} />
                Get Started
              </button>

              <a
                href={GITHUB_REPO_URL}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-2 px-5 py-2.5 rounded-full text-sm font-semibold text-nx-secondary hover:text-nx-text bg-nx-subtle hover:bg-nx-chip border border-nx transition-all"
              >
                <GitHubIcon size={15} />
                View on GitHub
              </a>
            </div>
          </div>

          {/* Right Column: Large Realistic Dashboard Preview */}
          <div className="lg:col-span-7 min-w-0">
            <DashboardPreview />
          </div>
        </div>
      </section>

      {/* C. Features Section (13 cards) */}
      <section id="features" className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 scroll-mt-24">
        <div className="flex items-center justify-center gap-4 mb-10">
          <span className="h-px w-12 sm:w-28 bg-gradient-to-r from-transparent to-blue-500/40" />
          <h2 className="text-xl sm:text-2xl font-bold text-nx-text text-center">
            Powerful Features for Modern IT Teams
          </h2>
          <span className="h-px w-12 sm:w-28 bg-gradient-to-l from-transparent to-blue-500/40" />
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4">
          {FEATURES.map((feat) => {
            const Icon = feat.icon;
            return (
              <div
                key={feat.id}
                className="group p-5 rounded-2xl bg-nx-surface border border-nx hover:border-blue-400/45 transition-all duration-200 flex flex-col h-full shadow-lg shadow-slate-950/40 hover:-translate-y-0.5"
              >
                <div className="flex items-start justify-between gap-3 mb-3.5">
                  <div className={`p-2.5 rounded-xl border ${feat.accent}`}>
                    <Icon size={20} strokeWidth={1.8} />
                  </div>
                  <span
                    className={`text-[10px] font-medium px-2 py-0.5 rounded-full border ${
                      feat.status === "Available"
                        ? "bg-emerald-500/10 text-emerald-300 border-emerald-500/20"
                        : feat.status === "Gateway Required"
                        ? "bg-amber-500/10 text-amber-300 border-amber-500/20"
                        : "bg-blue-500/10 text-sky-300 border-blue-500/20"
                    }`}
                  >
                    {feat.status}
                  </span>
                </div>
                <h3 className="text-sm font-semibold text-nx-text group-hover:text-sky-300 transition-colors mb-1.5">
                  {feat.title}
                </h3>
                <p className="text-xs text-nx-muted leading-relaxed flex-1">
                  {feat.description}
                </p>
              </div>
            );
          })}
        </div>
      </section>

      {/* D. How NexusOps Works (5 steps) */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="rounded-2xl border border-blue-500/20 bg-nx-subtle p-6 sm:p-8">
          <div className="text-center lg:text-left mb-8">
            <h2 className="text-2xl font-bold text-nx-text">
              How <span className="text-sky-700 dark:text-sky-400">NexusOps</span> Works?
            </h2>
            <p className="text-sm text-nx-muted mt-1">
              Get started in five structured steps from host discovery to audited reporting.
            </p>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 lg:grid-cols-5 gap-6 lg:gap-4 items-start">
            {WORKFLOW_STEPS.map((item, idx) => {
              const Icon = item.icon;
              return (
                <div key={item.step} className="relative flex flex-col items-center text-center space-y-2.5">
                  <div className="flex items-center justify-center w-full relative">
                    <div className="flex flex-col items-center gap-2">
                      <span className="h-6 w-6 rounded-full bg-blue-600 text-white text-xs font-bold flex items-center justify-center shadow-md shadow-blue-600/30">
                        {item.step}
                      </span>
                      <div className="p-3 rounded-xl bg-nx-surface border border-blue-500/25 text-sky-700 dark:text-sky-400">
                        <Icon size={20} />
                      </div>
                    </div>
                    {idx < WORKFLOW_STEPS.length - 1 && (
                      <ArrowRight
                        size={16}
                        className="hidden lg:block absolute -right-4 top-1/2 text-blue-700 dark:text-blue-400/70"
                        aria-hidden="true"
                      />
                    )}
                  </div>
                  <h3 className="text-xs font-semibold text-nx-text">{item.title}</h3>
                  <p className="text-[11px] text-nx-muted leading-relaxed max-w-[200px]">
                    {item.description}
                  </p>
                </div>
              );
            })}
          </div>
        </div>
      </section>

      {/* E. Dashboard Showcase */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 space-y-6">
        <div className="text-center space-y-2">
          <h2 className="text-2xl sm:text-3xl font-bold text-nx-text">
            Explore the Platform Workspace
          </h2>
          <p className="text-sm text-nx-muted max-w-2xl mx-auto">
            Preview the core modules that ship inside the authenticated NexusOps console.
          </p>
        </div>
        <DashboardShowcase />
      </section>

      {/* F. Architecture Section */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 space-y-8">
        <div className="text-center space-y-2">
          <h2 className="text-2xl sm:text-3xl font-bold text-nx-text">
            Clean, Self-Hosted Architecture
          </h2>
          <p className="text-sm text-nx-muted max-w-2xl mx-auto">
            Designed for private LANs and offline environments with explicit protocol separation and
            no required cloud dependencies.
          </p>
        </div>
        <ArchitectureDiagram />
      </section>

      {/* G. Final CTA */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="rounded-3xl bg-gradient-to-r from-blue-700 via-indigo-600 to-purple-700 p-8 sm:p-12 flex flex-col md:flex-row items-center justify-between gap-6 border border-blue-400/30 shadow-2xl shadow-blue-950/50">
          <div className="flex items-start gap-4 text-center md:text-left">
            <div className="hidden sm:flex p-3.5 rounded-2xl bg-white/15 text-nx-text shrink-0">
              <Zap size={28} />
            </div>
            <div className="space-y-2">
              <h2 className="text-2xl sm:text-3xl font-extrabold text-nx-text">
                Ready to Transform Your Infrastructure?
              </h2>
              <p className="text-sm sm:text-base text-blue-100 max-w-xl">
                Bring automation, remote access and infrastructure management into one platform.
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={() => onNavigate(getStartedTarget)}
            className="inline-flex items-center gap-2 px-7 py-3 rounded-full bg-white text-blue-700 hover:bg-blue-50 text-sm font-bold shadow-lg transition-all shrink-0"
          >
            {isAuthenticated ? "Open Dashboard" : "Get Started"}
            <ArrowRight size={16} />
          </button>
        </div>
      </section>
    </div>
  );
}
