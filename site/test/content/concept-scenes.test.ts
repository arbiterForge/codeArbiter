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
  "concepts/jit-context-injection": "fault-forget",
  "concepts/persona-and-context": "tour-review",
  "concepts/checkpoints": "lane:ca-checkpoint",
};

const sceneTag = /<ConceptScene\s+(scenario|lane)="([^"]+)"\s*\/>/g;

describe("concept scenes", () => {
  it("open each listed concept page, once, before its first section", () => {
    for (const [id, expected] of Object.entries(PAGES)) {
      const source = readFileSync(join(docs, `${id}.mdx`), "utf8");
      const tags = [...source.matchAll(sceneTag)];
      expect(tags, id).toHaveLength(1);
      const [, kind, value] = tags[0];
      expect(kind === "lane" ? `lane:${value}` : value, id).toBe(expected);
      const body = source.slice(source.indexOf("\n---\n", 4) + 5);
      expect(body.indexOf("<ConceptScene"), id).toBeLessThan(body.search(/^## /m));
    }
  });

  it("are about the parts each page explains", () => {
    for (const [id, expected] of Object.entries(PAGES)) {
      const mapped = map.pages[id];
      if (!mapped) continue;
      const scene = expected.startsWith("lane:") ? buildLaneScene(expected.slice(5), input) : buildScenarioScene(expected, input);
      const shared = scene.nodes.map((node) => node.part).filter((part) => mapped.includes(part));
      expect(shared.length, `${id} shares no part with ${expected}`).toBeGreaterThan(0);
    }
  });
});
