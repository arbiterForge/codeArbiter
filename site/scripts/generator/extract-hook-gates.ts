/** extract-hook-gates.ts — scans `plugins/ca/hooks/*.py` for `block()`/`remind()`
 * call sites whose gate tag is a literal `"H-<digits><letter?>"` string, and
 * extracts the user-visible message text those calls print.
 *
 * Hooks are code, not prose (see the docs-site-overhaul spec, decision d): the
 * hooks reference page is generated from these call sites rather than
 * hand-transcribed, so it can never drift from what a hook actually prints.
 *
 * `_hooklib.py` defines `block(tag, msg)` / `remind(tag, msg)` themselves —
 * those definition sites take `tag` as a parameter, never a string literal, so
 * the literal-tag regex below never matches them; no special-case exclusion is
 * needed for the definition file itself.
 */
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

/** One `block()`/`remind()` call site attributed to a gate tag — either a
 * literal `"H-xx"` first argument, or a bare identifier resolved through the
 * bounded nearest-preceding-assignment pattern (see resolveVariableTag; a
 * conditional assignment yields one call site per tag). */
export interface HookCallSite {
  tag: string;
  kind: "block" | "remind";
  file: string;
  line: number;
  message: string;
}

/** A `block()`/`remind()` call whose first argument was NOT a literal tag string. */
export interface SkippedCallSite {
  file: string;
  line: number;
}

export interface ExtractResult {
  callSites: HookCallSite[];
  skipped: SkippedCallSite[];
}

/** 1-based line number of `index` within `content`. */
function lineOf(content: string, index: number): number {
  let line = 1;
  for (let i = 0; i < index && i < content.length; i++) {
    if (content[i] === "\n") line++;
  }
  return line;
}

/** True iff `content[idx..]` starts a Python string literal (optional prefix
 * letters — f/F/r/R/b/B/u/U, up to two — followed by a quote char). Returns
 * the literal's quote-run length (1 or 3) and the index just past the opening
 * quote(s), or null if this is not a string start. */
function matchStringStart(
  content: string,
  idx: number,
): { quote: string; quoteLen: number; contentStart: number } | null {
  let i = idx;
  let prefixLen = 0;
  while (prefixLen < 2 && /[fFrRbBuU]/.test(content[i + prefixLen] ?? "")) {
    prefixLen++;
  }
  const q = content[i + prefixLen];
  if (q !== '"' && q !== "'") return null;
  const tripleStart = i + prefixLen;
  const isTriple =
    content[tripleStart + 1] === q && content[tripleStart + 2] === q;
  const quoteLen = isTriple ? 3 : 1;
  return { quote: q, quoteLen, contentStart: tripleStart + quoteLen };
}

const ESCAPES: Record<string, string> = { n: "\n", t: "\t", '"': '"', "'": "'", "\\": "\\", "\n": "" };

/** Unescape the common escape sequences inside a Python string literal body, left to right in
 * one pass, so `'%s\\n'` stays a backslash and an `n` the way Python prints it. A sequence
 * this does not know is kept as written. */
export function unescapePython(raw: string): string {
  return raw.replace(/\\([\s\S])/g, (sequence, char: string) => ESCAPES[char] ?? sequence);
}

/** Consume one string literal starting at `content[idx]` (which must satisfy
 * `matchStringStart`). Returns the literal's unescaped body and the index
 * just past the closing quote(s). */
function consumeString(
  content: string,
  idx: number,
): { body: string; endIdx: number } {
  const start = matchStringStart(content, idx);
  if (!start) {
    throw new Error(`consumeString called at non-string position ${idx}`);
  }
  const closer = start.quote.repeat(start.quoteLen);
  let i = start.contentStart;
  while (i < content.length) {
    if (content[i] === "\\") {
      i += 2;
      continue;
    }
    if (content.slice(i, i + closer.length) === closer) {
      return {
        body: unescapePython(content.slice(start.contentStart, i)),
        endIdx: i + closer.length,
      };
    }
    i++;
  }
  // Unterminated literal (malformed source) — consume to EOF rather than loop forever.
  return {
    body: unescapePython(content.slice(start.contentStart)),
    endIdx: content.length,
  };
}

