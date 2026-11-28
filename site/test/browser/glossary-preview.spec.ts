/// <reference lib="dom" />
/** glossary-preview.spec.ts - glossary terms on teaching pages, and their preview card. */
import { expect, test } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

const PAGES = ['/concepts/', '/concepts/gated-lanes/', '/guides/first-feature/', '/getting-started/quickstart/', '/faq/', '/overview/'];
const card = '.ca-term-card';

test('every term on the teaching pages links to an entry the glossary has', async ({ page }) => {
  await page.goto('/glossary/');
  const anchors = new Set(await page.locator('.sl-markdown-content h2[id]').evaluateAll((headings) => headings.map((h) => h.id)));
  expect(anchors.size).toBeGreaterThan(25);
  let seen = 0;
  for (const path of PAGES) {
    await page.goto(path);
    const terms = await page.locator('.sl-markdown-content a.ca-term').evaluateAll((links) =>
      links.map((link) => ({
        href: link.getAttribute('href') ?? '',
        slug: (link as HTMLElement).dataset.term ?? '',
        definition: (link as HTMLElement).dataset.termDef ?? '',
        inHeading: Boolean(link.closest('h1, h2, h3, h4, h5, h6, code, pre, table, summary')),
      })),
    );
    expect(terms.length, path).toBeGreaterThan(0);
    for (const term of terms) {
      expect(term.href, path).toMatch(new RegExp(`/glossary/#${term.slug}$`));
      expect(anchors.has(term.slug), `${path} links #${term.slug}`).toBe(true);
      expect(term.definition.length, `${path} #${term.slug}`).toBeGreaterThan(30);
      expect(term.inHeading, `${path} #${term.slug}`).toBe(false);
    }
    seen += terms.length;
  }
  expect(seen).toBeGreaterThan(20);
});

test('hovering a term shows its definition, which the pointer can move onto, and Escape closes it', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/concepts/gated-lanes/');
  const term = page.locator('.sl-markdown-content a.ca-term').first();
  const name = await term.getAttribute('data-term-name');
  const definition = (await term.getAttribute('data-term-def'))!.replace(/`/g, '');
  await term.hover();
  const preview = page.locator(card);
  await expect(preview).toBeVisible();
  await expect(preview.locator('.ca-term-card__name')).toHaveText(name!);
  await expect(preview.locator('.ca-term-card__def')).toHaveText(definition);
  await expect(preview).toHaveAttribute('aria-hidden', 'true');
  // Hoverable: the card stays while the pointer crosses to it and rests on it.
  await preview.hover();
  await page.waitForTimeout(400);
  await expect(preview).toBeVisible();
  // Dismissible without moving the pointer.
  await page.keyboard.press('Escape');
  await expect(preview).toBeHidden();
  // Leaving hides it.
  await term.hover();
  await expect(preview).toBeVisible();
  await page.mouse.move(5, 5);
  await expect(preview).toBeHidden();
});

test('keyboard focus shows the definition and a screen reader gets it as the description', async ({ page }) => {
  await page.goto('/concepts/gated-lanes/');
  const term = page.locator('.sl-markdown-content a.ca-term').first();
  const definition = (await term.getAttribute('data-term-def'))!.replace(/`/g, '');
  const described = await term.getAttribute('aria-describedby');
  expect(described).toBeTruthy();
  await expect(page.locator(`[id="${described}"]`)).toHaveText(definition);
  // A key press first, so the browser treats the focus as keyboard focus, as Tab would.
  await page.keyboard.press('Tab');
  await term.focus();
  await expect(term).toBeFocused();
  await expect(page.locator(card)).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.locator(card)).toBeHidden();
  await expect(term).toBeFocused();
});

test('without JavaScript a term is a plain link to its glossary entry', async ({ browser }) => {
  const context = await browser.newContext({ javaScriptEnabled: false });
  const page = await context.newPage();
  await page.goto('/concepts/gated-lanes/');
  const term = page.locator('.sl-markdown-content a.ca-term').first();
  const slug = await term.getAttribute('data-term');
  await expect(term).toHaveAttribute('href', new RegExp(`/glossary/#${slug}$`));
  await expect(page.locator(card)).toHaveCount(0);
  await term.click();
  await expect(page).toHaveURL(new RegExp(`/glossary/#${slug}$`));
  await context.close();
});

test('a tap follows the link instead of opening a card', async ({ browser }) => {
  const context = await browser.newContext({ hasTouch: true, isMobile: true, viewport: { width: 390, height: 844 } });
  const page = await context.newPage();
  await page.goto('/concepts/gated-lanes/');
  const term = page.locator('.sl-markdown-content a.ca-term').first();
  const slug = await term.getAttribute('data-term');
  await term.scrollIntoViewIfNeeded();
  await term.tap();
  await expect(page).toHaveURL(new RegExp(`/glossary/#${slug}$`));
  await context.close();
});

test('the open card passes automated accessibility checks and stays inside a phone screen', async ({ page }) => {
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto('/guides/first-feature/');
    const term = page.locator('.sl-markdown-content a.ca-term').first();
    await term.scrollIntoViewIfNeeded();
    await page.keyboard.press('Tab');
    await term.focus();
    const preview = page.locator(card);
    await expect(preview).toBeVisible();
    const box = (await preview.boundingBox())!;
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width).toBeLessThanOrEqual(width);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    const results = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze();
    expect(results.violations, `${width}px`).toEqual([]);
  }
});

test('terms stay readable in forced colours and do not animate with reduced motion', async ({ page }) => {
  await page.emulateMedia({ forcedColors: 'active', reducedMotion: 'reduce' });
  await page.goto('/concepts/gated-lanes/');
  const term = page.locator('.sl-markdown-content a.ca-term').first();
  await expect(term).toHaveCSS('text-decoration-line', 'underline');
  await term.hover();
  const preview = page.locator(card);
  await expect(preview).toBeVisible();
  await expect(preview).toHaveCSS('animation-name', 'none');
  const colours = await preview.evaluate((element) => {
    const style = getComputedStyle(element);
    return { border: style.borderTopStyle, color: style.color, background: style.backgroundColor };
  });
  expect(colours.border).toBe('solid');
  expect(colours.color).not.toBe(colours.background);
});

test('the glossary page links no terms of its own', async ({ page }) => {
  await page.goto('/glossary/');
  await expect(page.locator('.sl-markdown-content a.ca-term')).toHaveCount(0);
});

test('print shows a term as plain text and never the card', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/concepts/gated-lanes/');
  const term = page.locator('.sl-markdown-content a.ca-term').first();
  await term.hover();
  await expect(page.locator(card)).toBeVisible();
  await page.emulateMedia({ media: 'print' });
  await expect(page.locator(card)).toBeHidden();
  await expect(term).toHaveCSS('text-decoration-line', 'none');
});
