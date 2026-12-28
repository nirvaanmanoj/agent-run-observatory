/** A very small router: the address bar is the state, so links, reload and Back all work. */
import { useSyncExternalStore, type MouseEvent, type ReactNode } from "react";

const listeners = new Set<() => void>();
const notify = () => listeners.forEach((listener) => listener());

function subscribe(listener: () => void) {
  listeners.add(listener);
  window.addEventListener("popstate", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("popstate", listener);
  };
}

export function useLocation(): URL {
  return new URL(useSyncExternalStore(subscribe, () => window.location.href));
}

export function navigate(to: string) {
  window.history.pushState(null, "", to);
  window.scrollTo(0, 0);
  notify();
}

interface LinkProps {
  to: string;
  className?: string;
  current?: boolean;
  children: ReactNode;
}

export function Link({ to, className, current, children }: LinkProps) {
  const follow = (event: MouseEvent) => {
    // Leave "open in a new tab" and similar clicks to the browser.
    if (event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    navigate(to);
  };
  return (
    <a href={to} onClick={follow} className={className} aria-current={current ? "page" : undefined}>
      {children}
    </a>
  );
}

const ID = "[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}";
const DEMO = new RegExp(`^/demo(?:/runs/(${ID}))?/?$`);
const PROJECT = new RegExp(`^/projects/(${ID})(?:/(runs|keys|benchmarks))?(?:/(${ID}))?/?$`);

export type Route =
  | { page: "projects" | "notFound" | "demo" }
  | { page: "demoRun"; run: string }
  | { page: "overview" | "runs" | "keys" | "benchmarks"; project: string }
  | { page: "run"; project: string; run: string }
  | { page: "benchmark"; project: string; benchmark: string };

/** Only real IDs match, so nothing else from the address bar can reach an API path. */
export function matchRoute(path: string): Route {
  if (path === "/") return { page: "projects" };
  const demo = DEMO.exec(path);
  if (demo) return demo[1] ? { page: "demoRun", run: demo[1] } : { page: "demo" };
  const [, project, section, id] = PROJECT.exec(path) ?? [];
  if (!project) return { page: "notFound" };
  if (id) {
    if (section === "runs") return { page: "run", project, run: id };
    if (section === "benchmarks") return { page: "benchmark", project, benchmark: id };
    return { page: "notFound" };
  }
  if (section === "runs" || section === "keys" || section === "benchmarks") {
    return { page: section, project };
  }
  return { page: "overview", project };
}
