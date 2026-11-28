/** route-scene.ts - a route through the machine as a step-through scene.
 *
 * Two kinds of route come from the machine model, and both were reviewed when the model was
 * written, so a scene built here adds only layout and no new prose to check:
 * - a lane's route (parts.json): each stop names a part, what happens there and one sentence;
 * - a scenario (tours.json, faults.json): the guided tours and failure scenarios the 3D machine
 *   plays, each step naming a part, a title and a sentence or two.
 * Every step is illustrative: it shows the procedure, not a recorded run.
 */
import parts from "../machine/machine-data/parts.json" with { type: "json" };
import key from "../machine/machine-data/key.json" with { type: "json" };
import layout from "../machine/machine-data/layout.json" with { type: "json" };
import tours from "../machine/machine-data/tours.json" with { type: "json" };
import faults from "../machine/machine-data/faults.json" with { type: "json" };
import { loadGateIndex } from "../explorers/gate-index";
import type { FrameShape, Scene, SceneEdge, SceneNode, SceneStep, Tone, Verdict } from "./scene";

export interface LanePart {
  kind: string;
  zone: string;
  name?: string;
  cmd?: string;
  tagline?: string;
  source?: string[];
  route?: [string, string, string][];
}

export interface ScenarioStep {
  at?: string;
  state?: string;
  title: string;
  text: string;
}

export interface Scenario {
  id: string;
  title: string;
  /** A tour's one-line summary. */
  summary?: string;
  /** A fault's reason the mistake looks reasonable. */
  why?: string;
  /** Absent on a fault that only refers to a tour of the same id. */
  steps?: ScenarioStep[];
}

export interface RouteSceneInput {
  parts: Record<string, LanePart>;
  kindFrames: Record<string, string>;
  zones: Record<string, { name: string }>;
  tours: Scenario[];
  faults: Scenario[];
  /** Parts that enforce at least one blocking gate, from the hooks' own call sites. */
  refusers: Set<string>;
}

let refusers: Set<string> | undefined;

export function routeSceneInput(): RouteSceneInput {
  // A part refuses when it enforces a blocking gate, or when it cites the whole hooks directory:
  // that part stands for every guard at once.
  refusers ??= new Set([
    ...loadGateIndex().filter((gate) => gate.kind === "block").flatMap((gate) => gate.enforcers.map((part) => part.id)),
    ...Object.entries(parts as unknown as Record<string, LanePart>).filter(([, part]) => (part.source ?? []).includes("plugins/ca/hooks/")).map(([id]) => id),
  ]);
  return {
    refusers,
    parts: parts as unknown as Record<string, LanePart>,
    kindFrames: key.kindFrames as Record<string, string>,
    zones: layout.zones as Record<string, { name: string }>,
    tours: tours as unknown as Scenario[],
    faults: faults as unknown as Scenario[],
  };
}

/** A part's colour is its zone's meaning; only you and decisions are gold. Red means refuses, so
 * a guard-ring part is red only when it enforces a blocking gate: the rules injector, the
 * reminders and the pass recorder sit in the ring but refuse nothing, and stay steel. */
const ZONE_TONE: Record<string, Tone> = { you: "brand", model: "signal", harness: "steel", guards: "danger", skills: "signal", lanes: "steel", record: "record", world: "steel", outside: "steel" };

export function partTone(id: string, zone: string, input: Pick<RouteSceneInput, "refusers">): Tone {
  if (zone === "guards" && !input.refusers.has(id)) return "steel";
  return ZONE_TONE[zone] ?? "steel";
}
/** The model's verdicts in scene terms: gold waits on a gate or on you, red refuses or fails first. */
const VERDICT: Record<string, Verdict> = { run: "run", gate: "decide", ask: "decide", pass: "pass", fail: "fail", stop: "block", block: "block", preview: "run" };

/** The model's `{{command args}}` placeholders, spelled as Claude Code commands in code. */
export function routeCaption(text: string): string {
  return text.replace(/\{\{([a-z][a-z-]*)((?:\s[^}]*)?)\}\}/g, (_, name: string, args: string) => `\`/ca:${name}${args ?? ""}\``);
}

/** Three stops a row: the wide drawing stays near full size in a prose column (about 43rem). */
const WIDE = { perRow: 3, w: 236, h: 60, gapX: 36, gapY: 36, left: 24, top: 36 };
const TALL = { x: 60, w: 240, h: 52, gap: 24, top: 16 };

interface Stop {
  part: string;
  verdict: Verdict;
  title?: string;
  caption: string;
}

/** Name a part the way the machine does; a lane reads "/ca:<cmd> lane". */
function partLabel(id: string, input: RouteSceneInput): string {
  const part = input.parts[id];
  return part.name ?? (part.cmd ? `/ca:${part.cmd} lane` : id);
}

