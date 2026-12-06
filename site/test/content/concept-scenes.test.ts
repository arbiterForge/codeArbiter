/** concept-scenes.test.ts - each concept page opens with a scene from the machine's own scenarios,
 * and the scene is about the parts that page explains. */
import { readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { buildLaneScene, buildScenarioScene, routeSceneInput } from "../../scripts/scenes/route-scene";

const siteRoot = resolve(import.meta.dirname, "..", "..");
const docs = join(siteRoot, "src", "content", "docs");
const map = JSON.parse(readFileSync(join(siteRoot, "src", "data", "machine-map.json"), "utf8")) as { pages: Record<string, string[]> };
const input = routeSceneInput();

/** Every concept page that opens with a scene, and the scene it opens with. */
const PAGES: Record<string, string> = {
  concepts: "tour-why-gates",
  "concepts/gated-lanes": "tour-feature",
  "concepts/test-first": "tour-fix",
  "concepts/auditability": "fault-trim-log",
  "concepts/adrs": "tour-decisions",
  "concepts/smarts": "tour-sprint",
  "concepts/provenance-drift": "tour-memory",
  "concepts/jit-context-injection": "tour-read-pointer",
  "concepts/persona-and-context": "tour-review",
  "concepts/checkpoints": "lane:ca-checkpoint",
};

const sceneTag = /<ConceptScene\s+(scenario|lane)="([^"]+)"(?:\s+lead="([^"]+)")?\s*\/>/g;
// The provenance page shows why memory lives in the repository rather than a drift check, and a
// lead sentence above its scene says how the two connect. Its own scenario waits for the records
// audit, because the page follows the Markdown record format while new projects default to HTML.
const LEAD_PAGES = ["concepts/provenance-drift"];

describe("concept scenes", () => {
  it("open each listed concept page, once, before its first section", () => {
    for (const [id, expected] of Object.entries(PAGES)) {
      const source = readFileSync(join(docs, `${id}.mdx`), "utf8");
      const tags = [...source.matchAll(sceneTag)];
      expect(tags, id).toHaveLength(1);
      const [, kind, value, lead] = tags[0];
      expect(kind === "lane" ? `lane:${value}` : value, id).toBe(expected);
      expect(Boolean(lead), `${id} lead`).toBe(LEAD_PAGES.includes(id));
      const body = source.slice(source.indexOf("\n---\n", 4) + 5);
      expect(body.indexOf("<ConceptScene"), id).toBeLessThan(body.search(/^## /m));
    }
  });

  it("name the part each step happens at, in the reading path a screen reader and print get", () => {
    for (const expected of Object.values(PAGES)) {
      const scene = expected.startsWith("lane:") ? buildLaneScene(expected.slice(5), input) : buildScenarioScene(expected, input);
      for (const step of scene.steps) {
        const node = scene.nodes.find((candidate) => candidate.id === step.focus);
        expect(node?.label, `${expected} ${step.id}`).toBeTruthy();
      }
    }
    // SceneStage prints that label in an "At" line unless the step is titled with it. The browser
    // spec checks both cases in built pages: a scenario in which every step has an "At" line, and
    // a lane whose steps, titled with their parts, have none.
    const stage = readFileSync(join(siteRoot, "src", "components", "SceneStage.astro"), "utf8");
    expect(stage).toContain("ca-scene__step-at");
  });

  it("are about the parts each page explains", () => {
    // The concepts index has no machine-map entry, because it introduces the whole machine rather
    // than some of its parts. Its scene, tour-why-gates, is the one page this check skips.
    const unmapped = Object.keys(PAGES).filter((id) => !map.pages[id]);
    expect(unmapped).toEqual(["concepts"]);
    for (const [id, expected] of Object.entries(PAGES)) {
      const mapped = map.pages[id];
      if (!mapped) continue;
      const scene = expected.startsWith("lane:") ? buildLaneScene(expected.slice(5), input) : buildScenarioScene(expected, input);
      const shared = scene.nodes.map((node) => node.part).filter((part) => mapped.includes(part));
      expect(shared.length, `${id} shares no part with ${expected}`).toBeGreaterThan(0);
    }
  });
});
