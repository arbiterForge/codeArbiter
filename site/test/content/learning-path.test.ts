/** learning-path.test.ts - the Learning Path's route map and stages come from one data file
 * (src/data/learning-path.ts), and that file agrees with the page around it. */
import { existsSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { LEARNING_CAPSTONE, LEARNING_STAGES, hoursLabel, inlineCodeHtml, stageTime, stageTimeLabel } from "../../src/data/learning-path";

const siteRoot = resolve(import.meta.dirname, "..", "..");
const docs = join(siteRoot, "src", "content", "docs");
const page = readFileSync(join(docs, "learn", "index.mdx"), "utf8");
/** A page's frontmatter, with either line ending: a Windows checkout may give the docs CRLF. */
const frontmatter = (text: string) => /^---\r?\n([\s\S]*?)\r?\n---/.exec(text)?.[1] ?? "";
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

  it.skipIf(!existsSync(join(siteRoot, "dist", "index.html")))("links every module to a built page, and to a section that page has", () => {
    // The built site holds the generated reference pages and every page's section ids.
    for (const stage of LEARNING_STAGES) {
      for (const module of stage.modules) {
        const [path, section] = module.href.split("#");
        const file = join(siteRoot, "dist", path, "index.html");
        expect(existsSync(file), `${stage.name}: ${module.href}`).toBe(true);
        if (section) expect(readFileSync(file, "utf8"), `${stage.name}: ${module.href}`).toContain(` id="${section}"`);
      }
    }
  });

  it("gives each stage a one-line proof the route can show, apart from its full proof", () => {
    for (const stage of LEARNING_STAGES) {
      expect(stage.proofLine.length, stage.name).toBeLessThanOrEqual(72);
      expect(stage.proofLine, stage.name).not.toBe(stage.proof);
    }
  });

  it("links every module to a page this site has, and to a section that page has", () => {
    const generated = /^reference\//; // generated at build time; the link audit checks them
    // The machine page builds a section, zone-<id>, for each zone of its layout but the lanes, and
    // writes the lanes' section, and any other, with a literal id.
    const zones = Object.keys(JSON.parse(readFileSync(join(siteRoot, "scripts", "machine", "machine-data", "layout.json"), "utf8")).zones);
    const machine = readFileSync(join(siteRoot, "src", "components", "CodeArbiterMachine.astro"), "utf8");
    const machineSections = [
      ...zones.filter((zone) => zone !== "lanes").map((zone) => `zone-${zone}`),
      ...[...machine.matchAll(/\sid="([a-z0-9-]+)"/g)].map((match) => match[1]),
    ];
    // A heading-like line inside a fenced code block is not a heading.
    const headingsOf = (text: string) => [...text.replace(/^(`{3,}|~{3,})[^\n]*\n[\s\S]*?^\1[^\n]*$/gm, "").matchAll(/^#{2,6} (.+)$/gm)]
      .map((match) => slug(match[1]));
    for (const stage of LEARNING_STAGES) {
      for (const module of stage.modules) {
        const label = `${stage.name}: ${module.href}`;
        expect(module.href, module.label).toMatch(/^[a-z0-9-]+(?:\/[a-z0-9-]+)*\/(?:#[a-z0-9-]+)?$/);
        if (generated.test(module.href)) continue;
        const [path, section] = module.href.replace(/\/(#|$)/, "$1").split("#");
        const file = [".md", ".mdx", "/index.md", "/index.mdx"].map((suffix) => join(docs, `${path}${suffix}`)).find((candidate) => existsSync(candidate));
        expect(file, label).toBeDefined();
        if (!section) continue;
        const headings = headingsOf(readFileSync(file!, "utf8"));
        const sections = path === "concepts/machine" ? [...headings, ...machineSections] : headings;
        expect(sections, label).toContain(section);
      }
    }
  });

  it("reads a page's frontmatter whichever line ending the checkout gives it", () => {
    expect(frontmatter("---\ntime: 6 minutes\n---\nBody")).toBe("time: 6 minutes");
    expect(frontmatter("---\r\ntime: 6 minutes\r\n---\r\nBody")).toBe("time: 6 minutes");
    expect(frontmatter("No frontmatter")).toBe("");
  });

  it("gives each module the time its own page states, and none to a lookup", () => {
    for (const stage of LEARNING_STAGES) {
      for (const module of stage.modules) {
        const label = `${stage.name}: ${module.href}`;
        const section = module.href.includes("#");
        const path = module.href.replace(/#.*$/, "").replace(/\/$/, "");
        const file = [".md", ".mdx", "/index.md", "/index.mdx"].map((suffix) => join(docs, `${path}${suffix}`)).find((candidate) => existsSync(candidate));
        const front = file ? frontmatter(readFileSync(file, "utf8")) : "";
        // A page states its time as "6 minutes", "15 min ..." or a range such as "10–15 min ...".
        const time = /^\s+time:\s*"?(\d+)(?:\s*[–-]\s*(\d+))?\s*(?:min|minutes)\b/m.exec(front);
        if (section || !time) {
          // A section of a page read earlier, a generated reference page, or a page whose time
          // depends on the reader's problem has no time of its own on the route.
          expect(module.minutes, label).toBeUndefined();
          expect(module.maxMinutes, label).toBeUndefined();
          continue;
        }
        expect(module.minutes, label).toBe(Number(time[1]));
        expect(module.maxMinutes ?? module.minutes, label).toBe(Number(time[2] ?? time[1]));
      }
    }
  });

  it("adds up to the total the page states, which leaves the untimed lookups and capstone out", () => {
    const stated = /time: "(\d+½?) to (\d+½?) hours, plus lookups and the capstone"/.exec(page);
    expect(stated).not.toBeNull();
    const hours = (text: string) => Number.parseInt(text, 10) + (text.endsWith("½") ? 0.5 : 0);
    const low = LEARNING_STAGES.reduce((sum, stage) => sum + stageTime(stage).minutes, 0);
    const high = LEARNING_STAGES.reduce((sum, stage) => sum + stageTime(stage).maxMinutes, 0);
    // The page rounds the modules' own times to the half hour.
    expect(Math.round(low / 30) / 2).toBe(hours(stated![1]));
    expect(Math.round(high / 30) / 2).toBe(hours(stated![2]));
    expect(LEARNING_STAGES.map(stageTimeLabel)).toEqual(["51–56 min", "50–60 min + 2 lookups", "61–77 min", "46 min + 2 lookups"]);
    expect(hoursLabel(low, high)).toBe("about 3½ to 4 hours");
  });

  it("counts the capstone's tasks from the capstone itself, and links its heading", () => {
    const capstone = page.slice(page.indexOf('<div class="ca-capstone">'), page.indexOf("</div>", page.indexOf('<div class="ca-capstone">')));
    expect((capstone.match(/<li>/g) ?? []).length).toBe(LEARNING_CAPSTONE.tasks);
    // And the sentence that closes it counts them in words.
    const words = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"];
    expect(page).toContain(`complete all ${words[LEARNING_CAPSTONE.tasks]} from the repository`);
    const heading = /^## (.*capstone)$/im.exec(page);
    expect(heading).not.toBeNull();
    expect(LEARNING_CAPSTONE.id).toBe(slug(heading![1]));
  });

  it("keeps the page's promise that the docs store no progress", () => {
    expect(page).toContain("does not create an account, import progress, or store completion state");
    // The page, its data and its components carry no script, and name no way to keep state in the
    // browser. Site-wide scripts, such as the theme switch, are not the Learning Path's.
    const sources = [
      join(docs, "learn", "index.mdx"),
      join(siteRoot, "src", "data", "learning-path.ts"),
      join(siteRoot, "src", "components", "LearningRoute.astro"),
      join(siteRoot, "src", "components", "LearningStage.astro"),
    ];
    const storage = /<script|localStorage|sessionStorage|indexedDB|document\.cookie|cookieStore|caches\.|navigator\.storage|navigator\.serviceWorker|history\.(?:push|replace)State|\bfetch\(|sendBeacon|BroadcastChannel/;
    for (const file of sources) expect(readFileSync(file, "utf8"), file).not.toMatch(storage);
  });

  it("renders only code as markup in its text", () => {
    expect(inlineCodeHtml("Run `$ca-status` <now> & \"then\"")).toBe('Run <code>$ca-status</code> &lt;now&gt; &amp; &quot;then&quot;');
  });
});
