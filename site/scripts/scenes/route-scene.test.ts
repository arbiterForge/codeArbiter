import { describe, expect, it } from "vitest";
import { buildLaneScene, buildScenarioScene, routeCaption, routeSceneInput } from "./route-scene";
import { validateScene } from "./scene";

const input = routeSceneInput();
const lanes = Object.entries(input.parts).filter(([, part]) => part.kind === "Lane" && (part.route?.length ?? 0) > 0).map(([id]) => id);

describe("lane scenes", () => {
  it("builds a valid scene for every lane the machine model routes", () => {
    expect(lanes.length).toBeGreaterThan(20);
    for (const lane of lanes) expect(validateScene(buildLaneScene(lane, input)), lane).toEqual([]);
  });

  it("walks the lane's route in order, one step per stop, framed by the machine key", () => {
    const scene = buildLaneScene("ca-feature", input);
    const route = input.parts["ca-feature"].route!;
    expect(scene.steps).toHaveLength(route.length);
    scene.steps.forEach((step, index) => {
      const node = scene.nodes.find((candidate) => candidate.id === step.focus)!;
      const part = input.parts[route[index][0]];
      expect(node.part).toBe(route[index][0]);
      expect(node.shape).toBe(input.kindFrames[part.kind]);
      expect(node.zone).toBe(input.zones[part.zone].name);
      expect(step.caption).toBe(routeCaption(route[index][2]));
    });
  });

  it("renders the route's command placeholders as commands", () => {
    expect(routeCaption("You run {{feature}} with a description.")).toBe("You run `/ca:feature` with a description.");
    expect(routeCaption("Then {{commit}} closes it.")).toBe("Then `/ca:commit` closes it.");
    expect(routeCaption("Run {{add-dep pkg}} first.")).toBe("Run `/ca:add-dep pkg` first.");
  });

  it("keeps the machine's meanings: a failing test or refusal is red, a gate or a question for you is gold", () => {
    const fix = buildLaneScene("ca-fix", input);
    const verdicts = input.parts["ca-fix"].route!.map(([, verdict]) => verdict);
    fix.steps.forEach((step, index) => {
      const expected = { gate: "decide", ask: "decide", pass: "pass", fail: "fail", stop: "block", block: "block" }[verdicts[index]] ?? "run";
      expect(step.verdict, `${index}: ${verdicts[index]}`).toBe(expected);
    });
    expect(fix.steps.some((step) => step.verdict === "fail")).toBe(true);
  });

  it("labels every step illustrative and names the sources the route is traced from", () => {
    const scene = buildLaneScene("ca-sprint", input);
    for (const step of scene.steps) expect(step.illustrative).toBe(true);
    expect(scene.evidence).toContain("`/ca:sprint`");
    for (const source of input.parts["ca-sprint"].source ?? []) expect(scene.evidence).toContain(source);
    expect(scene.evidence).toContain("not a recorded run");
  });

  it("colours a guard-ring part red only when it refuses something", () => {
    const scene = buildScenarioScene("tour-why-gates", input);
    const tone = (part: string) => scene.nodes.find((node) => node.part === part)?.tone;
    expect(tone("guard-bash")).toBe("danger");
    expect(tone("persona-injector")).toBe("steel");
    expect(tone("guard-ring")).toBe("danger");
    expect(input.refusers.has("guard-bash")).toBe(true);
    expect(input.refusers.has("persona-injector")).toBe(false);
  });

  it("refuses a part that is not a routed lane", () => {
    expect(() => buildLaneScene("guard-bash", input)).toThrow(/not a routed lane/);
  });
});

describe("scenario scenes", () => {
  const scenarios = [...input.tours, ...input.faults].filter((scenario) => (scenario.steps ?? []).filter((step) => step.at).length >= 2);

  it("builds a valid scene for every guided tour and failure scenario in the machine", () => {
    expect(scenarios.length).toBeGreaterThan(20);
    for (const scenario of scenarios) expect(validateScene(buildScenarioScene(scenario.id, input)), scenario.id).toEqual([]);
  });

  it("keeps each step's own part, title and words, in order", () => {
    const tour = input.tours.find((candidate) => candidate.id === "tour-fix")!;
    const scene = buildScenarioScene("tour-fix", input);
    const steps = (tour.steps ?? []).filter((step) => step.at);
    expect(scene.steps).toHaveLength(steps.length);
    const focused = (index: number) => scene.nodes.find((node) => node.id === scene.steps[index].focus)!;
    steps.forEach((step, index) => {
      expect(focused(index).part).toBe(step.at);
      expect(scene.steps[index].title).toBe(step.title);
      expect(scene.steps[index].caption).toBe(routeCaption(step.text));
    });
    expect(scene.steps.some((step) => step.verdict === "fail")).toBe(true);
    expect(scene.steps.some((step) => step.verdict === "decide")).toBe(true);
  });

  it("stays on one node for consecutive steps at the same part", () => {
    const tour = input.tours.find((candidate) => candidate.id === "tour-sprint")!;
    const [first, second] = tour.steps ?? [];
    expect(first.at).toBe(second.at);
    const scene = buildScenarioScene("tour-sprint", input);
    expect(scene.steps[1].focus).toBe(scene.steps[0].focus);
    expect(scene.steps[1].reveal).toEqual([]);
    expect(scene.steps[1].travel).toEqual([]);
    const parts = scene.nodes.map((node) => node.part);
    parts.slice(1).forEach((part, index) => expect(part, `node ${index + 1}`).not.toBe(parts[index]));
  });

  it("frames a failure scenario with why the mistake looks reasonable, and names its source", () => {
    const fault = input.faults.find((candidate) => candidate.id === "fault-trim-log")!;
    const scene = buildScenarioScene("fault-trim-log", input);
    expect(scene.summary).toBe(fault.why);
    expect(scene.steps.find((step) => step.title === "BLOCKED [H-05]")?.verdict).toBe("block");
    expect(scene.evidence).toContain("faults.json");
    expect(scene.evidence).toContain("not a recorded run");
    for (const step of scene.steps) expect(step.illustrative).toBe(true);
  });

  it("refuses an id that is not a scenario with steps", () => {
    expect(() => buildScenarioScene("tour-nowhere", input)).toThrow(/not a tour or failure scenario/);
    // tour-force-push is listed among the faults only as a reference to the tour.
    expect(buildScenarioScene("tour-force-push", input).evidence).toContain("guided tour");
  });
});
