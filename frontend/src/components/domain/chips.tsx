// Status / classification chips for the domain vocabulary (CONTRACT §6). Every chip pairs its colour with an icon and
// a text label (status colour never carries meaning alone) and renders a neutral chip for unknown values.
import {
  AlertOctagon, AlertTriangle, BadgeCheck, Ban, CircleDashed, CircleDot, Cpu, FileSignature, Gauge, Globe2, Layers,
  PackageCheck, ShieldAlert, ShieldCheck, Shuffle, type LucideIcon,
} from "lucide-react";
import { Chip, type Tone } from "@/components/ui";
import { str } from "@/lib/safe";
import { labelOf } from "./format";

interface Def { label: string; tone: Tone; icon: LucideIcon; title?: string }

function make(defs: Record<string, Def>, testId: string, fallbackIcon: LucideIcon = CircleDot) {
  return function StatusChip({ value, className }: { value: unknown; className?: string }) {
    const v = str(value).toUpperCase();
    if (!v) return null;
    const d = defs[v] ?? { label: labelOf(v), tone: "neutral" as Tone, icon: fallbackIcon };
    const Icon = d.icon;
    return (
      <Chip tone={d.tone} className={className} title={d.title ?? d.label} icon={<Icon size={11} aria-hidden />}>
        <span data-testid={testId} data-value={v}>{d.label}</span>
      </Chip>
    );
  };
}

/** Complaint-signal classification (gold_complaint_signals.classification). */
export const ClassificationChip = make({
  LOT_RELATED: { label: "Lot-related", tone: "lava", icon: Layers, title: "Complaints concentrate in a few lots: suspected manufacturing / component cause" },
  FIRMWARE_RELATED: { label: "Firmware-related", tone: "info", icon: Cpu, title: "Complaints concentrate in one firmware version across many lots" },
  DIFFUSE: { label: "Diffuse", tone: "warning", icon: Shuffle, title: "No lot or firmware concentration" },
  NONE: { label: "No signal", tone: "neutral", icon: CircleDashed },
}, "classification-chip");

/** Alert severity / risk band (HIGH | MEDIUM | LOW). */
export const SeverityChip = make({
  HIGH: { label: "High", tone: "danger", icon: AlertOctagon },
  MEDIUM: { label: "Medium", tone: "warning", icon: AlertTriangle },
  LOW: { label: "Low", tone: "neutral", icon: CircleDot },
}, "severity-chip");

export const RiskBandChip = make({
  HIGH: { label: "High risk", tone: "danger", icon: AlertOctagon },
  MEDIUM: { label: "Medium risk", tone: "warning", icon: AlertTriangle },
  LOW: { label: "Low risk", tone: "neutral", icon: CircleDot },
}, "risk-chip");

/** Supplier risk tier. */
export const RiskTierChip = make({
  HIGH: { label: "High", tone: "danger", icon: AlertOctagon },
  MEDIUM: { label: "Medium", tone: "warning", icon: AlertTriangle },
  LOW: { label: "Low", tone: "success", icon: ShieldCheck },
}, "tier-chip");

/** Device health (gold_device_trace.health_status). */
export const HealthChip = make({
  OK: { label: "OK", tone: "success", icon: ShieldCheck },
  WATCH: { label: "Watch", tone: "warning", icon: AlertTriangle },
  ALERT: { label: "Alert", tone: "danger", icon: AlertOctagon },
  NO_DATA: { label: "No telemetry", tone: "neutral", icon: CircleDashed },
}, "health-chip");

/** Device lifecycle status. */
export const LifecycleChip = make({
  IN_DC: { label: "In DC", tone: "neutral", icon: PackageCheck },
  SHIPPED: { label: "Shipped", tone: "azure", icon: PackageCheck },
  INSTALLED: { label: "Installed", tone: "teal", icon: Gauge },
  IMPLANTED: { label: "Implanted", tone: "primary", icon: Gauge },
  RETURNED: { label: "Returned", tone: "warning", icon: Shuffle },
  SCRAPPED: { label: "Scrapped", tone: "neutral", icon: Ban },
}, "lifecycle-chip");

/** Recall scope gap (gold_recall_scope.scope_gap). */
export const ScopeGapChip = make({
  MATCH: { label: "In both scopes", tone: "success", icon: BadgeCheck },
  MISSED_BY_QMS: { label: "Missed by QMS scope", tone: "danger", icon: ShieldAlert, title: "Genealogy links this lot to the trigger, but the QMS-declared recall scope does not include it" },
  OVER_SCOPED: { label: "Over-scoped", tone: "warning", icon: AlertTriangle, title: "In the QMS scope but not linked to the trigger by genealogy" },
}, "scope-gap-chip");

/** Supplier CoA result on a lot. */
export const CoaChip = make({
  PASS: { label: "CoA pass", tone: "success", icon: BadgeCheck },
  FAIL: { label: "CoA fail", tone: "danger", icon: AlertOctagon },
  CONCESSION: { label: "CoA concession", tone: "warning", icon: AlertTriangle, title: "Accepted under a deviation although a characteristic was out of specification" },
  NA: { label: "No CoA", tone: "neutral", icon: CircleDashed },
}, "coa-chip");

/** SAP batch status. */
export const BatchStatusChip = make({
  UNRESTRICTED: { label: "Unrestricted", tone: "neutral", icon: CircleDot },
  QUALITY_HOLD: { label: "Quality hold", tone: "warning", icon: ShieldAlert },
  BLOCKED: { label: "Blocked", tone: "danger", icon: Ban },
}, "batch-chip");

/** Recall classification. */
export const RecallClassChip = make({
  CLASS_I: { label: "Class I", tone: "danger", icon: AlertOctagon },
  CLASS_II: { label: "Class II", tone: "warning", icon: AlertTriangle },
  CLASS_III: { label: "Class III", tone: "neutral", icon: CircleDot },
}, "recall-class-chip");

/** Alert triage decision. */
export const TriageChip = make({
  ACKNOWLEDGE: { label: "Acknowledged", tone: "info", icon: BadgeCheck },
  ESCALATE_COMPLAINT: { label: "Escalated to complaint", tone: "danger", icon: AlertOctagon },
  DISMISS_FALSE_POSITIVE: { label: "Dismissed (false positive)", tone: "neutral", icon: Ban },
}, "triage-chip");

/** Investigation status. */
export const InvestigationStatusChip = make({
  DRAFT: { label: "Draft", tone: "neutral", icon: CircleDashed },
  IN_REVIEW: { label: "In review", tone: "info", icon: FileSignature },
  APPROVED: { label: "Approved", tone: "success", icon: BadgeCheck },
  REJECTED: { label: "Rejected", tone: "danger", icon: Ban },
}, "investigation-status-chip");

/** Signature meaning (21 CFR Part 11-style e-signature). */
export const MeaningChip = make({
  REVIEWED: { label: "Reviewed", tone: "info", icon: FileSignature },
  APPROVED: { label: "Approved", tone: "success", icon: BadgeCheck },
  REJECTED: { label: "Rejected", tone: "danger", icon: Ban },
}, "meaning-chip");

/** GDPR scope marker (EEA + UK GDPR + Swiss FADP). */
export function GdprChip({ on }: { on: boolean }) {
  if (!on) return null;
  return (
    <Chip tone="azure" title="GDPR scope: EEA, UK GDPR or Swiss FADP — contact data is masked and erasure requests apply" icon={<Globe2 size={11} aria-hidden />}>
      <span data-testid="gdpr-chip">GDPR</span>
    </Chip>
  );
}
