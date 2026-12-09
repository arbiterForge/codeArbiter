import { test, expect, type Page } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import { execFileSync } from 'node:child_process';
import { mkdirSync, readdirSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import { join, relative, sep } from 'node:path';

const targets = ['review-and-ship', 'investigate-and-fix'];
const tables = (page: Page) => page.locator('table[data-ca-table="stacked"]');
const values = (page: Page) => page.locator('.ca-table-cell-value').allTextContents();
const exampleLines = (page: Page) => page.locator('.expressive-code .ec-line .code').allTextContents();

/** Every built page that holds a table, read from the static output the preview serves. */
function pagesWithTables(): string[] {
  const root = join(process.cwd(), 'dist');
  const found: string[] = [];
  const walk = (directory: string) => {
    for (const name of readdirSync(directory)) {
      const path = join(directory, name);
      if (statSync(path).isDirectory()) walk(path);
      else if (name === 'index.html' && readFileSync(path, 'utf8').includes('class="ca-table-shell')) {
        const route = relative(root, directory).split(sep).join('/');
        found.push(route ? `/${route}/` : '/');
      }
    }
  };
  walk(root);
  return found.sort();
}

/** Compare the layout with its content-box query, not the outer viewport width. Each table
 * stacks below its own width, which the build writes on the shell in rem. */
async function assertPresentation(page: Page) {
  const layouts = await page.locator('.ca-table-shell--stackable').evaluateAll(shells => shells.map(shell => {
    const style = getComputedStyle(shell);
    const width = shell.getBoundingClientRect().width - parseFloat(style.borderLeftWidth) -
      parseFloat(style.borderRightWidth) - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
    const below = Number((shell as HTMLElement).dataset.caStackBelow);
    const stacked = width <= below * parseFloat(getComputedStyle(document.documentElement).fontSize);
    return { stacked, display: getComputedStyle(shell.querySelector('table')!).display,
      labels: Array.from(shell.querySelectorAll<HTMLElement>('.ca-table-cell-label'))
        .map(label => label.checkVisibility()) };
  }));
  expect(layouts.length).toBeGreaterThan(0);
  for (const layout of layouts) {
    expect(layout.display).toBe(layout.stacked ? 'block' : 'table');
    expect(layout.labels.length).toBeGreaterThan(0);
    expect(layout.labels.every(visible => visible === layout.stacked)).toBe(true);
  }
  return layouts;
}

/** Enlarge actual text through DevTools without waiting on disabled page-script events. */
async function enlargeText(page: Page) {
  const value = page.locator('.ca-table-cell-value').first();
  const before = await value.evaluate(node => parseFloat(getComputedStyle(node).fontSize));
  await page.evaluate(() => {
    const root = document.documentElement;
    root.style.fontSize = `${2 * parseFloat(getComputedStyle(root).fontSize)}px`;
  });
  const after = await value.evaluate(node => parseFloat(getComputedStyle(node).fontSize));
  expect(after).toBeCloseTo(before * 2, 1);
}

/** Page width alone misses text cut off inside a nested scroll container. */
async function inspectCells(page: Page) {
  return page.locator('.ca-table-shell--stackable').evaluateAll(shells => shells.map(shell => {
    const cellValues = Array.from(shell.querySelectorAll<HTMLElement>('.ca-table-cell-value'));
    const clips: string[] = [];
    for (const cell of cellValues) {
      const box = cell.getBoundingClientRect();
      const walker = document.createTreeWalker(cell, NodeFilter.SHOW_TEXT);
      let node: Node | null;
      while ((node = walker.nextNode())) {
        if (!node.textContent?.trim()) continue;
        const range = document.createRange(); range.selectNodeContents(node);
        for (const rect of Array.from(range.getClientRects())) {
          if (rect.width && (rect.left < box.left - 1 || rect.right > box.right + 1 ||
              rect.top < box.top - 1 || rect.bottom > box.bottom + 1 ||
              rect.left < -1 || rect.right > window.innerWidth + 1)) {
            clips.push(node.textContent!.slice(0, 100));
          }
        }
      }
    }
    const rect = shell.getBoundingClientRect();
    return { box: { x: rect.x + window.scrollX, y: rect.y + window.scrollY, width: rect.width, height: rect.height },
      clientWidth: shell.clientWidth, scrollWidth: shell.scrollWidth,
      cellCount: cellValues.length, clips, values: cellValues.map(cell => cell.textContent),
      columnCount: shell.querySelectorAll('thead th').length,
      rowCount: shell.querySelectorAll('tbody tr').length };
  }));
}

async function assertReadable(page: Page, examples = true) {
  const result = await inspectCells(page);
  expect(result.length).toBeGreaterThan(0);
  for (const table of result) {
    expect(table.cellCount).toBe(table.columnCount * table.rowCount);
    expect(table.scrollWidth).toBeLessThanOrEqual(table.clientWidth + 1);
    expect(table.clips).toEqual([]);
  }
  if (examples) for (const block of await page.locator('.expressive-code pre').evaluateAll(nodes => nodes.map(node => ({ client: node.clientWidth, scroll: node.scrollWidth })))) {
    expect(block.scroll).toBeLessThanOrEqual(block.client + 1);
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual((page.viewportSize()?.width ?? 0) + 1);
  return result;
}

for (const slug of targets) {
  for (const width of [320, 390, 768]) {
    test(`${slug}: every table cell remains readable at ${width}px with all content retained`, async ({ page }) => {
      await page.setViewportSize({ width: 1440, height: 1000 });
      await page.goto(`/guides/${slug}/`); await page.evaluate(() => document.fonts.ready);
      const original = await values(page);
      const code = await exampleLines(page);
      await expect(tables(page)).toHaveCount(slug === 'investigate-and-fix' ? 4 : 3);
      expect(original.length).toBeGreaterThan(20);
      await page.setViewportSize({ width, height: 1000 });
      expect(await values(page)).toEqual(original);
      expect(await exampleLines(page)).toEqual(code);
      await assertReadable(page);
      await assertPresentation(page);
    });
  }
}

test('each table stacks at and below its own width and keeps its columns above it', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('/guides/review-and-ship/');
  const original = await values(page);
  const widths = await page.locator('.ca-table-shell--stackable').evaluateAll(shells =>
    shells.map(shell => Number((shell as HTMLElement).dataset.caStackBelow)));
  // The widths differ by table, so one fixed breakpoint would not exercise this.
  expect(new Set(widths).size).toBeGreaterThan(1);
  for (const step of [-1, 0, 1]) {
    // Change only the containing box, keeping viewport and original cell nodes fixed.
    await page.locator('.ca-table-shell--stackable').evaluateAll((shells, offset) => {
      for (const shell of shells as HTMLElement[]) {
        shell.style.boxSizing = 'content-box';
        shell.style.width = `${Number(shell.dataset.caStackBelow) + offset}rem`;
        shell.style.maxWidth = 'none';
      }
    }, step);
    const layouts = await assertPresentation(page);
    expect(layouts.every(layout => layout.stacked === (step <= 0))).toBe(true);
    expect(await values(page)).toEqual(original);
    await assertReadable(page);
  }
});

test('review host entries include readable Pi and every full command at 390px', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 1000 });
  await page.goto('/guides/review-and-ship/');
  const hostTable = tables(page).nth(1);
  await expect(hostTable.getByRole('columnheader', { name: 'Pi', exact: true })).toHaveCount(1);
  await expect(hostTable.getByRole('cell', { name: '/ca-pr --cleanup', exact: true })).toHaveCount(1);
  expect(await hostTable.locator('.ca-table-cell-value').allTextContents()).toContain('/ca-pr --watch 123');
  await assertReadable(page);
  // Native column names remain in the accessibility tree; decorative repeats do not.
  const semantics = await hostTable.ariaSnapshot();
  expect(semantics).toContain('columnheader "Pi"');
  expect(semantics).toContain('cell "/ca-pr --cleanup"');
  await expect(hostTable.locator('.ca-table-cell-label').first()).toHaveAttribute('aria-hidden', 'true');
});