/**
 * Scan a `block(`/`remind(` call's argument list starting just after the
 * `tag,` prefix already matched by the caller (so we are one `(` deep),
 * concatenating every literal string segment found at that depth into the
 * message. A computed operand that sits between two literal segments
 * (`"... the file. " + get_host().cmd_ref("override") + " if ..."`) prints text
 * there, so it becomes a `{placeholder}` holding its source, as an f-string's
 * replacement field does. A computed tail after the last literal (a recovery
 * hint such as `_read_err_hint()`) is walked over for paren-depth tracking but
 * contributes nothing, so a message that continues at run time ends with the
 * space its literal leaves. Comments inside the call are skipped.
 */
function scanMessage(content: string, startIdx: number): { message: string; endIdx: number } {
  let depth = 1;
  let i = startIdx;
  let message = "";
  let operand = "";
  const pending: string[] = [];
  const closeOperand = () => {
    const source = operand.replace(/\s+/g, " ").trim();
    if (source) pending.push(source);
    operand = "";
  };
  while (i < content.length && depth > 0) {
    const ch = content[i];
    if (ch === "#") {
      while (i < content.length && content[i] !== "\n") i++;
      continue;
    }
    if (ch === '"' || ch === "'" || /[fFrRbBuU]/.test(ch)) {
      const strStart = matchStringStart(content, i);
      if (strStart && !(depth === 1 && operand !== "" && /[\w.]$/.test(operand))) {
        const { body, endIdx } = consumeString(content, i);
        if (depth === 1) {
          closeOperand();
          message += pending.map((source) => `{${source}}`).join("") + body;
          pending.length = 0;
        } else {
          operand += content.slice(i, endIdx);
        }
        i = endIdx;
        continue;
      }
    }
    if (ch === "(") depth++;
    if (ch === ")") depth--;
    if (depth === 0) break;
    if (depth === 1 && ch === "+") closeOperand();
    else operand += ch;
    i++;
  }
  return { message, endIdx: i + 1 };
}

