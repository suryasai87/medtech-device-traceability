// /trace — Device Trace (CONTRACT §11 page 3): search by serial (prefix), GS1 UDI string or lot id → one device's
// digital thread. A UDI goes straight to GET /api/trace/device/{udi} (the server parses it); anything else searches
// GET /api/trace/search and opens the device when the match is unambiguous. Deep links: ?serial=… and ?q=….
import { Barcode, Search } from "lucide-react";
import { useEffect, useMemo, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import {
  ChartCard, DomainHeader, EntityChip, ErrorCard, LifecycleChip, SimpleTable, SkeletonBlock, listOf,
} from "@/components/domain";
import { Button, Card, inputCls } from "@/components/ui";
import { ApiError, qs, useApi } from "@/lib/api";
import { str } from "@/lib/safe";
import type { Row } from "@/lib/types";
import { DeviceView } from "./DeviceView";
import { asTrace, isUdi } from "./model";

const EXAMPLES = [
  { q: "FL-IP400-26-0143", hint: "an IP400 lot built from cell lot CL-24117" },
  { q: "FL-VT3-26-0018", hint: "the VT3 lot the QMS recall scope missed" },
];

export default function DeviceTrace() {
  const [params, setParams] = useSearchParams();
  const serial = params.get("serial") ?? "";
  const q = params.get("q") ?? "";
  const [text, setText] = useState(serial || q);
  useEffect(() => {
    setText(serial || q);
  }, [serial, q]);

  const search = useApi<unknown>(q && !serial ? `/api/trace/search${qs({ q })}` : null);
  const results = useMemo(() => listOf(search.data, "results"), [search.data]);
  const dev = useApi<unknown>(serial ? `/api/trace/device/${encodeURIComponent(serial)}` : null);
  const trace = useMemo(() => (dev.data !== undefined ? asTrace(dev.data) : undefined), [dev.data]);

  // open the device when the search is unambiguous (one hit, or an exact serial match)
  useEffect(() => {
    if (!q || serial || search.loading || search.data === undefined) return;
    const exact = results.find((r) => str(r.serial_number).toLowerCase() === q.trim().toLowerCase());
    const pick = exact ?? (results.length === 1 ? results[0] : undefined);
    if (pick) setParams({ serial: str(pick.serial_number) }, { replace: true });
  }, [q, serial, results, search.loading, search.data, setParams]);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const v = text.trim();
    if (!v) return;
    setParams(isUdi(v) ? { serial: v } : { q: v });
  };

  const notFound = dev.error instanceof ApiError && dev.error.status === 404;

  return (
    <div className="space-y-5" data-testid="page-trace">
      <DomainHeader eyebrow="Traceability" title="Device Trace" envelopes={[search.envelope, dev.envelope]}
        purpose="Trace any unit in real time: serial or GS1 UDI → components and lots → plant → shipment → customer → install or implant → telemetry → complaints → recalls." />

      <Card>
        <form onSubmit={submit} className="flex flex-wrap items-end gap-2" role="search" aria-label="Find a device">
          <div className="min-w-[260px] flex-1">
            <label htmlFor="trace-q" className="mb-1 block text-ui-xs font-semibold uppercase tracking-wide text-muted-foreground">Serial, GS1 UDI or lot</label>
            <div className="relative">
              <Barcode size={15} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground" aria-hidden />
              <input id="trace-q" name="trace-q" value={text} onChange={(e) => setText(e.target.value)} autoComplete="off" spellCheck={false}
                placeholder="IP400-26… · (01)0085…(21)… · FL-IP400-26-0143" className={`${inputCls} num pl-9`} />
            </div>
          </div>
          <Button type="submit" variant="primary" disabled={!text.trim()}><Search size={14} aria-hidden /> Trace</Button>
        </form>
        <div className="mt-2 flex flex-wrap items-center gap-2 text-ui-xs text-muted-foreground">
          <span>Examples:</span>
          {EXAMPLES.map((x) => (
            <button key={x.q} type="button" onClick={() => setParams({ q: x.q })} title={x.hint}
              className="num rounded-md border border-border px-1.5 py-0.5 hover:border-primary/60 hover:text-foreground">{x.q}</button>
          ))}
          <span>· or paste a full UDI such as <span className="num">(01)…(11)…(17)…(10)…(21)…</span></span>
        </div>
      </Card>

      {q && !serial && (
        <ChartCard title={`Matches for "${q}"`} subtitle="Up to 20 units by serial prefix, UDI or lot. Pick one to open its thread."
          envelopes={[search.envelope]} loading={search.loading} error={search.error} onRetry={search.reload}
          empty={!results.length} emptyTitle="No device matches" emptyHint="Check the serial, paste the full UDI, or search a finished lot id."
          testId="trace-results">
          {results.length > 0 && (
            <SimpleTable rows={results} caption="Device search results" rowKey={(r) => str(r.serial_number)} rowTestId={(r) => `result-${str(r.serial_number)}`}
              onRowClick={(r) => setParams({ serial: str(r.serial_number) })}
              cols={[
                { key: "s", header: "Serial", render: (r: Row) => <button type="button" className="num font-semibold text-primary hover:underline" onClick={(e) => { e.stopPropagation(); setParams({ serial: str(r.serial_number) }); }}>{str(r.serial_number)}</button> },
                { key: "p", header: "Product", render: (r: Row) => <span className="num">{str(r.product_code)}</span> },
                { key: "l", header: "Finished lot", render: (r: Row) => <EntityChip type="lot" id={str(r.finished_lot_id)} /> },
                { key: "st", header: "Status", render: (r: Row) => <LifecycleChip value={r.lifecycle_status} /> },
                { key: "c", header: "Country", render: (r: Row) => <span className="num">{str(r.country_code, "—")}</span> },
              ]} />
          )}
        </ChartCard>
      )}

      {serial && dev.loading && !trace && <SkeletonBlock height={320} />}
      {serial && dev.error !== undefined && !trace && (
        <ErrorCard error={dev.error} onRetry={notFound ? undefined : dev.reload}
          title={notFound ? `No device found for "${serial}"` : "Could not load this device"} />
      )}
      {trace && <DeviceView t={trace} envelope={dev.envelope} />}

      {!q && !serial && (
        <p className="text-ui-sm text-muted-foreground" data-testid="trace-idle">
          Enter a serial number, scan or paste a GS1 UDI, or search a lot to see the unit's full digital thread.
        </p>
      )}
    </div>
  );
}
