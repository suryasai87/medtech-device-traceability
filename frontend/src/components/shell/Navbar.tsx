import { FlaskConical, Menu, Moon, ShieldCheck, Sun } from "lucide-react";
import { Link } from "react-router-dom";
import { useApi } from "@/lib/api";
import { asObject, str } from "@/lib/safe";
import { useTheme } from "@/lib/theme";
import type { Me } from "@/lib/types";
import { DEFAULT_PATH } from "@/pages/registry";
import SourcePill from "./SourcePill";

/** The product mark: one thread (lava) joining two points, the joint in teal. */
export function ThreadMark({ size = 30 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden className="shrink-0">
      <rect width="32" height="32" rx="8" fill="#0B1B2B" stroke="rgba(255,255,255,0.14)" />
      <path d="M5 22 C10.5 22 10.5 10 16 10 S21.5 22 27 22" stroke="#FF3621" strokeWidth="2.6" fill="none" strokeLinecap="round" />
      <circle cx="5" cy="22" r="2.2" fill="#FF3621" />
      <circle cx="27" cy="22" r="2.2" fill="#FF3621" />
      <circle cx="16" cy="10" r="3" fill="#00C7B7" />
    </svg>
  );
}

export function SyntheticBadge() {
  return (
    <span data-testid="synthetic-badge" title="100% synthetic data: fictional plants, lots, patients and numbers. No PHI / PII."
      className="inline-flex items-center gap-1 whitespace-nowrap rounded-full border border-warning/45 bg-synthetic-bg px-2 py-0.5 text-ui-2xs font-bold uppercase tracking-[0.08em] text-synthetic-fg">
      <FlaskConical size={11} aria-hidden /> Synthetic data
    </span>
  );
}

export default function Navbar({ onOpenMobile }: { onOpenMobile: () => void }) {
  const { theme, toggle } = useTheme();
  const me = useApi<Me>("/api/me");
  const m = asObject(me.data) as Me;
  const email = str(m.email);
  const name = str(m.display_name);
  return (
    <header data-testid="navbar" className="z-30 flex h-14 shrink-0 items-center gap-3 border-b border-border bg-card/80 px-3 backdrop-blur md:px-4">
      <button type="button" onClick={onOpenMobile} aria-label="Open navigation" data-testid="open-mobile-nav"
        className="rounded-md p-1.5 text-muted-foreground hover:bg-accent md:hidden">
        <Menu size={18} aria-hidden />
      </button>
      <Link to={DEFAULT_PATH} className="flex min-w-0 items-center gap-2.5" aria-label="MedTech Device Traceability — How it works" data-testid="product-mark">
        <ThreadMark />
        <span className="flex min-w-0 flex-col leading-none">
          <span className="truncate text-ui-lg font-extrabold tracking-tight">Device Traceability</span>
          <span className="mt-0.5 hidden truncate text-ui-2xs font-semibold uppercase tracking-[0.12em] text-muted-foreground sm:block">MedTech · Quality Intelligence</span>
        </span>
      </Link>
      <div className="ml-auto flex min-w-0 items-center gap-2">
        <span className="hidden sm:inline-flex"><SyntheticBadge /></span>
        <SourcePill />
        <button type="button" onClick={toggle} aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
          data-testid="theme-toggle" className="rounded-md p-1.5 text-muted-foreground hover:bg-accent hover:text-foreground">
          {theme === "dark" ? <Sun size={15} aria-hidden /> : <Moon size={15} aria-hidden />}
        </button>
        {email && (
          <span data-testid="user-email" title={name ? `${name} · ${email}` : email}
            className="hidden max-w-[16rem] items-center gap-1.5 truncate rounded-full border border-border px-2.5 py-1 text-ui-xs text-muted-foreground lg:inline-flex">
            {m.is_admin && <ShieldCheck size={12} className="shrink-0 text-teal" aria-label="App admin" />}
            <span className="truncate">{email}</span>
          </span>
        )}
      </div>
    </header>
  );
}