/** Lay out stops as a snake in the wide composition and one column in the tall one. */
function buildRoute(meta: { id: string; title: string; summary: string; evidence: string }, stops: Stop[], input: RouteSceneInput): Scene {
  const wideAt = (index: number) => {
    const row = Math.floor(index / WIDE.perRow);
    const offset = index % WIDE.perRow;
    const column = row % 2 === 0 ? offset : WIDE.perRow - 1 - offset;
    return { x: WIDE.left + column * (WIDE.w + WIDE.gapX), y: WIDE.top + row * (WIDE.h + WIDE.gapY), w: WIDE.w, h: WIDE.h, row };
  };
  const tallAt = (index: number) => ({ x: TALL.x, y: TALL.top + index * (TALL.h + TALL.gap), w: TALL.w, h: TALL.h });

  // Consecutive stops at the same part share one node: the scene stays on it for each step.
  const nodeOf: number[] = [];
  const runs: Stop[] = [];
  for (const stop of stops) {
    if (runs.length === 0 || runs.at(-1)!.part !== stop.part) runs.push(stop);
    nodeOf.push(runs.length - 1);
  }

  const nodes: SceneNode[] = runs.map((stop, index) => {
    const part = input.parts[stop.part];
    if (!part) throw new Error(`${meta.id} passes through unknown machine part ${stop.part}`);
    const { row: _row, ...wide } = wideAt(index);
    return {
      id: `s${index}`,
      part: stop.part,
      label: partLabel(stop.part, input),
      zone: input.zones[part.zone]?.name ?? part.zone,
      shape: (input.kindFrames[part.kind] ?? "square") as FrameShape,
      tone: partTone(stop.part, part.zone, input),
      at: { wide, tall: tallAt(index) },
    };
  });

  const edges: SceneEdge[] = runs.slice(1).map((_, index) => {
    const a = wideAt(index);
    const b = wideAt(index + 1);
    const wide = a.row === b.row
      ? (a.row % 2 === 0 ? `M${a.x + a.w},${a.y + a.h / 2} H${b.x}` : `M${a.x},${a.y + a.h / 2} H${b.x + b.w}`)
      : `M${a.x + a.w / 2},${a.y + a.h} V${b.y}`;
    const ta = tallAt(index);
    const tb = tallAt(index + 1);
    return { id: `e${index}`, from: `s${index}`, to: `s${index + 1}`, path: { wide, tall: `M${ta.x + ta.w / 2},${ta.y + ta.h} V${tb.y}` } };
  });

  const steps: SceneStep[] = stops.map((stop, index) => {
    const node = nodeOf[index];
    const arrives = index === 0 || nodeOf[index - 1] !== node;
    return {
      id: `stop-${index + 1}`,
      title: stop.title ?? nodes[node].label,
      caption: stop.caption,
      reveal: !arrives ? [] : node === 0 ? ["s0"] : [`s${node}`, `e${node - 1}`],
      focus: `s${node}`,
      travel: arrives && node > 0 ? [`e${node - 1}`] : [],
      verdict: stop.verdict,
      illustrative: true,
    };
  });

  const rows = Math.ceil(runs.length / WIDE.perRow);
  return {
    id: meta.id,
    title: meta.title,
    summary: meta.summary,
    size: {
      wide: { w: WIDE.left * 2 + WIDE.perRow * WIDE.w + (WIDE.perRow - 1) * WIDE.gapX, h: WIDE.top + rows * WIDE.h + (rows - 1) * WIDE.gapY + 26 },
      tall: { w: TALL.x * 2 + TALL.w, h: TALL.top * 2 + runs.length * TALL.h + (runs.length - 1) * TALL.gap },
    },
    nodes,
    edges,
    notes: [],
    steps,
    evidence: meta.evidence,
  };
}

const list = (items: string[]) => (items.length > 1 ? `${items.slice(0, -1).join(", ")} and ${items.at(-1)}` : items[0] ?? "");

export function buildLaneScene(laneId: string, input: RouteSceneInput): Scene {
  const lane = input.parts[laneId];
  if (!lane || lane.kind !== "Lane" || !lane.route?.length) throw new Error(`${laneId} is not a routed lane in the machine model`);
  const command = `/ca:${lane.cmd}`;
  const sources = (lane.source ?? []).map((source) => `\`${source}\``);
  return buildRoute(
    {
      id: `lane-${lane.cmd}`,
      title: `The ${command} lane, stop by stop`,
      summary: lane.tagline ?? `The route ${command} takes through the machine.`,
      evidence:
        `Each step follows the route the machine model traces for \`${command}\`` +
        (sources.length ? ` from ${list(sources)}` : "") +
        ". Every step is illustrative: it shows the procedure, not a recorded run.",
    },
    lane.route.map(([part, verdict, text]) => ({ part, verdict: VERDICT[verdict] ?? "run", caption: routeCaption(text) })),
    input,
  );
}

/** A guided tour or failure scenario from the 3D machine, as a scene. Steps that frame the
 * whole machine rather than one part are left out; every other step keeps its words. */
export function buildScenarioScene(scenarioId: string, input: RouteSceneInput): Scene {
  const tour = input.tours.find((candidate) => candidate.id === scenarioId);
  const fault = input.faults.find((candidate) => candidate.id === scenarioId && (candidate.steps ?? []).length > 0);
  const scenario = tour ?? fault;
  if (!scenario) throw new Error(`${scenarioId} is not a tour or failure scenario in the machine model`);
  const stops = (scenario.steps ?? [])
    .filter((step) => step.at)
    .map((step) => ({ part: step.at!, verdict: VERDICT[step.state ?? "run"] ?? "run", title: step.title, caption: routeCaption(step.text) }));
  if (stops.length < 2) throw new Error(`${scenarioId} has fewer than two steps at machine parts`);
  const file = tour ? "tours.json" : "faults.json";
  return buildRoute(
    {
      id: scenarioId,
      title: scenario.title,
      summary: (tour ? scenario.summary : scenario.why) ?? scenario.title,
      evidence:
        `Each step is the 3D machine's own ${tour ? "guided tour" : "failure scenario"} “${scenario.title}” ` +
        `(\`scripts/machine/machine-data/${file}\`), drawn in the machine's frames. ` +
        "Every step is illustrative: it shows what happens, not a recorded run.",
    },
    stops,
    input,
  );
}
