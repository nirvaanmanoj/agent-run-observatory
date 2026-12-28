import type { ReactNode } from "react";
import { logOut, start, useApi, useSession } from "./api";
import { BenchmarkPage, BenchmarksPage } from "./pages/BenchmarkPages";
import { DemoPage, DemoRunPage } from "./pages/DemoPages";
import { KeysPage } from "./pages/KeysPage";
import { LoginPage } from "./pages/LoginPage";
import { OverviewPage } from "./pages/OverviewPage";
import { ProjectsPage } from "./pages/ProjectsPage";
import { RunPage } from "./pages/RunPage";
import { RunsPage } from "./pages/RunsPage";
import { Link, matchRoute, useLocation, type Route } from "./router";
import type { Project } from "./types";
import { Notice, useAction } from "./ui";

export function App() {
  const session = useSession();
  const route = matchRoute(useLocation().pathname);
  return (
    <>
      {session.waking && !session.startError && (
        <p role="status" className="bg-button px-4 py-2 text-center text-sm text-white">
          Waking up the server. This can take about a minute…
        </p>
      )}
      {route.page === "demo" ? (
        <DemoPage />
      ) : route.page === "demoRun" ? (
        <DemoRunPage key={route.run} id={route.run} />
      ) : session.status === "signedIn" ? (
        <Dashboard />
      ) : session.status === "signedOut" ? (
        <LoginPage />
      ) : (
        <main className="mx-auto max-w-sm space-y-3 px-4 py-16">
          <h1 className="text-2xl font-semibold">Agent Run Observatory</h1>
          {session.startError ? (
            <>
              <Notice>{session.startError}</Notice>
              <button className="button" onClick={() => void start()}>
                Try again
              </button>
            </>
          ) : (
            <p className="text-sm text-muted">Connecting…</p>
          )}
        </main>
      )}
    </>
  );
}

function Dashboard() {
  const route = matchRoute(useLocation().pathname);
  const { busy, error, run } = useAction();
  return (
    <div className="mx-auto max-w-5xl px-4 pb-16">
      <header className="flex items-center justify-between gap-3 py-4">
        <Link to="/" className="font-semibold">
          Agent Run Observatory
        </Link>
        <button className="button" disabled={busy} onClick={() => void run(logOut)}>
          Log out
        </button>
      </header>
      {error && <Notice>{error}</Notice>}
      {"project" in route && <ProjectNavigation route={route} />}
      <main className="space-y-6">
        <Page route={route} />
      </main>
    </div>
  );
}

function Page({ route }: { route: Route }): ReactNode {
  switch (route.page) {
    case "projects":
      return <ProjectsPage />;
    case "overview":
      return <OverviewPage project={route.project} />;
    case "runs":
      return <RunsPage project={route.project} />;
    case "run":
      return <RunPage key={route.run} project={route.project} id={route.run} />;
    case "keys":
      return <KeysPage key={route.project} project={route.project} />;
    case "benchmarks":
      return <BenchmarksPage project={route.project} />;
    case "benchmark":
      return <BenchmarkPage key={route.benchmark} project={route.project} id={route.benchmark} />;
    default: // the demo pages need no login, so App shows them
      return (
        <p>
          This page does not exist.{" "}
          <Link to="/" className="link">
            Go to your projects
          </Link>
        </p>
      );
  }
}

function ProjectNavigation({ route }: { route: Extract<Route, { project: string }> }) {
  const base = `/projects/${route.project}`;
  const project = useApi<Project>(base);
  const tab = (to: string, label: string, current: boolean) => (
    <Link
      to={to}
      current={current}
      className={`border-b-2 pb-2 ${current ? "border-accent font-medium" : "border-transparent text-muted"}`}
    >
      {label}
    </Link>
  );
  return (
    <nav aria-label="Project" className="mb-6 border-b border-line text-sm">
      <p className="mb-2 truncate text-muted">{project.data?.name ?? "\u00a0"}</p>
      <div className="flex gap-5 overflow-x-auto whitespace-nowrap">
        {tab(base, "Overview", route.page === "overview")}
        {tab(`${base}/runs`, "Runs", route.page === "runs" || route.page === "run")}
        {tab(`${base}/benchmarks`, "Benchmarks", route.page.startsWith("benchmark"))}
        {tab(`${base}/keys`, "API keys", route.page === "keys")}
      </div>
    </nav>
  );
}
