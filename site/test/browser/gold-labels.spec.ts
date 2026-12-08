import { expect, test, type Page } from '@playwright/test';

// DESIGN-SYSTEM.md, principle 5: gold identifies decisions, gates and primary actions. A label
// (a kicker, an eyebrow, a page's level and time, a role, a kind, a column header or an ordinal)
// informs, so it is signal blue, and a list marker is structure, so it is steel. Each selector is
// checked on a page that has it, so a label that is renamed or removed fails here, not silently.
const LABELS: Array<[selector: string, path: string]> = [
  ['.ca-kicker', '/learn/'],
  ['.ca-eyebrow', '/concepts/smarts/'],
  ['.ca-page-context__meta', '/enforcement/'],
  ['.ca-page-context__icon', '/enforcement/'],
  ['.ca-reader-journey__eyebrow', '/guides/opt-in-a-repo/'],
  ['.ca-reader-journey__number', '/guides/autonomous-sprints/'],
  ['.ca-concept-nav header > span', '/concepts/'],
  ['.ca-execution-map__number', '/concepts/'],
  ['.ca-smarts-comparison dt > span', '/concepts/smarts/'],
  ['.ca-decision-routes__role', '/concepts/smarts/'],
  ['.ca-checkpoint-map__role', '/concepts/checkpoints/'],
  ['.ca-scene__step-num', '/concepts/jit-context-injection/'],
  ['.ca-learning-stage__icon', '/learn/'],
  ['.ca-reference-map a > span', '/reference/'],
  ['.ca-reference-lead__kind', '/reference/skills/secret-handling/'],
  ['.sl-markdown-content th', '/hooks/'],
  ['.academy-overview__eyebrow', '/academy/'],
  ['.academy-command__label', '/academy/u04-initialize-projects/'],
  ['.academy-action__rail span', '/academy/u06-preview-and-advanced-surfaces/'],
  ['.ca-record-type span', '/product-tour/'],
  ['.ca-connection', '/product-tour/'],
  ['.ca-blueprint-number', '/product-tour/'],
];

/** The computed forms of the site's gold, so a comparison does not depend on how CSS spells it. */
async function golds(page: Page): Promise<string[]> {
  return page.evaluate(() => ['var(--ca-brand)', 'var(--ca-brand-bright)'].map((value) => {
    const probe = document.body.appendChild(document.createElement('span'));
    probe.style.color = value;
    const computed = getComputedStyle(probe).color;
    probe.remove();
    return computed;
  }));
}

test('labels are never gold, on every page that carries them', async ({ page }) => {
  const gold: string[] = [];
  for (const [selector, path] of LABELS) {
    await page.goto(path);
    const found = page.locator(selector);
    expect(await found.count(), `${path} has ${selector}`).toBeGreaterThan(0);
    const colours = await found.evaluateAll((labels) => labels.map((label) => getComputedStyle(label).color));
    const golden = await golds(page);
    if (colours.some((colour) => golden.includes(colour))) gold.push(`${path}: ${selector}`);
  }
  expect(gold).toEqual([]);
});

test('list markers are steel, not gold', async ({ page }) => {
  await page.goto('/enforcement/');
  const markers = await page.locator('.sl-markdown-content > ul > li').evaluateAll((items) =>
    items.slice(0, 3).map((item) => getComputedStyle(item, '::marker').color));
  expect(markers.length).toBeGreaterThan(0);
  const golden = await golds(page);
  for (const marker of markers) expect(golden).not.toContain(marker);
});

test('gold still marks decisions and actions: the proofs on the route and the links in prose', async ({ page }) => {
  await page.goto('/learn/');
  const golden = await golds(page);
  expect(golden).toContain(await page.locator('.ca-route-map__gate').first().evaluate((gate) => getComputedStyle(gate).color));
  // A prose link takes the site accent, which is the gold of an action.
  await page.goto('/enforcement/');
  const accent = await page.evaluate(() => {
    const probe = document.body.appendChild(document.createElement('span'));
    probe.style.color = 'var(--sl-color-text-accent)';
    const computed = getComputedStyle(probe).color;
    probe.remove();
    return computed;
  });
  await expect(page.locator('.sl-markdown-content p a').first()).toHaveCSS('color', accent);
});
