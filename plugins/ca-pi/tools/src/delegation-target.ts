/** Shared strict file admission and read-only observations for execution and recovery. */
import { createHash } from "node:crypto";
import { constants as fsConstants, lstatSync } from "node:fs";
import { lstat, open, realpath } from "node:fs/promises";
import { dirname, isAbsolute, relative, resolve, sep } from "node:path";
import { lexicallyInside } from "./path-boundary.ts";

const MAX_OBSERVED_TARGET_BYTES = 16 * 1024 * 1024;

export interface AdmittedTarget {
  readonly absolute: string;
  readonly relative: string;
}

/** Strict admission of a write/edit request path against the canonical worktree. */
export async function admitTarget(worktree: string, raw: string, platform: NodeJS.Platform = process.platform): Promise<AdmittedTarget | undefined> {
  if (typeof raw !== "string" || raw === "" || raw.length > 4_096 || /[\u0000-\u001f\u007f]/u.test(raw)) return undefined;
  if (platform === "win32") {
    // UNC, device (\\?\, \\.\), drive-relative (C:foo) and alternate-data-stream spellings.
    if (/^[\\/]{2}/u.test(raw) || /^[A-Za-z]:(?![\\/])/u.test(raw) || raw.slice(2).includes(":")) return undefined;
  }
  let root: string;
  try { root = await realpath(worktree); } catch { return undefined; }
  const absolute = isAbsolute(raw) ? resolve(raw) : resolve(root, raw);
  if (!lexicallyInside(absolute, root) || absolute === root) return undefined;
  const rel = relative(root, absolute);
  const parts = rel.split(sep);
  if (parts.some((part) => part === "" || part === ".." || part.toLowerCase() === ".git")) return undefined;
  // A file hold uses the same relative identity as consent. Reject Win32 names
  // that can denote a different entry or a device, even below a missing parent.
  if (platform === "win32" && parts.some((part) => /^git~1$|[ .]$|[<>:"|?*]/iu.test(part)
    || /^(?:con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[1-9\u00b9\u00b2\u00b3]) *(?:\.|$)/iu.test(part))) return undefined;
  // Every existing component from the root down must be a plain directory (no symlink or
  // junction); the target itself, if present, a regular single-linked file.
  let cursor = root;
  for (let index = 0; index < parts.length; index += 1) {
    cursor = resolve(cursor, parts[index]!);
    let stats;
    try { stats = await lstat(cursor); } catch (error) {
      if ((error as NodeJS.ErrnoException).code === "ENOENT") break;
      return undefined;
    }
    if (stats.isSymbolicLink()) return undefined;
    const last = index === parts.length - 1;
    if (last ? (!stats.isFile() || stats.nlink !== 1) : !stats.isDirectory()) return undefined;
    try {
      const canonical = await realpath(cursor);
      if (!lexicallyInside(canonical, root) || (platform === "win32" && relative(cursor, canonical) !== "")) return undefined;
    } catch { return undefined; }
  }
  return Object.freeze({ absolute, relative: rel.split(sep).join("/") });
}

/** "absent" when no file exists; "unreadable" when it cannot be observed. */
export async function observeTarget(path: string): Promise<string> {
  let handle;
  try {
    const stats = await lstat(path);
    if (!stats.isFile() || stats.isSymbolicLink() || stats.nlink !== 1 || stats.size > MAX_OBSERVED_TARGET_BYTES) return "unreadable";
    handle = await open(path, fsConstants.O_RDONLY | (fsConstants.O_NOFOLLOW ?? 0));
    const opened = await handle.stat();
    if (!opened.isFile() || opened.nlink !== 1 || opened.dev !== stats.dev || opened.ino !== stats.ino
      || opened.size !== stats.size || opened.size > MAX_OBSERVED_TARGET_BYTES) return "unreadable";
    const digest = createHash("sha256"); const chunk = Buffer.alloc(64 * 1024); let offset = 0;
    while (true) {
      const read = await handle.read(chunk, 0, chunk.length, offset);
      if (read.bytesRead === 0) break;
      offset += read.bytesRead; if (offset > opened.size || offset > MAX_OBSERVED_TARGET_BYTES) return "unreadable";
      digest.update(chunk.subarray(0, read.bytesRead));
    }
    const after = await lstat(path);
    if (offset !== opened.size || after.isSymbolicLink() || after.nlink !== 1 || after.dev !== opened.dev || after.ino !== opened.ino
      || after.size !== opened.size || after.mtimeMs !== opened.mtimeMs) return "unreadable";
    return digest.digest("hex");
  } catch (error) {
    return (error as NodeJS.ErrnoException).code === "ENOENT" ? "absent" : "unreadable";
  }
  finally { await handle?.close().catch(() => undefined); }
}

export interface TargetSnapshot extends AdmittedTarget {
  readonly hash: string;
  readonly identity: string;
}

/** Capture the file (if present) and each existing ancestor through the admitted worktree.
 * Keep the final metadata check synchronous so another awaited probe cannot invalidate it.
 * This detects known replacements, including identical bytes. It is not an atomic CAS. */
function targetIdentity(target: AdmittedTarget): string | undefined {
  const levels = target.relative.split("/").length;
  const digest = createHash("sha256");
  let current = target.absolute;
  let found = false;
  for (let level = 0; level <= levels; level++, current = dirname(current)) {
    try {
      const stats = lstatSync(current, { bigint: true });
      if (stats.isSymbolicLink()) return undefined;
      const file = level === 0;
      if (file ? !stats.isFile() || stats.nlink !== 1n : !stats.isDirectory()) return undefined;
      found = true;
      digest.update([current, stats.dev, stats.ino, ...(file ? [stats.size, stats.ctimeNs, stats.mtimeNs] : []), ""].join("\0"));
    } catch (error) {
      if (found || level === levels || (error as NodeJS.ErrnoException).code !== "ENOENT") return undefined;
    }
  }
  return digest.digest("hex");
}

export function targetStillCurrent(target: TargetSnapshot): boolean {
  return targetIdentity(target) === target.identity;
}

export async function snapshotTarget(worktree: string, raw: string, platform = process.platform): Promise<TargetSnapshot | undefined> {
  const target = await admitTarget(worktree, raw, platform);
  if (!target) return undefined;
  const identity = targetIdentity(target);
  if (!identity) return undefined;
  const hash = await observeTarget(target.absolute);
  if (hash === "unreadable" || (await admitTarget(worktree, raw, platform))?.absolute !== target.absolute
    || targetIdentity(target) !== identity) return undefined;
  return Object.freeze({ ...target, hash, identity });
}
