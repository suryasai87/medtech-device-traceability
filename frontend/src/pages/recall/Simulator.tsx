// Recall simulator: paste component, sub-assembly or finished lot ids → POST /api/recall/simulate → the blast radius
// computed live (Lakebase SQL over the lot closure ⋈ device trace) with its compute time. "Open investigation"
// snapshots that scope into a governed investigation (POST /api/recall/investigations) for e-signature.
import { FilePlus2, FlaskConical, Play, Zap } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  BlastTiles, ChartCard, CountryTable, EntityChip, ErrorCard, SimpleTable, StatusBars, blastTilesFor, fmtMs, useWrite,
} from "@/components/domain";
import { sourceMeta } from "@/components/shell/SourcePill";
import { Button, Card, Modal, cx, inputCls } from "@/components/ui";
import { api } from "@/lib/api";
import type { Envelope } from "@/lib/types";
import { asSim, createdId, parseLots, type SimResult } from "./model";
import { DEVICE_COLS } from "./RecallDetail";

const SUGGESTIONS = [
  { lot: "CL-24117", hint: "Li-ion cell lot (supplier SUP-VOLT) behind RCL-2026-007" },
  { lot: "TI-5531", hint: "titanium bar lot accepted under a CoA concession: implant what-if" },
];

export function Simulator({ initial, onOpened }: { initial: string; onOpened: (id: string) => void }) {
  const [text, setText] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(undefined);
  const [res, setRes] = useState<{ sim: SimResult; env: Envelope<unknown>; lots: string[] } | null>(null);
  const [openInv, setOpenInv] = useState(false);
  const lots = parseLots(text);
  const card = useRef<HTMLDivElement>(null);
  const scrolled = useRef(false);

  const run = useCallback(async (ids: string[]) => {
    if (!ids.length) return;
    setBusy(true);
    setError(undefined);
    try {
      const env = await api.post<unknown>("/api/recall/simulate", { lot_ids: ids });
      setRes({ sim: asSim(env.data), env, lots: ids });
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }, []);

  // deep link (?simulate=CL-24117) runs once on arrival, and brings the simulator into view with its result
  useEffect(() => {
    if (!initial) return;
    setText(initial);
    scrolled.current = false;
    void run(parseLots(initial));
  }, [initial, run]);
  useEffect(() => {
    if (!initial || !res || scrolled.current) return;
    scrolled.current = true;
    card.current?.scrollIntoView({ block: "start", behavior: "smooth" });
  }, [initial, res]);

  const add = (lot: string) => setText((t) => (parseLots(t).includes(lot) ? t : [t.trim(), lot].filter(Boolean).join(", ")));
  const sim = res?.sim;
  const src = sourceMeta(res?.env.source);

  return (
    <div ref={card} className="scroll-mt-4">
    <Card title={<span className="inline-flex items-center gap-2"><FlaskConical size={15} aria-hidden /> Recall simulator</span>}
      subtitle="What if this lot is bad? Enter component, sub-assembly or finished lot ids; genealogy finds every affected finished lot and unit, live.">
      <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); void run(lots); }} aria-label="Recall simulator">
        <label htmlFor="sim-lots" className="block text-ui-xs font-semibold uppercase tracking-wide text-muted-foreground">Trigger lot ids</label>
        <textarea id="sim-lots" name="sim-lots" rows={2} value={text} onChange={(e) => setText(e.target.value)} spellCheck={false}
          placeholder="CL-24117, BP-26-0031 …" className={cx(inputCls, "num")} />
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" variant="primary" busy={busy} disabled={!lots.length} data-testid="sim-run"><Play size={13} aria-hidden /> Simulate blast radius</Button>
          <span className="text-ui-xs text-muted-foreground">Try:</span>
          {SUGGESTIONS.map((s) => (
            <button key={s.lot} type="button" onClick={() => add(s.lot)} title={s.hint} data-testid={`suggest-${s.lot}`}
              className="num rounded-md border border-border px-1.5 py-0.5 text-ui-xs hover:border-primary/60 hover:text-foreground">{s.lot}</button>
          ))}
          <span className="text-ui-xs text-muted-foreground">{lots.length} lot{lots.length === 1 ? "" : "s"}</span>
        </div>
      </form>

      {error !== undefined && <div className="mt-3"><ErrorCard error={error} onRetry={() => void run(lots)} title="The simulation failed" /></div>}

      {sim && res && (
        <div className="mt-4 space-y-4" data-testid="sim-result">
          <div className="flex flex-wrap items-center gap-2">
            <span data-testid="compute-ms" className="inline-flex items-center gap-1.5 rounded-full border border-teal/40 bg-teal/10 px-3 py-1 text-ui-xs font-semibold text-teal">
              <Zap size={12} aria-hidden /> blast radius computed in <span className="num">{fmtMs(sim.computeMs)}</span>{res.env.source ? ` · ${src.label}` : ""}
            </span>
            <span className="text-ui-xs text-muted-foreground">from {res.lots.map((l) => <EntityChip key={l} type="lot" id={l} className="mr-1" />)}</span>
            <Button variant="primary" size="sm" className="ml-auto" onClick={() => setOpenInv(true)} data-testid="open-investigation" disabled={!sim.finishedLots.length && !sim.units}>
              <FilePlus2 size={13} aria-hidden /> Open investigation
            </Button>
          </div>
          <BlastTiles tiles={blastTilesFor(sim.raw, { finishedLots: sim.finishedLots.length })} testId="sim-tiles" />
          {sim.finishedLots.length > 0 && (
            <div className="flex flex-wrap items-center gap-1" data-testid="sim-finished-lots">
              <span className="mr-1 text-ui-xs text-muted-foreground">Finished lots:</span>
              {sim.finishedLots.slice(0, 40).map((l) => <EntityChip key={l} type="lot" id={l} />)}
              {sim.finishedLots.length > 40 && <span className="text-ui-xs text-muted-foreground">+{sim.finishedLots.length - 40} more</span>}
            </div>
          )}
          {!sim.finishedLots.length && !sim.units && (
            <p className="text-ui-sm text-muted-foreground" data-testid="sim-empty">No finished lot or unit is downstream of these lots.</p>
          )}
          <div className="grid gap-4 xl:grid-cols-2">
            <div>
              <div className="mb-1.5 text-ui-xs font-semibold uppercase tracking-wide text-muted-foreground">Units by lifecycle status</div>
              <StatusBars byStatus={sim.byStatus} testId="sim-status" />
            </div>
            <div>
              <div className="mb-1.5 text-ui-xs font-semibold uppercase tracking-wide text-muted-foreground">Units by country</div>
              <CountryTable byCountry={sim.byCountry} testId="sim-country" />
            </div>
          </div>
          {sim.devices.length > 0 && (
            <ChartCard title="Affected devices (sample)" envelopes={[res.env]} subtitle="Up to 500 units from the simulation; implant patients appear only as tokens.">
              <SimpleTable rows={sim.devices} cols={DEVICE_COLS.filter((c) => c.key !== "q")} rowKey={(r) => String(r.serial_number)} caption="Simulated affected devices" maxHeight={300} max={500} />
            </ChartCard>
          )}
        </div>
      )}

      <OpenInvestigationDialog open={openInv} lots={res?.lots ?? []} onClose={() => setOpenInv(false)}
        onCreated={(id) => {
          setOpenInv(false);
          onOpened(id);
        }} />
    </Card>
    </div>
  );
}

