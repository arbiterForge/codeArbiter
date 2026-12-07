/** astro-config.test.ts — the base-path-safety mechanism, pinned.
 *
 * `rehypeBaseLinks` is what stops root-absolute markdown links (`](/overview)`)
 * from 404-ing once the site is served from the `/codeArbiter/` subpath. Its
 * unit test (rehype-base-links.test.ts) proves the plugin transforms a HAST
 * tree; nothing proved the plugin was still *wired into Astro* or that the
 * wiring used a supported API.
 *
 * Astro 7.1 deprecated `markdown.remarkPlugins` / `markdown.rehypePlugins` /
 * `markdown.remarkRehype` ("will be removed in a future major") in favour of
 * `markdown.processor: unified({ ... })` from `@astrojs/markdown-remark`. A
 * silent removal of those keys in Astro 8 would drop the plugin and un-base
 * every markdown link. These cases fail if the config regresses onto the
 * deprecated keys, and fail if the configured processor stops base-prefixing.
 */
import { describe, it, expect } from "vitest";
import { isUnifiedProcessor } from "@astrojs/markdown-remark";
// astro.config.mjs is plain JS outside the tsconfig program; the shape we
// assert on is checked here at runtime instead.
// @ts-expect-error -- untyped .mjs config module
import config from "../astro.config.mjs";

// @ts-expect-error -- untyped .mjs config module
import { BASE } from "../astro.config.mjs";

describe("astro.config markdown wiring", () => {
  it("configures no markdown plugins through the deprecated top-level keys", () => {
    expect(config.markdown?.remarkPlugins).toBeUndefined();
    expect(config.markdown?.rehypePlugins).toBeUndefined();
    expect(config.markdown?.remarkRehype).toBeUndefined();
  });

  it("wires the three local rehype plugins onto an explicit unified processor", () => {
    const processor = config.markdown?.processor;
    expect(processor).toBeDefined();
    expect(isUnifiedProcessor(processor)).toBe(true);
    // Glossary terms, then base links (so the terms' links get the base), then table shells. On
    // the apex domain the base is empty, so only the plugins' names can show the order.
    const names = processor.options.rehypePlugins.map((plugin: unknown) => (Array.isArray(plugin) ? plugin[0] : plugin)?.name);
    expect(names).toEqual(["glossaryTerms", "baseLinks", "tableShell"]);
  });

  it("gives a glossary link its definition and the base through the configured processor", async () => {
    const renderer = await config.markdown.processor.createRenderer({});
    // A content page's path, as Astro passes it for a docs page.
    const page = new URL("../src/content/docs/guides/example.md", import.meta.url);
    const { code } = await renderer.render("Every [lane](/glossary/#lane) has an owner.", { fileURL: page });

    expect(code).toContain(`href="${BASE}/glossary/#lane"`);
    expect(code).toMatch(/class="ca-term"/);
    expect(code).toMatch(/data-term-def="[^"]{20,}"/);
  });

  it("base-prefixes a root-absolute markdown link through the configured processor", async () => {
    const renderer = await config.markdown.processor.createRenderer({});
    const { code } = await renderer.render("[Overview](/overview)");

    expect(code).toContain(`href="${BASE}/overview"`);

    // Only meaningful when the site is served from a subpath. On the apex

    // domain BASE is "" and the prefixing is a correct no-op, so asserting the

    // bare form is absent would assert the opposite of the intended behaviour.

    if (BASE !== "") expect(code).not.toContain(`href="/overview"`);
  });

  it("leaves an external link untouched through the configured processor", async () => {
    const renderer = await config.markdown.processor.createRenderer({});
    const { code } = await renderer.render("[GitHub](https://github.com/arbiterForge/codeArbiter)");

    expect(code).toContain(`href="https://github.com/arbiterForge/codeArbiter"`);
  });

  it("wraps rendered markdown tables through the configured processor", async () => {
    const renderer = await config.markdown.processor.createRenderer({});
    const { code } = await renderer.render("| Reviewer | Checks |\n|---|---|\n| security | gates |");

    expect(code).toContain('<div class="ca-table-shell">');
    expect(code).toContain("<table>");
  });
});
