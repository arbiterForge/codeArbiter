/** learning-path.ts - the Learning Path's four stages and capstone, as data.
 *
 * `/learn/` renders its route map (LearningRoute.astro) and each stage (LearningStage.astro) from
 * this file, so the map's module counts and times can never disagree with the stages below it.
 * `test/content/learning-path.test.ts` checks that every module link resolves, that each module's
 * time is the one its page states, that the stage times add up to the page's stated total, and
 * that the map follows the page's headings.
 *
 * Text may use `backticks` for code; nothing else is markup.
 */

export interface LearningModule {
  /** Site path below the base, without a leading slash, such as `getting-started/install/`. */
  href: string;
  label: string;
  /** The time the linked page states for itself, in minutes: `minutes` alone, or `minutes` to
   * `maxMinutes` where it states a range. A lookup, such as a reference page, a section of a page
   * read earlier or a page whose time depends on the reader's problem, has none.
   * `test/content/learning-path.test.ts` holds each value to its page's `journey.time`. */
  minutes?: number;
  maxMinutes?: number;
}

export interface LearningStage {
  /** The anchor of the stage's `## Stage N: Name` heading on the page. */
  id: string;
  number: number;
  name: string;
  /** An ArbiterIcon name. */
  icon: "start" | "workflow" | "sprint" | "understand";
  target: string;
  headline: string;
  intro: string;
  /** Who should begin at this stage. */
  startIf: string;
  modules: LearningModule[];
  proof: string;
  /** The proof in a line, for the route; the stage section below states it in full. */
  proofLine: string;
}

export const LEARNING_STAGES: LearningStage[] = [
  {
    id: "stage-1-foundation",
    number: 1,
    name: "Foundation",
    icon: "start",
    target: "a verified install",
    headline: "Know what is enforcing your repository.",
    intro:
      "Choose one host, install its adapter, opt a disposable repository in, and prove the blocking hook actually runs. This is the minimum trustworthy starting point.",
    startIf: "codeArbiter is not installed yet, or you have never seen it refuse something.",
    modules: [
      { href: "overview/", label: "Understand the promise and request flow", minutes: 6 },
      { href: "concepts/machine/", label: "See the model, the harness and the hooks as one machine", minutes: 15 },
      { href: "getting-started/choose-your-host/", label: "Choose Claude Code, Codex, or Pi", minutes: 5 },
      { href: "getting-started/install/", label: "Install and trust the adapter", minutes: 10, maxMinutes: 15 },
      { href: "getting-started/quickstart/", label: "Protect a disposable repository", minutes: 15 },
    ],
    proof:
      "Doctor reports a healthy H-03 live-fire probe, and `$ca-status` or its host-native equivalent names your branch, stage, tasks, and questions.",
    proofLine: "Doctor's H-03 probe is healthy and status names your branch",
  },
  {
    id: "stage-2-daily-operation",
    number: 2,
    name: "Daily operation",
    icon: "workflow",
    target: "choose the right lane",
    headline: "Turn ordinary development work into repeatable evidence.",
    intro:
      "Learn the difference between new behavior, a known defect, investigation, dependency risk, and an architectural decision. The power move is choosing the smallest correct lane before work begins.",
    startIf: "it is installed and you want everyday work to take the right lane.",
    modules: [
      { href: "concepts/gated-lanes/", label: "Learn the gated-lane model", minutes: 6 },
      { href: "concepts/machine/#zone-lanes", label: "Compare each lane's route and stops" },
      { href: "guides/feature-lane/", label: "Build a feature end to end", minutes: 15 },
      { href: "reference/commands/fix/", label: "Fix a confirmed defect test-first" },
      { href: "guides/adding-a-dependency/", label: "Add a dependency safely", minutes: 10, maxMinutes: 20 },
      { href: "guides/recording-adrs/", label: "Record an architecture decision", minutes: 10 },
      { href: "guides/overriding-a-gate/", label: "Use an override without hiding it", minutes: 9 },
    ],
    proof:
      "Given a feature, a failing behavior with unknown cause, and a known regression, you can explain why they route to `feature`, `debug`, and `fix` respectively.",
    proofLine: "You can say why three changes take the feature, debug and fix lanes",
  },
  {
    id: "stage-3-governed-autonomy",
    number: 3,
    name: "Governed autonomy",
    icon: "sprint",
    target: "delegate without losing control",
    headline: "Approve the destination, then audit the decisions.",
    intro:
      "An autonomous sprint is not a longer prompt. Your request authorizes the agreed work, with no second approval of its spec and plan. The sprint keeps those artifacts, its work items and a log of material decisions, and uses SMARTS for genuinely hard trade-offs. It stops the affected work for what it may not decide alone: your explicit stop, an unauthorized irreversible operation, a sandbox denial, a genuinely consequential product decision, or a security, secrets, migration or publication control. By default it ends with an open pull request.",
    startIf: "you already work in lanes and want to hand a sprint the routine decisions.",
    modules: [
      { href: "guides/autonomous-sprints/", label: "Run a resumable sprint", minutes: 15, maxMinutes: 20 },
      { href: "concepts/smarts/", label: "Read and challenge SMARTS verdicts", minutes: 12, maxMinutes: 15 },
      { href: "concepts/checkpoints/", label: "Use checkpoints for periodic review", minutes: 10, maxMinutes: 15 },
      { href: "concepts/provenance-drift/", label: "Detect context drift", minutes: 12 },
      { href: "concepts/auditability/", label: "Assemble the audit story", minutes: 12, maxMinutes: 15 },
    ],
    proof:
      "You can locate the sprint's spec, plan, work items, logged decisions with their confidence, and exact PR head without relying on chat history.",
    proofLine: "You can trace a sprint from its records, not the chat",
  },
  {
    id: "stage-4-power-user",
    number: 4,
    name: "Power user",
    icon: "understand",
    target: "diagnose and extend",
    headline: "Operate the system from source-backed evidence.",
    intro:
      "Power users do not memorize every hook or environment variable. They know where state lives, how to trace a verdict to source, how to recover a stale install, and which changes require a specialist lane.",
    startIf: "you maintain, audit or extend codeArbiter for a team.",
    modules: [
      { href: "codearbiter-directory/", label: "Read the repository-owned state store", minutes: 4 },
      { href: "reference/configuration/", label: "Configure scope and runtime behavior" },
      { href: "hooks/", label: "Trace a hook from event to verdict", minutes: 5 },
      { href: "enforcement/", label: "Understand blocking and fail-loud behavior", minutes: 12 },
      { href: "guides/troubleshooting/", label: "Diagnose installation and runtime failures" },
      { href: "guides/releasing-a-version/", label: "Cut a target-aware release", minutes: 15 },
      { href: "feature-forge/using-preview-features/", label: "Evaluate previews without confusing them with stable features", minutes: 10 },
    ],
    proof:
      "Starting from a hook ID, you can find its event, blocking behavior, implementation source, relevant configuration, remediation path, and durable audit record.",
    proofLine: "You can trace a hook from its ID to its audit record",
  },
];