function OpenInvestigationDialog({ open, lots, onClose, onCreated }: { open: boolean; lots: string[]; onClose: () => void; onCreated: (id: string) => void }) {
  const [title, setTitle] = useState("");
  const [hazard, setHazard] = useState("CLASS_II");
  const [rationale, setRationale] = useState("");
  const [touched, setTouched] = useState(false);
  const w = useWrite();
  const { clear } = w;
  useEffect(() => {
    if (open) {
      setTitle(`Recall investigation: ${lots.join(", ")}`);
      setHazard("CLASS_II");
      setRationale("");
      setTouched(false);
      clear();
    }
  }, [open, lots, clear]);
  const missing = !title.trim() || !rationale.trim();
  const submit = async () => {
    setTouched(true);
    if (missing) return;
    const r = await w.run(
      () => api.post<unknown>("/api/recall/investigations", { title: title.trim(), trigger_lot_ids: lots, hazard_class: hazard, rationale: rationale.trim() }),
      "Investigation opened with a scope snapshot",
    );
    if (r === undefined) return;
    const id = createdId(r.data);
    if (id) onCreated(id);
  };
  return (
    <Modal open={open} onClose={onClose} title="Open a recall investigation"
      footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" onClick={submit} busy={w.busy} data-testid="inv-create">Open investigation</Button></>}>
      <div className="space-y-3 text-ui-sm" data-testid="inv-dialog">
        <p className="text-ui-xs text-muted-foreground">
          The server re-computes the blast radius for <span className="num text-foreground">{lots.join(", ")}</span>, stores it as an immutable scope snapshot with
          a hash, and records you as the creator. Approval later needs a second person (two-person rule). Nothing is written to the QMS.
        </p>
        <div>
          <label htmlFor="inv-title" className="mb-1 block text-ui-xs font-semibold uppercase tracking-wide text-muted-foreground">Title</label>
          <input id="inv-title" name="inv-title" value={title} onChange={(e) => setTitle(e.target.value)} className={inputCls} aria-invalid={touched && !title.trim()} />
        </div>
        <div>
          <label htmlFor="inv-hazard" className="mb-1 block text-ui-xs font-semibold uppercase tracking-wide text-muted-foreground">Proposed hazard class</label>
          <select id="inv-hazard" name="inv-hazard" value={hazard} onChange={(e) => setHazard(e.target.value)} className={inputCls}>
            <option value="CLASS_I">Class I — serious adverse health consequences or death</option>
            <option value="CLASS_II">Class II — temporary or medically reversible consequences</option>
            <option value="CLASS_III">Class III — not likely to cause adverse health consequences</option>
          </select>
        </div>
        <div>
          <label htmlFor="inv-rationale" className="mb-1 block text-ui-xs font-semibold uppercase tracking-wide text-muted-foreground">Rationale (required)</label>
          <textarea id="inv-rationale" name="inv-rationale" rows={3} value={rationale} onChange={(e) => setRationale(e.target.value)} className={inputCls}
            placeholder="The signal or evidence that prompted this investigation" aria-invalid={touched && !rationale.trim()} />
        </div>
        {touched && missing && <p className="text-ui-xs text-destructive" role="alert">A title and a rationale are required.</p>}
        {w.error !== undefined && <ErrorCard error={w.error} compact testId="inv-error" />}
      </div>
    </Modal>
  );
}