// 1180px is the narrowest desktop column: the page's own contents list has just appeared.
for (const width of [360, 768, 1180, 1440]) {
  test(`no docs table scrolls sideways at ${width}px, and every stacked cell is readable`, async ({ page }) => {
    test.setTimeout(120_000);
    await page.setViewportSize({ width, height: 900 });
    const pages = pagesWithTables();
    expect(pages.length).toBeGreaterThan(40);
    const sideways: string[] = [];
    let simple = 0;
    let stacked = 0;
    for (const path of pages) {
      await page.goto(path);
      const shells = await page.locator('.sl-markdown-content .ca-table-shell').evaluateAll(found => found.map(shell => ({
        over: shell.scrollWidth - shell.clientWidth,
        simple: shell.classList.contains('ca-table-shell--stackable'),
        stacked: getComputedStyle(shell.querySelector('table')!).display === 'block',
        head: Array.from(shell.querySelectorAll('thead th')).map(cell => cell.textContent?.trim()).join(' | '),
      })));
      for (const shell of shells) {
        if (shell.over > 1) sideways.push(`${path}: ${shell.head} (${shell.over}px)`);
        if (shell.simple) simple++;
        if (shell.stacked) stacked++;
      }
      if (shells.some(shell => shell.simple)) {
        await assertReadable(page, false);
        await assertPresentation(page);
      }
    }
    expect(sideways).toEqual([]);
    expect(simple).toBeGreaterThan(100);
    // A phone reads every simple table as rows; a desktop keeps the columns of nearly all.
    if (width <= 390) expect(stacked).toBe(simple);
    if (width >= 1440) expect(stacked).toBeLessThan(simple * 0.1);
  });
}

