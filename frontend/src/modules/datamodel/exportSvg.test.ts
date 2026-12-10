import { describe, expect, it } from "vitest";
import fixture from "./__fixtures__/data-model.json";
import { mockRaster } from "./__fixtures__/raster";
import { toErModel } from "./adapter";
import { logosUsed, renderErSvg, svgToPngBlob } from "./exportSvg";
import { layoutEr } from "./layout";
import { LEVELS } from "./types";

const model = toErModel(fixture);

describe("SVG / PNG export", () => {
  it("every level renders a standalone, well-formed SVG naming its content", () => {
    for (const level of LEVELS) {
      const svg = renderErSvg(layoutEr(model, level), model);
      const doc = new DOMParser().parseFromString(svg, "image/svg+xml");
      expect(doc.getElementsByTagName("parsererror"), level).toHaveLength(0);
      expect(/viewBox="0 0 [\d.]+ [\d.]+"/.test(svg)).toBe(true);
    }
    const arch = renderErSvg(layoutEr(model, "architecture"), model);
    for (const n of ["SAP ERP", "Salesforce", "IoT devices", "QMS", "Lakebase · mdt_ops", "This app"]) expect(arch).toContain(n);
    expect(logosUsed(layoutEr(model, "architecture"))).toEqual(expect.arrayContaining(["databricks", "unity-catalog", "lakebase", "mlflow"]));
  });

  it("rasterises at 2× the viewBox", async () => {
    const { sizes } = mockRaster();
    const svg = renderErSvg(layoutEr(model, "domain"), model);
    const [, vw, vh] = /viewBox="0 0 ([\d.]+) ([\d.]+)"/.exec(svg)!.map(Number);
    const blob = await svgToPngBlob(svg, 2);
    expect(blob.type).toBe("image/png");
    expect(sizes[0]).toEqual([Math.round(vw * 2), Math.round(vh * 2)]);
  });
});
