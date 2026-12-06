/** learning-path.test.ts - the Learning Path's route map and stages come from one data file
 * (src/data/learning-path.ts), and that file agrees with the page around it. */
import { existsSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { LEARNING_CAPSTONE, LEARNING_STAGES, inlineCodeHtml, stageTime, stageTimeLabel } from "../../src/data/learning-path";

const siteRoot = resolve(import.meta.dirname, "..", "..");
const docs = join(siteRoot, "src", "content", "docs");
const page = readFileSync(join(docs, "learn", "index.mdx"), "utf8");
const slug = (heading: string) => heading.trim().toLowerCase().replace(/[^\p{L}\p{N}\s-]/gu, "").trim().replace(/\s+/g, "-");

describe("the Learning Path", () => {
  it("draws one stage per stage heading, in the page's order, each rendered under its heading", () => {
    const headings = [...page.matchAll(/^## (Stage (\d): (.+))$/gm)];
    expect(headings.map((match) => Number(match[2]))).toEqual(LEARNING_STAGES.map((stage) => stage.number));
    for (const [, heading, number, name] of headings) {
      const stage = LEARNING_STAGES.find((candidate) => candidate.number === Number(number))!;
      expect(stage.id).toBe(slug(heading));
      expect(stage.name).toBe(name);
      const after = page.slice(page.indexOf(`## ${heading}`)).split("\n").slice(1).join("\n").trimStart();
      expect(after.startsWith(`<LearningStage stage={${number}} />`), heading).toBe(true);
    }
    expect(page).toContain("<LearningRoute />");
    expect(page.indexOf("<LearningRoute />")).toBeLessThan(page.indexOf("## Stage 1:"));
  });

  it("links every module to a page this site has", () => {
    const generated = /^reference\//; // generated at build time; the link audit checks them
    for (const stage of LEARNING_STAGES) {
      for (const module of stage.modules) {
        expect(module.href, module.label).toMatch(/^[a-z0-9-]+(?:\/[a-z0-9-]+)*\/(?:#[a-z0-9-]+)?$/);
        if (generated.test(module.href)) continue;
        const path = module.href.replace(/#.*$/, "").replace(/\/$/, "");
        const found = [".md", ".mdx", "/index.md", "/index.mdx"].some((suffix) => existsSync(join(docs, `${path}${suffix}`)));
        expect(found, `${stage.name}: ${module.href}`).toBe(true);
      }
    }
  });

  it("adds up to the total the page states", () => {
    const stated = /time: (\d+)–(\d+) hours total/.exec(page);
    expect(stated).not.toBeNull();
    const total = LEARNING_STAGES.reduce((sum, stage) => sum + stageTime(stage).minutes, 0);
    expect(total).toBeGreaterThanOrEqual(Number(stated![1]) * 60);
    expect(total).toBeLessThanOrEqual(Number(stated![2]) * 60);
    expect(LEARNING_STAGES.map(stageTimeLabel)).toEqual(["50 min", "63 min", "47 min", "55 min + a lookup"]);
  });

  it("counts the capstone's tasks from the capstone itself, and links its heading", () => {
    const capstone = page.slice(page.indexOf('<div class="ca-capstone">'), page.indexOf("</div>", page.indexOf('<div class="ca-capstone">')));
    expect((capstone.match(/<li>/g) ?? []).length).toBe(LEARNING_CAPSTONE.tasks);
    const heading = /^## (.*capstone)$/im.exec(page);
    expect(heading).not.toBeNull();
    expect(LEARNING_CAPSTONE.id).toBe(slug(heading![1]));
  });

  it("keeps the page's promise that the docs store no progress", () => {
    expect(page).toContain("does not create an account, import progress, or store completion state");
    for (const file of ["LearningRoute.astro", "LearningStage.astro"]) {
      const source = readFileSync(join(siteRoot, "src", "components", file), "utf8");
      expect(source, file).not.toMatch(/localStorage|sessionStorage|indexedDB|document\.cookie|<script/);
    }
  });

  it("renders only code as markup in its text", () => {
    expect(inlineCodeHtml("Run `$ca-status` <now> & \"then\"")).toBe('Run <code>$ca-status</code> &lt;now&gt; &amp; &quot;then&quot;');
  });
});
