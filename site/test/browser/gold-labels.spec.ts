import { expect, test } from '@playwright/test';

// DESIGN-SYSTEM.md, principle 5: gold identifies decisions, gates and primary actions, so a section
// label (a kicker or an eyebrow) is never gold. These pages carry the site's labels.
const PAGES = ['/', '/learn/', '/concepts/smarts/', '/concepts/checkpoints/', '/concepts/jit-context-injection/', '/product-tour/', '/concepts/workflow-routes/', '/guides/first-feature/'];

test('section labels are never gold', async ({ page }) => {
  const gold: string[] = [];
  for (const path of PAGES) {
    await page.goto(path);
    const found = await page.evaluate(() => {
      const colour = (value: string) => {
        const probe = document.body.appendChild(document.createElement('span'));
        probe.style.color = value;
        const computed = getComputedStyle(probe).color;
        probe.remove();
        return computed;
      };
      const golds = new Set([colour('var(--ca-brand)'), colour('var(--ca-brand-bright)')]);
      return [...document.querySelectorAll<HTMLElement>('.ca-kicker, .ca-eyebrow')]
        .filter((label) => golds.has(getComputedStyle(label).color))
        .map((label) => label.textContent?.trim() ?? '');
    });
    expect(await page.locator('.ca-kicker, .ca-eyebrow').count(), `${path} has labels to check`).toBeGreaterThan(0);
    gold.push(...found.map((text) => `${path}: ${text}`));
  }
  expect(gold).toEqual([]);
});
