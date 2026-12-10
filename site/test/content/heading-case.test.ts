/** heading-case.test.ts - section headings stay in sentence case.
 *
 * VOICE.md, "Capitalization": page titles use title case and section headings use sentence case.
 * Product, tool and feature names keep their capitals, and the first word after a colon is
 * capitalized. A heading fails when lowercasing its other capitalized words changes it. If the
 * capital belongs to a name, add the name to NAMES or PHRASES below rather than writing around it.
 */
import { readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const docs = fileURLToPath(new URL("../../src/content/docs/", import.meta.url));

/** Words that are names wherever they appear. */
const NAMES = new Set([
  "codeArbiter", "Claude", "Codex", "CLI", "Pi", "GitHub", "Git", "ADR", "ADRs", "SMARTS", "Windows", "macOS",
  "Linux", "WSL", "PowerShell", "Python", "Node", "Docker", "Homebrew", "Starlight", "Astro", "MCP", "JSON",
  "HTML", "CI", "PR", "PRs", "API", "OS", "SBOM", "CVE", "CVSS", "STIG", "RMF", "FedRAMP", "CMMC", "Markdown",
  "English", "Anthropic", "OpenAI", "Ollama", "Copilot", "Cursor", "Gemini", "Bash", "Zsh", "npm", "pnpm",
  "Yarn", "Rust", "Java", "TypeScript", "JavaScript", "Codespace", "Codespaces", "DevContainer", "I", "OK",
  "SessionStart", "PreToolUse", "PostToolUse", "PreCompact", "UserPromptSubmit", "Dependabot", "CodeQL",
  "CodeRabbit", "Semgrep", "Gitleaks", "OSV", "SLSA", "Sigstore", "Cosign", "Kubernetes", "Helm", "Terraform",
  "AWS", "Azure", "GCP",
  // A SMARTS verdict named mid-heading keeps its capital, as in "Unknown is not Indifferent". Only the one
  // a heading needs is listed, so the others still read as ordinary words elsewhere.
  "Indifferent",
]);

/** Names of more than one word, whose later words keep their capitals only together. */
const PHRASES = [
  "Feature Forge", "Arbiter Academy", "Learning Path", "Hook Gates", "Claude Code", "VS Code", "GitHub Actions",
  "GitHub Pages", "Dev Containers",
];

const WORD = /[A-Za-z][\w'’-]*/g;
const SPLIT = new RegExp(`(\`[^\`]*\`|\\[[^\\]]*\\]\\([^)]*\\)|${PHRASES.map((p) => p.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})`);

/** One hyphen-joined word in sentence case; `first` keeps its first segment's capital. */
function sentenceWord(word: string, first: boolean): string {
  return word
    .split("-")
    .map((part, index) => {
      if (!part || !/^[A-Z]/.test(part)) return part;
      const keep =
        (first && index === 0) ||
        NAMES.has(part) ||
        part === part.toUpperCase() ||
        /[a-z][A-Z]/.test(part) ||
        /^[A-Z]-?\d/.test(part);
      return keep ? part : part[0].toLowerCase() + part.slice(1);
    })
    .join("-");
}

/** The heading as sentence case would write it. */
function sentenceCase(heading: string): string {
  let first = true;
  return heading
    .split(SPLIT)
    .map((segment) => {
      if (!segment) return segment;
      if (segment.startsWith("`") || segment.startsWith("[") || PHRASES.includes(segment)) {
        first = false;
        return segment;
      }
      let out = "";
      let last = 0;
      for (const match of segment.matchAll(WORD)) {
        const between = segment.slice(last, match.index);
        // The first word after a colon starts a new phrase, as in "Stage 1: Foundation".
        if (/:\s*$/.test(between)) first = true;
        out += between;
        // A gate tag such as H-09b stays as written.
        out += /^H-\d+[a-z]?$/.test(match[0]) ? match[0] : sentenceWord(match[0], first);
        first = false;
        last = match.index! + match[0].length;
      }
      return out + segment.slice(last);
    })
    .join("");
}

/** Hand-written pages among paths relative to the docs folder, which use "\\" on Windows.
 * Generated reference pages and the changelog are not hand-written. */
function handWritten(paths: string[]): string[] {
  return paths.filter((path) => {
    const posix = path.replaceAll("\\", "/");
    return /\.mdx?$/.test(posix) && !posix.startsWith("reference/") && posix !== "changelog.md";
  });
}

function pages(dir: string): string[] {
  return handWritten(readdirSync(dir, { recursive: true, encoding: "utf8" })).map((path) => join(dir, path));
}

function headings(source: string): { line: number; text: string }[] {
  // A Windows checkout may give the file CRLF line endings.
  const lines = source.replace(/\r\n?/g, "\n").split("\n");
  let start = 0;
  if (lines[0] === "---") start = lines.indexOf("---", 1) + 1;
  const found: { line: number; text: string }[] = [];
  let fence = false;
  for (let index = start; index < lines.length; index++) {
    if (/^\s*(```|~~~)/.test(lines[index])) fence = !fence;
    if (fence) continue;
    const match = /^#{2,3}\s+(.+?)\s*$/.exec(lines[index]);
    if (match) found.push({ line: index + 1, text: match[1] });
  }
  return found;
}

describe("section heading case", () => {
  it("writes sentence case and keeps names, phrases, acronyms, gate tags and the word after a colon", () => {
    expect(sentenceCase("Run the Command")).toBe("Run the command");
    expect(sentenceCase("Remove the Claude Code Statusline")).toBe("Remove the Claude Code statusline");
    expect(sentenceCase("Why the Crypto/Secret Gate Is Digest-Bound (H-09b / H-10b)")).toBe(
      "Why the crypto/secret gate is digest-bound (H-09b / H-10b)",
    );
    expect(sentenceCase("Stage 1: Foundation")).toBe("Stage 1: Foundation");
    expect(sentenceCase("Pi: Project Trust and Child Processes")).toBe("Pi: Project trust and child processes");
    expect(sentenceCase("Mid-Feature Uninstall")).toBe("Mid-feature uninstall");
    expect(sentenceCase("What's in the `.codearbiter/` Folder")).toBe("What's in the `.codearbiter/` folder");
  });

  it("finds hand-written pages and their headings on a Windows checkout too", () => {
    expect(handWritten(["guides\\x.md", "reference\\agents\\y.md", "reference/z.mdx", "changelog.md", "a.astro"]))
      .toEqual(["guides\\x.md"]);
    expect(headings("---\r\ntitle: X\r\n## Not a heading\r\n---\r\n## Run the command\r\n")).toEqual([
      { line: 5, text: "Run the command" },
    ]);
  });

  it("holds every hand-written section heading to it", () => {
    const wrong: string[] = [];
    for (const page of pages(docs)) {
      for (const { line, text } of headings(readFileSync(page, "utf8"))) {
        const expected = sentenceCase(text);
        if (expected !== text) wrong.push(`${relative(docs, page)}:${line}: "${text}" -> "${expected}"`);
      }
    }
    expect(wrong).toEqual([]);
  });
});
