/** glossary-terms.ts - the site glossary as data for term previews.
 *
 * The one source is `src/content/docs/glossary.md`: each `## Term` heading and the paragraph
 * under it. A preview shows that paragraph without its closing "See …" pointer. The term itself
 * links to the glossary entry, which keeps the pointer, so the preview adds nothing the glossary
 * does not already say.
 *
 * Which words in prose name a term is decided here, entry by entry (TERM_FORMS). Words that the
 * glossary gives a narrow meaning but that pages also use in other senses are linked only in
 * the phrases that carry the glossary's meaning, or only where an author links them. A glossary
 * entry this file has not decided on fails the build, so a new term is a deliberate choice.
 */
import { readFileSync } from "node:fs";

export interface GlossaryTerm {
  /** The entry's anchor on /glossary/. */
  slug: string;
  /** The heading as written. */
  term: string;
  /** The first paragraph as plain text, `code` spans kept, without the "See …" pointer. */
  definition: string;
  /** The page that explains the term in full, from the "See …" pointer. */
  home?: string;
  /** Spellings that link the term on first mention. Matching ignores case unless a form has a
   * capital. Empty when only an author's own link to the entry shows the preview. */
  forms: string[];
  /** Words that, right before a match, mean the prose is about something else. */
  notAfter?: RegExp;
}

/** How prose names each glossary entry.
 *
 * `forms` are the spellings that get linked on their first mention in a concept, guide or
 * getting-started page. An empty list means the word is too common in other senses to link by
 * itself (an AI "agent", a shell "command", a release "gate"), so the entry gets a preview only
 * where an author links it on purpose: `[agents](/glossary/#agent)`.
 */
