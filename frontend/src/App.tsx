import { Suspense } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import ErrorBoundary from "@/components/ErrorBoundary";
import Shell from "@/components/shell/Shell";
import { Loading } from "@/components/ui";
import { useRenderFlags } from "@/lib/renderMode";
import { DEFAULT_PATH, PAGES, type PageDef } from "@/pages/registry";

function PageRoute({ page }: { page: PageDef }) {
  const loc = useLocation();
  const Comp = page.element;
  return (
    <ErrorBoundary label={page.title ?? page.label} resetKey={loc.pathname}>
      <Suspense fallback={<Loading label={`Loading ${page.label}…`} className="mt-6" />}>
        <Comp />
      </Suspense>
    </ErrorBoundary>
  );
}

/** Redirect to the default page, keeping the query string (render-mode flags survive `/` → `/architecture`). */
function ToDefault() {
  const { search } = useLocation();
  return <Navigate to={`${DEFAULT_PATH}${search}`} replace />;
}

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/" element={<ToDefault />} />
      {PAGES.map((p) => (
        <Route key={p.path} path={p.path} element={<PageRoute page={p} />} />
      ))}
      <Route path="*" element={<ToDefault />} />
    </Routes>
  );
}

export default function App() {
  const flags = useRenderFlags();
  // ?chrome=0: the page alone, full viewport (screenshots / GIF capture) — no navbar, no sidebar.
  if (!flags.chrome) return <div className="relative h-screen overflow-hidden bg-background text-foreground" data-testid="chromeless"><AppRoutes /></div>;
  return (
    <Shell>
      <AppRoutes />
    </Shell>
  );
}
