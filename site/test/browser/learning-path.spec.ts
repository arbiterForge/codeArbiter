/// <reference lib="dom" />
/** learning-path.spec.ts - the Learning Path's route map: plain links in order, readable at every
 * width, in print and in forced colours, and still without motion when motion is reduced. */
import { expect, test } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

const map = '.ca-route-map';

test('the route lists four stages and the capstone, each linking to its section', async ({ page }) => {
  await page.goto('/learn/');
  const route = page.getByRole('navigation', { name: 'The route' });
  await expect(route).toBeVisible();
  const links = route.locator('ol > li > a');
  await expect(links).toHaveCount(5);
  const hrefs = await links.evaluateAll((items) => items.map((item) => item.getAttribute('href') ?? ''));
  expect(hrefs).toEqual(['#stage-1-foundation', '#stage-2-daily-operation', '#stage-3-governed-autonomy', '#stage-4-power-user', '#power-user-capstone']);
  for (const href of hrefs) await expect(page.locator(href)).toHaveCount(1);
  await expect(links.first()).toContainText('Foundation');
  await expect(links.first()).toContainText('5 modules · 50 min');
  await expect(route.locator('.ca-route-map__start').first()).toContainText('Start here if');
  await expect(route.locator('.ca-route-map__gate')).toHaveCount(4);
  await links.nth(2).click();
  await expect(page).toHaveURL(/#stage-3-governed-autonomy$/);
});

test('each stage below the route keeps its modules, times and proof', async ({ page }) => {
  await page.goto('/learn/');
  const stages = page.locator('[data-learning-stage]');
  await expect(stages).toHaveCount(4);
  await expect(stages.nth(0).locator('.ca-module-list li')).toHaveCount(5);
  await expect(stages.nth(3).locator('.ca-module-list li', { hasText: 'Configure scope' })).toContainText('Lookup');
  await expect(stages.nth(0).locator('.ca-learning-proof code')).toHaveText('$ca-status');
  await expect(stages.nth(2)).toContainText('no second approval of its spec and plan');
});

test('without JavaScript the route is the same plain links', async ({ browser }) => {
  const context = await browser.newContext({ javaScriptEnabled: false });
  const page = await context.newPage();
  await page.goto('/learn/');
  await expect(page.locator(`${map} ol > li > a`)).toHaveCount(5);
  await expect(page.locator('[data-learning-stage]')).toHaveCount(4);
  await context.close();
});

test('the route fits a phone and passes automated accessibility checks', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/learn/');
  await page.locator(map).scrollIntoViewIfNeeded();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  const results = await new AxeBuilder({ page }).include(map).analyze();
  expect(results.violations.map((violation) => violation.id)).toEqual([]);
});

test('reduced motion, print and forced colours each show the whole route at rest', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/learn/');
  await expect(page.locator('.ca-route-map__station').first()).toHaveCSS('animation-name', 'none');
  await page.emulateMedia({ reducedMotion: 'no-preference', media: 'print' });
  await expect(page.locator(map)).toBeVisible();
  await expect(page.locator('.ca-route-map__station').first()).toHaveCSS('animation-name', 'none');
  await page.emulateMedia({ media: 'screen', forcedColors: 'active' });
  const lane = await page.locator('.ca-route-map__station').first().evaluate((element) => getComputedStyle(element, '::before').backgroundColor);
  expect(lane).not.toBe('rgba(0, 0, 0, 0)');
});