export const TERM_FORMS: Record<string, { forms: string[]; notAfter?: RegExp }> = {
  adr: { forms: ["ADR", "ADRs"] },
  // "Advisory" is most often an adjective, non-binding, and a security advisory is something
  // else again, so only an author's own link previews the post-write reminder.
  advisory: { forms: [] },
  agent: { forms: [] },
  "arbiter-enabled-flag": { forms: [] },
  "blocking-gate": { forms: ["blocking gate", "blocking gates"] },
  board: { forms: [] },
  // A plan's checkpoints and a sprint's human checkpoints are not the periodic sweep.
  checkpoint: { forms: ["periodic checkpoint", "periodic checkpoints", "checkpoint report", "checkpoint reports", "checkpoint sweep"] },
  command: { forms: [] },
  "confirm-nn": { forms: ["CONFIRM-NN"] },
  "decision-log": { forms: ["decision log", "decision logs"] },
  "feature-forge": { forms: ["Feature Forge"] },
  gate: { forms: [] },
  // A git hook is git's own mechanism, which codeArbiter's backstop and other tools also use, so
  // "git hook", "pre-commit hook" and the like do not link to the host hooks this entry leads with.
  hook: { forms: ["hook", "hooks"], notAfter: /(?:\b(?:git|git's|pre-commit|pre-push|commit-msg|post-commit|post-merge|native)\s+|\bscript,\s+)$/i },
  lane: { forms: ["lane", "lanes"] },
  // "layer" alone usually means a layer of defence, not a decomposition level.
  layer: { forms: ["decomposition layer", "decomposition layers"] },
  // Only a gate's pass file under .markers/ is a marker here, not the INITIALIZED comment in
  // CONTEXT.md or any other kind of marker.
  marker: { forms: ["pass marker", "pass markers", "gate-pass marker", "gate-pass markers", "authoring marker", "authoring markers"] },
  "needs-triage": { forms: ["NEEDS-TRIAGE"] },
  orchestrator: { forms: ["orchestrator"] },
  // An environment or process override is a setting, not a logged gate bypass.
  override: { forms: ["override", "overrides"], notAfter: /\b(?:environment|PATH|process|config|configuration|CSS|style)\s+$/i },
  persona: { forms: ["persona", "personas"] },
  phase: { forms: [] },
  // A package's provenance, or the origin of an idea, is not a derived document's evidence trail.
  provenance: { forms: ["provenance record", "provenance records", "provenance claim", "provenance claims", "provenance drift"] },
  smarts: { forms: ["SMARTS"] },
  severity: { forms: ["severity", "severities"], notAfter: /\b(?:CVSS|CVE|vulnerability|advisory)\s+$/i },
  // Codex's own public skills are its command surface, not codeArbiter's internal skills.
  skill: { forms: ["skill", "skills"], notAfter: /\b(?:public|Public|Codex|Codex-native|native)\s+$/ },
  spike: { forms: ["spike", "spikes"] },
  sprint: { forms: ["sprint", "sprints"] },
  // "stage" alone usually means a step in some process, not the project's maturity number.
  stage: { forms: ["project stage", "project stages", "maturity stage", "maturity stages"] },
  statusline: { forms: ["statusline", "status line"] },
  tribunal: { forms: ["tribunal"] },
};

/** The anchor Starlight gives a heading (github-slugger's rule for these headings). */
export function glossarySlug(heading: string): string {
  return heading.trim().toLowerCase().replace(/[^\p{L}\p{N}\s-]/gu, "").trim().replace(/\s+/g, "-");
}

/** Markdown inline syntax to plain text: link text kept, emphasis marks dropped, code kept in
 * backticks and left exactly as written. In link text a backtick always opens a code span, so the
 * two ways to read the text never overlap and the match stays linear on any input. */
export function plainInline(markdown: string): string {
  const text = markdown.replace(/\[((?:`[^`]*`|[^\]`])+)\]\([^)]*\)/g, "$1");
  return text
    .split(/(`[^`]*`)/)
    .map((piece, index) =>
      index % 2 === 1
        ? piece
        : piece.replace(/(\*\*|__)(.+?)\1/g, "$2").replace(/(?<![\w])[*_](?!\s)(.+?)(?<!\s)[*_](?![\w])/g, "$1"),
    )
    .join("")
    .replace(/\s+/g, " ")
    .trim();
}

/** Every `## Term` entry of the glossary page, in page order. */
export function parseGlossary(markdown: string): Omit<GlossaryTerm, "forms" | "notAfter">[] {
  const body = markdown.replace(/^---\n[\s\S]*?\n---\n/, "");
  const sections = body.split(/^## /m).slice(1);
  return sections.map((section) => {
    const newline = section.indexOf("\n");
    const term = section.slice(0, newline).trim();
    const paragraph = section.slice(newline + 1).trim().split(/\n\s*\n/)[0];
    const pointer = /\s*See\s+(?:the\s+)?\[[^\]]+\]\(([^)]+)\)\.?\s*$/.exec(paragraph);
    const definition = plainInline(pointer ? paragraph.slice(0, pointer.index) : paragraph);
    const target = pointer?.[1];
    const home = target && target.startsWith("/") ? target.replace(/#.*$/, "") : undefined;
    return { slug: glossarySlug(term), term, definition, ...(home ? { home } : {}) };
  });
}

/** Every glossary entry, with the spellings that link it automatically (possibly none). */
export function glossaryTerms(markdown: string): GlossaryTerm[] {
  return parseGlossary(markdown).map((entry) => {
    const decided = TERM_FORMS[entry.slug];
    if (!decided) throw new Error(`glossary entry "${entry.term}" (#${entry.slug}) has no decision in TERM_FORMS`);
    return { ...entry, ...decided };
  });
}

const glossaryPath = new URL("../../src/content/docs/glossary.md", import.meta.url);
let cached: GlossaryTerm[] | undefined;

/** The glossary as shipped, read once per build. */
export function loadGlossaryTerms(): GlossaryTerm[] {
  cached ??= glossaryTerms(readFileSync(glossaryPath, "utf8"));
  return cached;
}
