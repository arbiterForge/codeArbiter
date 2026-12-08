/// <reference lib="dom" />
/** concept-scenes.spec.ts - a concept page's opening scene in a real browser. */
import { expect, test } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

const scene = '.ca-concept-scene';

test('waits for the reader, then steps through the fix tour with red before green', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/concepts/test-first/');
  const root = page.locator(`${scene} .ca-scene`);
  await expect(root).toHaveAttribute('data-js', 'on');
  await expect(root.locator('.ca-scene__svg--wide')).toBeVisible();
  await page.waitForTimeout(3000);
  await expect(root).toHaveAttribute('data-step', '0');
  await root.locator('[data-scene-go="3"]').click();
  await expect(root.locator('.ca-scene__step[aria-current="step"]')).toContainText('Red first');
  await expect(root.locator('.ca-scene__svg--wide [data-el="s3"]')).toHaveAttribute('data-verdict', 'fail');
  await page.keyboard.press('ArrowRight');
  await expect(root).toHaveAttribute('data-step', '4');
});

test('links to the same scenario in the 3D machine', async ({ page }) => {
  await page.goto('/concepts/auditability/');
  const link = page.locator(`${scene} a`, { hasText: 'Play it in the 3D machine' });
  await expect(link).toHaveAttribute('href', /\/concepts\/machine\/#fault-trim-log$/);
  await link.click();
  await expect(page.locator('#fault-trim-log')).toBeVisible();
  // The link lands on the scenario's disclosure open, steps showing.
  await expect(page.locator('#fault-trim-log')).toHaveAttribute('open', '');
  await expect(page.locator('#fault-trim-log ol li').first()).toBeVisible();
});

test('a malformed fragment on the machine page raises no error', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.goto('/concepts/machine/#%E0%A4%A');
  await page.waitForLoadState('load');
  await page.waitForTimeout(300);
  expect(errors).toEqual([]);
});

test('the provenance page plays the drift it explains, with no lead to bridge a neighbouring tour', async ({ page }) => {
  await page.goto('/concepts/provenance-drift/');
  await expect(page.locator(`${scene} .ca-concept-scene__lead`)).toHaveCount(0);
  const steps = page.locator(`${scene} .ca-scene__step`);
  await expect(steps).toHaveCount(7);
  await expect(steps.filter({ hasText: 'knowledge.py stale' })).toHaveCount(1);
  await expect(steps.filter({ hasText: 'never decides whether the claim still holds' })).toHaveCount(1);
  await expect(steps.last()).toContainText('heals nothing');
});

test('the JIT page plays the read hook it explains', async ({ page }) => {
  await page.goto('/concepts/jit-context-injection/');
  const steps = page.locator(`${scene} .ca-scene__step`);
  await expect(steps).toHaveCount(7);
  await expect(steps.filter({ hasText: 'pre-read.py' })).toHaveCount(1);
  await expect(steps.filter({ hasText: 'unverified' })).toHaveCount(1);
  await expect(steps.last()).toContainText('approves no change');
});

test('a lane scene titles each step with its part and does not name it twice', async ({ page }) => {
  await page.goto('/concepts/checkpoints/');
  await expect(page.locator(`${scene} .ca-scene__step`).first()).toBeVisible();
  await expect(page.locator(`${scene} .ca-scene__step-at`)).toHaveCount(0);
});

test('each step names its part, and moving to a step announces it in words', async ({ page }) => {
  await page.goto('/concepts/smarts/');
  const steps = page.locator(`${scene} .ca-scene__step`);
  await expect(steps.first().locator('.ca-scene__step-at')).toContainText('At /ca:sprint lane');
  expect(await steps.locator('.ca-scene__step-at').count()).toBe(await steps.count());
  await page.locator(`${scene} [data-scene-go="3"]`).click();
  await expect(page.locator(`${scene} [data-scene-live]`)).toHaveText(/^Step 4 of 8: [^.]+\. At [^.]+\. \S/);
  await expect(page.locator(`${scene} .ca-concept-scene__hint`)).toBeVisible();
});

test('without JavaScript every step is listed, with its part and no instructions for missing controls', async ({ browser }) => {
  const context = await browser.newContext({ javaScriptEnabled: false });
  const page = await context.newPage();
  await page.goto('/concepts/test-first/');
  await expect(page.locator(`${scene} .ca-concept-scene__hint`)).toBeHidden();
  await expect(page.locator(`${scene} .ca-scene__step-at`).first()).toBeVisible();
  const steps = page.locator(`${scene} .ca-scene__step`);
  await expect(steps).toHaveCount(12);
  for (const step of await steps.all()) await expect(step).toBeVisible();
  await context.close();
});

test('fits a phone with the tall drawing and passes automated accessibility checks', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/concepts/checkpoints/');
  await expect(page.locator(`${scene} .ca-scene__svg--tall`)).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  const result = await new AxeBuilder({ page }).include(scene).withTags(['wcag2a', 'wcag2aa', 'wcag21aa']).analyze();
  expect(result.violations).toEqual([]);
});
