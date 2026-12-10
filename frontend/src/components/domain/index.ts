// Shared domain components (FRONTEND-DOMAIN). Stable props for every domain page:
//   <DomainHeader eyebrow title purpose envelopes actions?/> · <DataBadges envelopes/> · <ChartCard …/> · cardState(...states)
//   <KpiTile label value sub? icon? tone? compact?/> · <KpiRow/>
//   <EmptyState/> · <ErrorCard error onRetry? compact?/> · errorHint(e) (plain-word 409s) · <SkeletonBlock/> · <SkeletonKpis/>
//   <EntityChip type id label? link? flag?/> · entityHref(type, id)
//   status chips: Classification · Severity · RiskBand · RiskTier · Health · Lifecycle · ScopeGap · Coa · BatchStatus ·
//     RecallClass · Triage · InvestigationStatus · Meaning · <GdprChip on/>
//   charts: useChartColors() · chartColors(theme) · STATUS · PRODUCT_ORDER · AXIS · GRID · TOOLTIP · <Swatches/> ·
//     <ChartFrame height>{(w) => chart}</ChartFrame> · chartAnim()
//   blast radius: <BlastTiles/> · blastTilesFor(payload) · <StatusBars/> · <CountryTable/> · <BarList/>
//   <SimpleTable rows cols rowKey caption/> · <Drawer open onClose title/> · hooks: useMe() · useWrite() · useInterval()
//   data: worstSource · rowsOf · groupBy · sumOf · flag · splitList · parseJson · parseDrivers · countPairs · median · sameText
//   format: fmtNum · fmtSigned · asShare · fmtShare · fmtInt · fmtCompact · fmtMs · fmtSec · isoDay · fmtDay · fmtMonth ·
//     shortMonth · shortDay · fmtTs · daysBetween · plural · shortToken · labelOf
export { BarList, BlastTiles, CountryTable, StatusBars, blastTilesFor, countryRows, statusPairs, type BlastTile } from "./BlastRadius";
export { ChartCard, DataBadges, DomainHeader, cardState, type ChartCardProps } from "./ChartCard";
export { AXIS, ChartFrame, GRID, PRODUCT_ORDER, STATUS, Swatches, TOOLTIP, chartAnim, chartColors, useChartColors, type ChartColors } from "./chart";
export {
  BatchStatusChip, ClassificationChip, CoaChip, GdprChip, HealthChip, InvestigationStatusChip, LifecycleChip, MeaningChip,
  RecallClassChip, RiskBandChip, RiskTierChip, ScopeGapChip, SeverityChip, TriageChip,
} from "./chips";
export { countPairs, flag, groupBy, listOf, median, parseDrivers, parseJson, rowsOf, sameText, splitList, sumOf, worstSource, type Driver } from "./data";
export { Drawer } from "./Drawer";
export { EntityChip, entityHref, type EntityType } from "./EntityChip";
export {
  asShare, daysBetween, fmtCompact, fmtDay, fmtInt, fmtMonth, fmtMs, fmtNum, fmtSec, fmtShare, fmtSigned, fmtTs, isoDay, labelOf,
  plural, shortDay, shortMonth, shortToken,
} from "./format";
export { useInterval, useMe, useWrite, type Identity, type WriteState } from "./hooks";
export { KpiRow, KpiTile, type KpiTileProps, type KpiTone } from "./KpiTile";
export { EmptyState, ErrorCard, SkeletonBlock, SkeletonKpis, errorHint, type ErrorHint } from "./States";
export { SimpleTable, selectCls, type Col } from "./Table";
