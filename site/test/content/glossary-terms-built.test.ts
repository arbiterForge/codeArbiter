/** glossary-terms-built.test.ts - term links in the built site never sit inside another control.
 *
 * A term link inside a summary, a button or another link is a nested interactive control: a click
 * follows the term instead of opening the section, and assistive technology meets two controls in
 * one. Inside code it would change the text a reader copies. The unit tests cover the plugin's rules;
 * this walks the built pages, whatever form their markup took in the source (Markdown, or HTML that
 * MDX keeps as JSX).
 */
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const dist = fileURLToPath(new URL("../../dist/", import.meta.url));
const VOID = new Set(["area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"]);
const NO_LINK_INSIDE = new Set(["a", "button", "summary", "label", "select", "textarea", "code", "pre"]);

function htmlFiles(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return htmlFiles(path);
    return entry.name.endsWith(".html") ? [path] : [];
  });
}

/** The open elements around each term link, from a tag-stack walk of well-formed built HTML. */
function termLinkAncestors(html: string): string[][] {
  const found: string[][] = [];
  const stack: string[] = [];
  const tag = /<!--[\s\S]*?-->|<(script|style)\b[^>]*>[\s\S]*?<\/\1\s*>|<(\/?)([a-zA-Z][\w-]*)((?:[^>"']|"[^"]*"|'[^']*')*)>/g;
  let match: RegExpExecArray | null;
  while ((match = tag.exec(html)) !== null) {
    if (!match[3]) continue;
    const name = match[3].toLowerCase();
    if (match[2]) {
      const open = stack.lastIndexOf(name);
      if (open >= 0) stack.length = open;
      continue;
    }
    if (name === "a" && /\bclass=("|')[^"']*\bca-term\b/.test(match[4])) found.push([...stack]);
    if (!VOID.has(name) && !match[4].trimEnd().endsWith("/")) stack.push(name);
  }
  return found;
}

describe("glossary term links in the built site", () => {
  it("reads nesting the way a browser would for simple markup", () => {
    expect(termLinkAncestors('<p>A <a class="ca-term" href="/glossary/#lane">lane</a>.</p>')).toEqual([["p"]]);
    expect(termLinkAncestors('<details><summary>Why <a href="/g/" class="x ca-term">ADR</a></summary></details>')).toEqual([["details", "summary"]]);
    expect(termLinkAncestors('<p>x<br>y <img src="a.png"> <a class="ca-term">z</a></p>')).toEqual([["p"]]);
  });

  it.skipIf(!existsSync(join(dist, "index.html")))("never put a term link inside a summary, a button, another link or code", () => {
    const nested: string[] = [];
    for (const file of htmlFiles(dist)) {
      for (const ancestors of termLinkAncestors(readFileSync(file, "utf8"))) {
        const inside = ancestors.filter((name) => NO_LINK_INSIDE.has(name));
        if (inside.length) nested.push(`${file.slice(dist.length)}: inside ${inside.join(" > ")}`);
      }
    }
    expect(nested).toEqual([]);
  });
});
