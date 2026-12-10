import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative, sep } from 'node:path';

// Every hand-written page, and a sample of the generated reference and Academy pages, which share
// a few templates, checked by axe against WCAG 2.2 A and AA at a phone width, where narrow layouts
// break first; and one page of each kind again at a desktop width, where the sidebars show.
// Component specs check their own parts more closely; this catches what falls between them.
const GENERATED = /^\/(?:reference|academy)\//;
const SAMPLE = [
  '/reference/', '/reference/commands/feature/', '/reference/skills/secret-handling/',
  '/reference/configuration/', '/reference/tribunal-lenses/appsec/',
  '/academy/', '/academy/u04-initialize-projects/', '/academy/u06-preview-and-advanced-surfaces/',
];

const DESKTOP = [
  '/', '/overview/', '/getting-started/install/', '/learn/', '/guides/', '/guides/feature-lane/',
  '/concepts/', '/concepts/smarts/', '/concepts/machine/', '/enforcement/', '/hooks/', '/glossary/',
  '/codearbiter-directory/', '/product-tour/', ...SAMPLE,
];

function pages(): string[] {
  const root = join(process.cwd(), 'dist');
  const found: string[] = [];
  const walk = (directory: string) => {
    for (const name of readdirSync(directory)) {
      const path = join(directory, name);
      if (statSync(path).isDirectory()) { walk(path); continue; }
      if (name !== 'index.html') continue;
      // A moved page leaves a redirect stub, which has nothing to check.
      if (/<meta http-equiv="refresh"/i.test(readFileSync(path, 'utf8'))) continue;
      const route = relative(root, directory).split(sep).join('/');
      found.push(route ? `/${route}/` : '/');
    }
  };
  walk(root);
  return [...found.filter((route) => !GENERATED.test(route)), ...SAMPLE].sort();
}

/** Code blocks, diagrams and tables gain keyboard focus from a script once they are found to
 * scroll; check the page as a keyboard reader meets it, after that has happened. */
async function settled(page: Page): Promise<string[]> {
  const unfocusable = () => page.evaluate(() => [...document.querySelectorAll<HTMLElement>(
    '.expressive-code pre, .sl-markdown-content .ca-diagram, .sl-markdown-content .ca-table-shell',
  // A region in a closed disclosure is not laid out yet; it is checked once a reader opens it.
  )].filter((region) => region.checkVisibility() && region.scrollWidth > region.clientWidth + 1 && !region.hasAttribute('tabindex'))
    .map((region) => `${region.tagName.toLowerCase()}.${String(region.className).split(' ')[0]} (${region.scrollWidth}/${region.clientWidth})`));
  for (let attempt = 0; attempt < 25; attempt++) {
    if ((await unfocusable()).length === 0) return [];
    await page.waitForTimeout(200);
  }
  return unfocusable();
}

test('a captioned diagram that scrolls keeps its caption as its name, and says it scrolls', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 900 });
  await page.goto('/enforcement/');
  const figure = page.locator('.sl-markdown-content figure.ca-diagram', { has: page.locator('figcaption') }).first();
  await expect(figure).toHaveAttribute('tabindex', '0');
  const caption = (await figure.locator(':scope > figcaption').innerText()).trim();
  await expect(figure).toHaveAccessibleName(caption);
  await expect(figure).toHaveAccessibleDescription('Scrolls sideways.');
  // At a width where it fits, everything the script added is gone again.
  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(figure).not.toHaveAttribute('tabindex', /.*/);
  for (const attribute of ['aria-labelledby', 'aria-describedby', 'aria-label']) await expect(figure).not.toHaveAttribute(attribute, /.*/);
});

const RUNS: Array<[name: string, width: number, routes: () => string[]]> = [
  ['every page', 390, pages],
  ['one page of each kind', 1280, () => DESKTOP],
];

for (const [name, width, list] of RUNS) {
  test(`${name} passes automated WCAG 2.2 AA checks at ${width}px`, async ({ page }) => {
    test.setTimeout(300_000);
    await page.setViewportSize({ width, height: 900 });
    const routes = list();
    expect(routes.length).toBeGreaterThan(width === 390 ? 60 : 15);
    const violations: string[] = [];
    for (const route of routes) {
      await page.goto(route);
      for (const region of await settled(page)) violations.push(`${route} scrolls without keyboard focus: ${region}`);
      const result = await new AxeBuilder({ page })
        .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
        .analyze();
      for (const violation of result.violations) {
        violations.push(`${route} ${violation.id}: ${violation.nodes.map((node) => node.target.join(' ')).join(', ')}`);
      }
    }
    expect(violations).toEqual([]);
  });
}
