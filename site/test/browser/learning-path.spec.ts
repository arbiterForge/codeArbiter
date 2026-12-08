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
  await expect(links.first()).toContainText('5 modules · 51–56 min');
  await expect(route).toContainText('about 3½ to 4 hours of reading and practice, plus 4 lookups');
  await expect(route.locator('.ca-route-map__start').first()).toContainText('Start here if');
  await expect(route.locator('.ca-route-map__gate')).toHaveCount(4);
  // Each proof reads in a line on the route, and in full in its stage below.
  await expect(route.locator('.ca-route-map__gate').first()).toContainText("Doctor's H-03 probe is healthy");
  await expect(route.locator('.ca-route-map__gate').last()).toContainText('trace a hook from its ID to its audit record');
  await links.nth(2).click();
  await expect(page).toHaveURL(/#stage-3-governed-autonomy$/);
});

test('each stage below the route keeps its modules, times and proof', async ({ page }) => {
  await page.goto('/learn/');
  const stages = page.locator('[data-learning-stage]');
  await expect(stages).toHaveCount(4);
  await expect(stages.nth(0).locator('.ca-module-list li')).toHaveCount(5);
  await expect(stages.nth(3).locator('.ca-module-list li', { hasText: 'Configure scope' })).toContainText('Lookup');
  await expect(stages.nth(0).locator('.ca-module-list li', { hasText: 'Install and trust' })).toContainText('10–15 min');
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

test('with motion allowed the route draws itself as it scrolls in, in the built stylesheet', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  await page.goto('/learn/');
  const station = page.locator('.ca-route-map__station').first();
  // The built CSS must keep the scroll timeline: a minified shorthand that carries it is dropped.
  const supported = await page.evaluate(() => CSS.supports('animation-timeline', 'view()'));
  test.skip(!supported, 'This browser cannot tie animation to scrolling.');
  await expect(station).toHaveCSS('animation-name', 'ca-route-map-arrive');
  expect(await station.evaluate((element) => getComputedStyle(element, '::before').animationName)).toBe('ca-route-map-draw');
});

test('reduced motion, print and forced colours each show the whole route at rest', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/learn/');
  const first = page.locator('.ca-route-map__station').first();
  await expect(first).toHaveCSS('animation-name', 'none');
  // The lane segment is the station's ::before, which draws itself when motion is allowed.
  expect(await first.evaluate((element) => getComputedStyle(element, '::before').animationName)).toBe('none');
  await page.emulateMedia({ reducedMotion: 'no-preference', media: 'print' });
  await expect(page.locator(map)).toBeVisible();
  await expect(page.locator('.ca-route-map__station').first()).toHaveCSS('animation-name', 'none');
  await page.emulateMedia({ media: 'screen', forcedColors: 'active' });
  // The lane is drawn in the text colour, not the page colour, so it shows on any system theme.
  const colours = await page.evaluate(() => {
    const probe = (value: string) => {
      const element = document.body.appendChild(document.createElement('div'));
      element.style.cssText = `forced-color-adjust:none;background:${value}`;
      const colour = getComputedStyle(element).backgroundColor;
      element.remove();
      return colour;
    };
    const station = document.querySelector('.ca-route-map__station')!;
    return { lane: getComputedStyle(station, '::before').backgroundColor, text: probe('CanvasText'), canvas: probe('Canvas') };
  });
  expect(colours.lane).toBe(colours.text);
  expect(colours.lane).not.toBe(colours.canvas);
});

test('gold marks only the proofs and the capstone, even on hover', async ({ page }) => {
  await page.goto('/learn/');
  const gold = await page.evaluate(() => {
    const element = document.body.appendChild(document.createElement('span'));
    element.style.color = 'var(--ca-brand)';
    const colour = getComputedStyle(element).color;
    element.remove();
    return colour;
  });
  await expect(page.locator('.ca-route-map__title')).not.toHaveCSS('color', gold);
  await expect(page.locator('[data-learning-stage] .ca-kicker').first()).not.toHaveCSS('color', gold);
  await expect(page.locator('.ca-capstone .ca-kicker')).not.toHaveCSS('color', gold);
  await expect(page.locator('.ca-route-map__gate').first()).toHaveCSS('color', gold);
  const capstone = page.locator('.ca-route-map__station--capstone');
  await capstone.locator('a').hover();
  // The stop's colour eases over a transition that starts from gold, so read it once that ends.
  const stop = capstone.locator('.ca-route-map__stop');
  await stop.evaluate((element) => Promise.all(element.getAnimations().map((animation) => animation.finished)));
  expect(await stop.evaluate((element) => getComputedStyle(element).color)).toBe(gold);
});
