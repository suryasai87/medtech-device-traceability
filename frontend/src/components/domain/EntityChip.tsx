// Entity chip: a key of the traceability thread (serial, lot, recall, CAPA, supplier, complaint, firmware, patient
// token) in mono type with an icon. Serials link to Device Trace, lots to Lot Genealogy, recalls to Recall Impact.
// Patients only ever appear as their keyed-hash token.
import {
  Barcode, Building2, ClipboardCheck, Cpu, FileWarning, Hash, Package, ShieldAlert, UserRound, type LucideIcon,
} from "lucide-react";
import { Link } from "react-router-dom";
import { cx } from "@/components/ui";
import { shortToken } from "./format";

export type EntityType = "serial" | "lot" | "recall" | "capa" | "supplier" | "complaint" | "firmware" | "patient" | "other";

const ICON: Record<EntityType, LucideIcon> = {
  serial: Barcode, lot: Package, recall: ShieldAlert, capa: ClipboardCheck, supplier: Building2, complaint: FileWarning,
  firmware: Cpu, patient: UserRound, other: Hash,
};

export function entityHref(type: EntityType, id: string): string | null {
  if (!id) return null;
  if (type === "serial") return `/trace?serial=${encodeURIComponent(id)}`;
  if (type === "lot") return `/genealogy?lot=${encodeURIComponent(id)}`;
  if (type === "recall") return `/recall?recall=${encodeURIComponent(id)}`;
  return null;
}

export function EntityChip({ type, id, label, link = true, flag, className }: {
  type: EntityType; id: string; label?: string; link?: boolean; flag?: string | null; className?: string;
}) {
  const Icon = ICON[type] ?? Hash;
  const href = link ? entityHref(type, id) : null;
  const text = label ?? (type === "patient" ? shortToken(id) : id);
  const body = (
    <>
      <Icon size={11} aria-hidden className="shrink-0 opacity-80" />
      <span className="num truncate">{text}</span>
      {flag && <span className="rounded bg-lava/20 px-1 text-ui-2xs font-bold text-lava">{flag}</span>}
    </>
  );
  const cls = cx(
    "inline-flex max-w-full items-center gap-1 whitespace-nowrap rounded-md border px-1.5 py-0.5 text-ui-xs font-medium",
    flag ? "border-lava/40 bg-lava/10" : "border-border bg-background/50",
    href && "hover:border-primary/60 hover:bg-primary/10",
    className,
  );
  const title = type === "patient" ? `Patient token ${id} (keyed hash; no patient identity is stored in the app)` : id;
  if (href) {
    return <Link to={href} className={cls} data-testid="entity-chip" data-entity={type} data-id={id} title={title}>{body}</Link>;
  }
  return <span className={cls} data-testid="entity-chip" data-entity={type} data-id={id} title={title}>{body}</span>;
}
