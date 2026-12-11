import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative, sep } from 'node:path';
import { expect, test, type Page } from '@playwright/test';

// DESIGN-SYSTEM.md, principle 5: gold identifies decisions, gates and primary actions. A label
// (a kicker, an eyebrow, a page's level and time, a role, a kind, a column header or an ordinal)
// informs, so it is signal blue, and a list marker is structure, so it is steel. Each selector is
// checked on a page that has it, so a label that is renamed or removed fails here, not silently.
// The check is for signal blue itself: a component's own paragraph rule can grey a label as
// easily as gild it.
const LABELS: Array<[selector: string, path: string]> = [
  ['.ca-kicker', '/learn/'],
  ['.ca-eyebrow', '/concepts/smarts/'],
  ['.ca-page-context__meta', '/enforcement/'],
  ['.ca-page-context__icon', '/enforcement/'],
  ['.ca-reader-journey__eyebrow', '/guides/opt-in-a-repo/'],
  ['.ca-reader-journey__number', '/guides/autonomous-sprints/'],
  ['.ca-concept-nav header > span', '/concepts/'],
  ['.ca-execution-map__number', '/concepts/'],
  ['.ca-execution-map__role', '/concepts/gated-lanes/'],
  ['.ca-smarts-comparison dt > span', '/concepts/smarts/'],
  ['.ca-decision-routes__role', '/concepts/smarts/'],
  ['.ca-checkpoint-map__role', '/concepts/checkpoints/'],
  ['.ca-scene__step-num', '/concepts/jit-context-injection/'],
  ['.ca-learning-stage__icon', '/learn/'],
  ['.ca-reference-map a > span', '/reference/'],
  ['.ca-reference-lead__kind', '/reference/skills/secret-handling/'],
  ['.sl-markdown-content th', '/hooks/'],
  ['.academy-overview__eyebrow', '/academy/'],
  ['.academy-action__rail span', '/academy/u06-preview-and-advanced-surfaces/'],
  ['.ca-record-type span', '/product-tour/'],
  ['.ca-connection', '/product-tour/'],
  ['.ca-blueprint-number', '/product-tour/'],
];

/** Frame titles, such as the bar over an Academy command, are muted like a code block's title. */
const FRAME_TITLES: Array<[selector: string, path: string]> = [
  ['.academy-command__label', '/academy/u04-initialize-projects/'],
];

/** The computed form of each colour, so a comparison does not depend on how CSS spells it. */
async function computed(page: Page, values: string[]): Promise<string[]> {
  return page.evaluate((list) => list.map((value) => {
    const probe = document.body.appendChild(document.createElement('span'));
    probe.style.color = value;
    const colour = getComputedStyle(probe).color;
    probe.remove();
    return colour;
  }), values);
}
const golds = (page: Page) => computed(page, ['var(--ca-brand)', 'var(--ca-brand-bright)']);
const signalBlue = async (page: Page) => (await computed(page, ['var(--ca-info)']))[0];

/** Every built page with an element whose class contains `kicker` or `eyebrow`, read from the static
 * output the preview serves. Components name their own, such as `.ca-concept-scene__kicker` and
 * `.ca-atlas .eyebrow`; a label under another class name is checked only where its kind is listed. */
function pagesWithKickers(): string[] {
  const root = join(process.cwd(), 'dist');
  const found: string[] = [];
  const walk = (directory: string) => {
    for (const name of readdirSync(directory)) {
      const path = join(directory, name);
      if (statSync(path).isDirectory()) walk(path);
      else if (name === 'index.html' && /class="[^"]*(?:eyebrow|kicker)/.test(readFileSync(path, 'utf8'))) {
        const route = relative(root, directory).split(sep).join('/');
        found.push(route ? `/${route}/` : '/');
      }
    }
  };
  walk(root);
  return found.sort();
}

test('labels are signal blue, on every page that carries them', async ({ page }) => {
  const wrong: string[] = [];
  for (const [selector, path] of LABELS) {
    await page.goto(path);
    const found = page.locator(selector);
    expect(await found.count(), `${path} has ${selector}`).toBeGreaterThan(0);
    const colours = await found.evaluateAll((labels) => labels.map((label) => getComputedStyle(label).color));
    const blue = await signalBlue(page);
    if (colours.some((colour) => colour !== blue)) wrong.push(`${path}: ${selector} (${[...new Set(colours)].join(', ')})`);
  }
  expect(wrong).toEqual([]);
});

test('every element whose class names a kicker or eyebrow is signal blue, on every page and in every component', async ({ page }) => {
  // Most built pages carry one, such as the glossary card's kicker, so this visits well over a hundred.
  test.setTimeout(240_000);
  const pages = pagesWithKickers();
  expect(pages.length).toBeGreaterThan(10);
  const wrong: string[] = [];
  for (const path of pages) {
    await page.goto(path);
    const blue = await signalBlue(page);
    const off = await page.locator('[class*="kicker"], [class*="eyebrow"]').evaluateAll((labels, colour) => labels
      .filter((label) => getComputedStyle(label).color !== colour)
      .map((label) => label.textContent?.trim().slice(0, 40)), blue);
    wrong.push(...off.map((text) => `${path}: ${text}`));
  }
  expect(wrong).toEqual([]);
});

test('frame titles are muted, never gold', async ({ page }) => {
  for (const [selector, path] of FRAME_TITLES) {
    await page.goto(path);
    const found = page.locator(selector);
    expect(await found.count(), `${path} has ${selector}`).toBeGreaterThan(0);
    const golden = await golds(page);
    for (const colour of await found.evaluateAll((titles) => titles.map((title) => getComputedStyle(title).color))) {
      expect(golden).not.toContain(colour);
    }
  }
});

test('list markers are steel, on bulleted and numbered lists', async ({ page }) => {
  for (const [path, list] of [['/enforcement/', 'ul'], ['/guides/overriding-a-gate/', 'ol']] as const) {
    await page.goto(path);
    const markers = await page.locator(`.sl-markdown-content > ${list} > li`).evaluateAll((items) =>
      items.slice(0, 3).map((item) => getComputedStyle(item, '::marker').color));
    expect(markers.length, `${path} has a ${list}`).toBeGreaterThan(0);
    const [steel] = await computed(page, ['var(--ca-steel)']);
    for (const marker of markers) expect(marker, `${path} ${list} marker`).toBe(steel);
  }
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