/** The capstone that ends the route. */
export const LEARNING_CAPSTONE = {
  id: "power-user-capstone",
  name: "Capstone",
  target: "prove the entire operating loop",
  tasks: 8,
};

/** The minutes a stage takes by its pages' own times, at the least and at the most, and how many
 * of its modules are lookups with no time of their own. */
export function stageTime(stage: LearningStage): { minutes: number; maxMinutes: number; lookups: number } {
  return {
    minutes: stage.modules.reduce((sum, module) => sum + (module.minutes ?? 0), 0),
    maxMinutes: stage.modules.reduce((sum, module) => sum + (module.maxMinutes ?? module.minutes ?? 0), 0),
    lookups: stage.modules.filter((module) => module.minutes === undefined).length,
  };
}

/** "46 min", "51–56 min", or "50–60 min + 2 lookups". */
export function stageTimeLabel(stage: LearningStage): string {
  const { minutes, maxMinutes, lookups } = stageTime(stage);
  const range = maxMinutes > minutes ? `${minutes}–${maxMinutes}` : `${minutes}`;
  const lookup = lookups === 0 ? "" : lookups === 1 ? " + a lookup" : ` + ${lookups} lookups`;
  return `${range} min${lookup}`;
}

/** A span of minutes as hours to the nearest half: "about 3½ to 4 hours". */
export function hoursLabel(minutes: number, maxMinutes: number): string {
  const half = (value: number) => {
    const halves = Math.round(value / 30);
    const whole = Math.floor(halves / 2);
    return halves % 2 === 0 ? `${whole}` : whole === 0 ? "½" : `${whole}½`;
  };
  const low = half(minutes);
  const high = half(maxMinutes);
  return low === high ? `about ${low} hours` : `about ${low} to ${high} hours`;
}

/** Text with `backticks` as HTML with code elements, everything else escaped. */
export function inlineCodeHtml(text: string): string {
  const escape = (value: string) => value.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  return text
    .split(/(`[^`]+`)/)
    .map((piece, index) => (index % 2 === 1 ? `<code>${escape(piece.slice(1, -1))}</code>` : escape(piece)))
    .join("");
}