test('a table of short names keeps its columns on a laptop and stacks on a phone', async ({ page }) => {
  for (const [width, display] of [[1280, 'table'], [360, 'block']] as const) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto('/hooks/');
    await expect(page.locator('.sl-markdown-content table').first()).toHaveCSS('display', display);
  }
});

test('a wide stacked row reads as label beside value, and a phone puts the label above', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/codearbiter-directory/');
  const cell = page.locator('.ca-table-shell--stackable tbody tr').first().locator('td').nth(1);
  await expect(cell).toHaveCSS('display', 'grid');
  const beside = await cell.evaluate(td => {
    const [label, value] = [td.querySelector('.ca-table-cell-label')!, td.querySelector('.ca-table-cell-value')!]
      .map(node => node.getBoundingClientRect());
    return label.right <= value.left && Math.abs(label.top - value.top) < 12;
  });
  expect(beside).toBe(true);
  await page.setViewportSize({ width: 360, height: 900 });
  await expect(cell).toHaveCSS('display', 'block');
  const above = await cell.evaluate(td => td.querySelector('.ca-table-cell-label')!.getBoundingClientRect().bottom <=
    td.querySelector('.ca-table-cell-value')!.getBoundingClientRect().top);
  expect(above).toBe(true);
});

test('a two-way table names each row without a repeated label', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 900 });
  await page.goto('/getting-started/choose-your-host/');
  const table = tables(page).first();
  await expect(table.getByRole('columnheader', { name: 'Codex', exact: true })).toHaveCount(1);
  const firstRow = table.locator('tbody tr').first();
  await expect(firstRow.locator('td').first().locator('.ca-table-cell-label')).toHaveCount(0);
  await expect(firstRow.locator('td').nth(2).locator('.ca-table-cell-label')).toHaveText('Codex');
  await assertReadable(page, false);
});