const LITERAL_TAG_CALL_RE = /\b(block|remind)\(\s*"(H-\d+[a-z]?)"\s*,/g;
const VARIABLE_TAG_CALL_RE = /\b(block|remind)\(\s*([A-Za-z_]\w*)\s*,/g;
const ANY_CALL_RE = /\b(block|remind)\(/g;

/** How far back (in lines) a variable-tag call looks for its assignment, at most. */
const VARIABLE_TAG_LOOKBACK_LINES = 120;

/** Per-line facts the tag resolver needs, computed once per file. */
interface PyLines {
  text: string[];
  /** Each line with its strings and comments blanked, so a word inside a string, such as
   * `print("as tag")`, is never read as code. */
  code: string[];
  /** Each line with only its f-string replacement fields kept. A field is code that `code`
   * blanks with the rest of its string, so a walrus in one, such as `f"{(tag := x)}"`, is read
   * here. */
  fields: string[];
  /** Where each line starts a logical line of code: not blank, not a comment,
   * and not a continuation inside brackets, inside a string or after a
   * trailing backslash. Only these lines carry Python's block structure. */
  logical: boolean[];
  indent: number[];
}

function pyLines(content: string, codeMask: boolean[], fieldMask: boolean[]): PyLines {
  const text = content.split("\n");
  const logical = new Array<boolean>(text.length).fill(false);
  const indent = new Array<number>(text.length).fill(0);
  const code = new Array<string>(text.length).fill("");
  const fields = new Array<string>(text.length).fill("");
  let depth = 0;
  let continued = false;
  let offset = 0;
  for (let ln = 0; ln < text.length; ln++) {
    const line = text[ln];
    const lead = /^\s*/.exec(line)![0].length;
    indent[ln] = lead;
    // Index by UTF-16 unit, as the mask does, so a character outside the Basic Multilingual
    // Plane cannot shift the mask for the rest of the line.
    let codeLine = "";
    let fieldLine = "";
    for (let i = 0; i < line.length; i++) {
      codeLine += codeMask[offset + i] ? line[i] : " ";
      fieldLine += fieldMask[offset + i] ? line[i] : " ";
    }
    code[ln] = codeLine;
    fields[ln] = fieldLine;
    // computeCodeMask marks comments and strings false, so a comment line or a
    // line that opens inside a multi-line string is not logical.
    logical[ln] = lead < line.length && depth === 0 && !continued && codeMask[offset + lead] === true;
    let lastCode = "";
    for (let i = 0; i < line.length; i++) {
      if (!codeMask[offset + i]) continue;
      const ch = line[i];
      if (ch === "(" || ch === "[" || ch === "{") depth++;
      else if (ch === ")" || ch === "]" || ch === "}") depth = Math.max(0, depth - 1);
      if (!/\s/.test(ch)) lastCode = ch;
    }
    continued = lastCode === "\\";
    offset += line.length + 1;
  }
  return { text, code, fields, logical, indent };
}

const DEF_OR_CLASS_RE = /^\s*(?:(?:async\s+)?def|class)\s/;

/** True when one logical line binds `ident` in any way at all. */
function bindsName(line: string, ident: string): boolean {
  const name = `\\b${ident}\\b`;
  return [
    // tag = …, tag: str = …, tag += …, and tuple targets such as `a, tag = …`
    new RegExp(`^\\s*\\(?\\s*(?:[\\w.*\\[\\]]+\\s*,\\s*)*\\*?${ident}\\s*(?:,\\s*[\\w.*\\[\\]]+\\s*)*,?\\s*\\)?\\s*(?::[^=]+)?(?:[-+*/%&|^@]|//|\\*\\*|<<|>>)?=(?!=)`),
    new RegExp(`^\\s*(?:async\\s+)?for\\b[^:]*?${name}[^:]*?\\bin\\b`),
    new RegExp(`\\bas\\s+${ident}\\b`),
    new RegExp(`${name}\\s*:=`),
    new RegExp(`^\\s*(?:global|nonlocal|del|import|from)\\b.*${name}`),
  ].some((re) => re.test(line));
}

/**
 * Resolve a bare-identifier tag argument (`block(tag, …)`) to its literal
 * value(s): the nearest binding of the name above the call, in the call's own
 * function.
 *
 * BOUNDED PATTERN ONLY — this is deliberately NOT general dataflow. Exactly
 * two single-line assignment shapes resolve, when they are the nearest binding
 * above the call in its own function (at most
 * {@link VARIABLE_TAG_LOOKBACK_LINES} lines up):
 *
 *     tag = "H-09b" if touches_crypto else "H-10b"   -> both tags
 *     tag = "H-09b"                                   -> the single tag
 *
 * These cover the real hooks' one variable-tag idiom: the crypto-vs-secret
 * H-09b/H-10b split in git-enforce.py and pre-bash.py, whose messages would
 * otherwise leave H-10b with ZERO entries on the generated page even though
 * users see `BLOCKED [H-10b]` in their terminals. Anything else — a loop
 * unpack (`for cls, tag in _CLASS_TAG:`), a function parameter, a nearer
 * binding of any other shape, an assignment inside a nested helper (its own
 * scope), or an enclosing `def` beyond the lookback — resolves to null and the
 * call site stays in `skipped`, visibly, rather than being guessed at.
 */
function resolveVariableTag(lines: PyLines, ident: string, callLine: number): string[] | null {
  const callIdx = callLine - 1;
  const firstIdx = Math.max(0, callIdx - VARIABLE_TAG_LOOKBACK_LINES);
  // Walk up to the def whose body holds the call. A logical line indented less
  // than the block the walk is in opens an enclosing block; a sibling helper's
  // `def` sits at the block's own indent, so it is passed over.
  let blockIndent = lines.indent[callIdx];
  let scopeIdx = -1;
  for (let ln = callIdx - 1; ln >= firstIdx && blockIndent > 0; ln--) {
    if (!lines.logical[ln] || lines.indent[ln] >= blockIndent) continue;
    blockIndent = lines.indent[ln];
    if (/^\s*(?:async\s+)?def\s/.test(lines.text[ln])) {
      scopeIdx = ln;
      break;
    }
    if (/^\s*class\s/.test(lines.text[ln])) return null;
  }
  // Neither a def nor module level within reach: the scope is unknown.
  if (scopeIdx < 0 && blockIndent > 0) return null;
  const scopeIndent = scopeIdx < 0 ? -1 : lines.indent[scopeIdx];
  // Walk down the scope's own lines, skipping the bodies of nested helpers and
  // classes, and keep the last binding above the call.
  let nested: number | null = null;
  let nearest: string | null = null;
  // Bindings are read from code only; the literal value is read from the line as written. A
  // walrus in an f-string's replacement field is code as well, so it rebinds the name and the
  // call stays unresolved rather than taking an older literal. Walrus text in a plain string or
  // a comment binds nothing.
  const walrus = new RegExp(`\\b${ident}\\s*:=`);
  let ownerSkipped = false;
  for (let ln = scopeIdx < 0 ? firstIdx : scopeIdx + 1; ln < callIdx; ln++) {
    if (!lines.logical[ln]) {
      // A continuation line belongs to the logical line above it and is read only for a walrus,
      // the binding an expression can hold. A statement target that continues onto it, such as a
      // parenthesized import list or a multi-line `for` target, is not read: no hook has one, and
      // such a call would take the older literal.
      if (!ownerSkipped && (walrus.test(lines.code[ln]) || walrus.test(lines.fields[ln]))) nearest = lines.text[ln];
      continue;
    }
    ownerSkipped = true;
    const ind = lines.indent[ln];
    if (nested !== null) {
      if (ind > nested) continue;
      nested = null;
    }
    if (DEF_OR_CLASS_RE.test(lines.text[ln]) && ind > scopeIndent) {
      nested = ind;
      continue;
    }
    ownerSkipped = false;
    if (bindsName(lines.code[ln], ident) || walrus.test(lines.fields[ln])) nearest = lines.text[ln];
  }
  if (nearest === null) return null;
  const m = new RegExp(
    `^\\s*${ident}\\s*=\\s*"(H-\\d+[a-z]?)"(?:\\s*if\\b.*\\belse\\s*"(H-\\d+[a-z]?)")?\\s*(?:#.*)?$`,
  ).exec(nearest);
  return m ? (m[2] ? [m[1], m[2]] : [m[1]]) : null;
}

/**
 * Build a per-index "is real code" mask for a whole file: `false` inside a `#`
 * comment or any string/docstring literal, `true` everywhere else.
 *
 * `_hooklib.py`'s own module docstring and inline comments mention
 * `block(tag, msg)` / `block()`/`remind()` in prose while documenting the
 * public API — without this mask those textual mentions look like call sites
 * with a non-literal (variable) tag and would pollute the `skipped` census.
 */
function computeCodeMask(content: string): boolean[] {
  const mask = new Array<boolean>(content.length).fill(true);
  let i = 0;
  while (i < content.length) {
    const ch = content[i];
    if (ch === "#") {
      const start = i;
      while (i < content.length && content[i] !== "\n") i++;
      mask.fill(false, start, i);
      continue;
    }
    if (ch === '"' || ch === "'" || /[fFrRbBuU]/.test(ch)) {
      const strStart = matchStringStart(content, i);
      if (strStart) {
        const start = i;
        const { endIdx } = consumeString(content, i);
        mask.fill(false, start, endIdx);
        i = endIdx;
        continue;
      }
    }
    i++;
  }
  return mask;
}

/** Whether a string literal can start at `idx`: at a quote, or at a prefix letter that does not
 * continue an identifier. */
function stringStartsAt(content: string, idx: number): boolean {
  const ch = content[idx];
  if (ch !== '"' && ch !== "'" && !(/[fFrRbBuU]/.test(ch) && !/\w/.test(content[idx - 1] ?? ""))) return false;
  return matchStringStart(content, idx) !== null;
}

/**
 * Mark the code of the string literal at `idx`, if it is an f-string: each replacement field's
 * expression (see {@link markField}). `{{` is a literal brace, and no backslash escapes one, so a
 * field after `\{` is still found. Returns the literal's end.
 */
function markFStringFields(content: string, idx: number, mask: boolean[]): number {
  const start = matchStringStart(content, idx)!;
  const { endIdx } = consumeString(content, idx);
  const prefix = content.slice(idx, start.contentStart - start.quoteLen);
  if (!/[fF]/.test(prefix)) return endIdx;
  const raw = /[rR]/.test(prefix);
  const bodyEnd = Math.max(start.contentStart, endIdx - start.quoteLen);
  let i = start.contentStart;
  while (i < bodyEnd) {
    const ch = content[i];
    if (ch === "\\" && !raw) {
      // A backslash escapes the next character but never a brace: `\{` still opens a field, as
      // Python reads it. A named escape such as `\N{BULLET}` is read as a field too, which is
      // harmless, since a name holds no walrus.
      i += content[i + 1] === "{" ? 1 : 2;
      continue;
    }
    if (ch !== "{") {
      i++;
      continue;
    }
    if (content[i + 1] === "{") {
      i += 2;
      continue;
    }
    i = markField(content, i + 1, bodyEnd, mask) + 1;
  }
  return endIdx;
}

/**
 * Mark one replacement field's expression, from just after its `{`, and return the index of its
 * closing `}`. A string nested in the expression is not code, though its own fields are. A `:`
 * or a `!` conversion at the field's own bracket depth ends the expression: what follows is a
 * conversion or format spec, text apart from any field nested in the spec. So `f"{tag:=^10}"`
 * binds nothing, and a walrus counts only inside brackets, as Python requires in a field.
 */
function markField(content: string, from: number, bodyEnd: number, mask: boolean[]): number {
  let i = from;
  let depth = 0;
  let expression = true;
  while (i < bodyEnd) {
    const c = content[i];
    if (!expression) {
      if (c === "}") return i;
      i = c === "{" ? markField(content, i + 1, bodyEnd, mask) + 1 : i + 1;
      continue;
    }
    if (stringStartsAt(content, i)) {
      i = markFStringFields(content, i, mask);
      continue;
    }
    if (c === "(" || c === "[" || c === "{") depth++;
    else if (c === ")" || c === "]") depth = Math.max(0, depth - 1);
    else if (c === "}") {
      if (depth === 0) return i;
      depth--;
    } else if (depth === 0 && (c === ":" || (c === "!" && content[i + 1] !== "="))) {
      expression = false;
      i++;
      continue;
    }
    mask[i] = true;
    i++;
  }
  return bodyEnd;
}

/** Mark where f-string replacement fields hold code; everything else is false. */
function computeFStringFieldMask(content: string): boolean[] {
  const mask = new Array<boolean>(content.length).fill(false);
  let i = 0;
  while (i < content.length) {
    if (content[i] === "#") {
      while (i < content.length && content[i] !== "\n") i++;
      continue;
    }
    if (stringStartsAt(content, i)) {
      i = markFStringFields(content, i, mask);
      continue;
    }
    i++;
  }
  return mask;
}

/** Extract every `block(`/`remind(` call site from one file's raw content. */
function extractFromFile(file: string, content: string): ExtractResult {
  const callSites: HookCallSite[] = [];
  const claimedSpans: Array<[number, number]> = [];
  const codeMask = computeCodeMask(content);
  const lines = pyLines(content, codeMask, computeFStringFieldMask(content));

  LITERAL_TAG_CALL_RE.lastIndex = 0;
  let m: RegExpExecArray | null;
  while ((m = LITERAL_TAG_CALL_RE.exec(content)) !== null) {
    const kind = m[1] as "block" | "remind";
    const tag = m[2];
    const matchStart = m.index;
    const argsStart = LITERAL_TAG_CALL_RE.lastIndex;
    const { message, endIdx } = scanMessage(content, argsStart);
    claimedSpans.push([matchStart, endIdx]);
    callSites.push({
      tag,
      kind,
      file,
      line: lineOf(content, matchStart),
      message,
    });
    // scanMessage may have consumed past lastIndex (multi-line call); keep the
    // regex cursor from re-scanning inside the call we just extracted.
    LITERAL_TAG_CALL_RE.lastIndex = Math.max(LITERAL_TAG_CALL_RE.lastIndex, endIdx);
  }

  // Second pass: variable-tag calls (`block(tag, …)`) resolvable through the
  // bounded nearest-preceding-assignment pattern (see resolveVariableTag). A
  // resolved conditional assignment attributes the SAME message to BOTH tags —
  // one HookCallSite per tag, sharing the call's line pin.
  VARIABLE_TAG_CALL_RE.lastIndex = 0;
  while ((m = VARIABLE_TAG_CALL_RE.exec(content)) !== null) {
    const matchStart = m.index;
    if (!codeMask[matchStart]) continue;
    const before = content.slice(Math.max(0, matchStart - 4), matchStart);
    if (before === "def ") continue;
    if (claimedSpans.some(([s, e]) => matchStart >= s && matchStart < e)) continue;
    const tags = resolveVariableTag(lines, m[2], lineOf(content, matchStart));
    if (tags === null) continue; // unresolvable — the skipped pass below reports it
    const kind = m[1] as "block" | "remind";
    const argsStart = VARIABLE_TAG_CALL_RE.lastIndex;
    const { message, endIdx } = scanMessage(content, argsStart);
    claimedSpans.push([matchStart, endIdx]);
    for (const tag of tags) {
      callSites.push({
        tag,
        kind,
        file,
        line: lineOf(content, matchStart),
        message,
      });
    }
    VARIABLE_TAG_CALL_RE.lastIndex = Math.max(VARIABLE_TAG_CALL_RE.lastIndex, endIdx);
  }

  const skipped: SkippedCallSite[] = [];
  ANY_CALL_RE.lastIndex = 0;
  while ((m = ANY_CALL_RE.exec(content)) !== null) {
    const matchStart = m.index;
    // A textual mention inside a comment or docstring (e.g. _hooklib.py's own
    // API-listing prose) is not a call site — skip.
    if (!codeMask[matchStart]) continue;
    // Definition sites ("def block(tag, msg):") are not calls — skip.
    const before = content.slice(Math.max(0, matchStart - 4), matchStart);
    if (before === "def ") continue;
    // Already captured as a literal-tag or resolved variable-tag call site — skip.
    if (claimedSpans.some(([s, e]) => matchStart >= s && matchStart < e)) continue;
    skipped.push({ file, line: lineOf(content, matchStart) });
  }

  return { callSites, skipped };
}

/**
 * Scan every top-level `*.py` file under `hooksDir` (non-recursive — the
 * `tests/` subdirectory is deliberately excluded) for `block()`/`remind()`
 * call sites with a literal `"H-xx"` tag.
 */
export function extractHookGates(hooksDir: string): ExtractResult {
  const files = readdirSync(hooksDir)
    .filter((f) => f.endsWith(".py"))
    .sort((a, b) => a.localeCompare(b));

  const callSites: HookCallSite[] = [];
  const skipped: SkippedCallSite[] = [];
  for (const file of files) {
    const content = readFileSync(join(hooksDir, file), "utf-8");
    const result = extractFromFile(file, content);
    callSites.push(...result.callSites);
    skipped.push(...result.skipped);
  }
  return { callSites, skipped };
}