test('table content stays readable with enlarged text and without JavaScript', async ({ browser }) => {
  const context = await browser.newContext({ javaScriptEnabled: false, viewport: { width: 390, height: 1000 } });
  const page = await context.newPage();
  for (const slug of targets) {
    await page.goto(`http://127.0.0.1:4322/guides/${slug}/`);
    await assertReadable(page);
    const original = await values(page);
    const code = await exampleLines(page);
    await enlargeText(page);
    expect(await values(page)).toEqual(original);
    expect(await exampleLines(page)).toEqual(code);
    await assertPresentation(page);
    await assertReadable(page);
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
  }
  await context.close();
});

for (const slug of targets) {
  for (const forcedColors of ['none', 'active'] as const) {
    test(`${slug}: readable table contrast and associations in ${forcedColors} forced colors`, async ({ page }) => {
      await page.setViewportSize({ width: 390, height: 1000 });
      await page.emulateMedia({ forcedColors });
      await page.goto(`/guides/${slug}/`);
      await assertReadable(page);
      await assertPresentation(page);
      const result = await new AxeBuilder({ page }).include('.ca-table-shell--stackable')
        .withTags(['wcag2a', 'wcag2aa', 'wcag21aa']).analyze();
      expect(result.violations).toEqual([]);
    });
  }
}

test('table links remain keyboard-operable after navigating back', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 1000 });
  await page.emulateMedia({ forcedColors: 'active' });
  await page.goto('/guides/investigate-and-fix/');
  const continuation = tables(page).last().getByRole('link', { name: 'Resume and recover', exact: true });
  await continuation.focus(); await expect(continuation).toBeFocused();
  await continuation.press('Enter'); await expect(page).toHaveURL(/\/guides\/resume-and-recover\/$/);
  await page.goBack(); await assertReadable(page);
});

test('printing retains all table values and does not clip their text', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 1000 });
  for (const slug of targets) {
    await page.emulateMedia({ media: 'screen' });
    await page.goto(`/guides/${slug}/`);
    const original = await values(page);
    await page.emulateMedia({ media: 'print' });
    expect(await values(page)).toEqual(original);
    await expect(page.locator('.ca-table-cell-value')).toHaveCount(original.length);
    await assertReadable(page);
  }
});

test('capture complete corrected tables and the investigation guide at desktop and mobile widths', async ({ page }) => {
  const directory = join(process.cwd(), '.astro', 'browser-evidence'); mkdirSync(directory, { recursive: true });
  const evidence: Record<string, unknown> = {
    commit: execFileSync('git', ['rev-parse', 'HEAD'], { encoding: 'utf8' }).trim(),
    tree: execFileSync('git', ['rev-parse', 'HEAD^{tree}'], { encoding: 'utf8' }).trim(),
    browser: page.context().browser()?.version(),
  };
  for (const width of [320, 390, 1440]) {
    await page.setViewportSize({ width, height: 1000 });
    for (const slug of targets) {
      await page.goto(`/guides/${slug}/`); await page.evaluate(() => document.fonts.ready);
      evidence[`${slug}-${width}`] = await inspectCells(page);
      if (width <= 390) await assertReadable(page);
      await page.screenshot({ path: join(directory, `${slug}-reflow-${width}.png`), fullPage: true });
      // Crop detailed table views from this full-page image using the recorded
      // document boxes. Element screenshots of tall tables can capture a sticky
      // navigation bar over the middle of the table after automatic scrolling.
    }
  }
  await page.setViewportSize({ width: 390, height: 1000 });
  await page.emulateMedia({ forcedColors: 'active' }); await page.goto('/guides/review-and-ship/');
  await assertReadable(page);
  await page.screenshot({ path: join(directory, 'review-and-ship-reflow-forced-colors-390.png'), fullPage: true });
  await page.emulateMedia({ forcedColors: 'none' });
  await enlargeText(page);
  evidence['review-and-ship-enlarged-390'] = await assertReadable(page);
  await page.screenshot({ path: join(directory, 'review-and-ship-enlarged-390.png'), fullPage: true });
  writeFileSync(join(directory, 'guide-reflow-evidence.json'), JSON.stringify(evidence, null, 2));
});
