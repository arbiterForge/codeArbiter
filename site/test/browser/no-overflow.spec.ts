import { chromium, expect, test } from '@playwright/test';

// Headless Chrome hides scrollbars, so the page-width checks elsewhere cannot see content that
// fits the window but not the page once a desktop scrollbar takes its width. This sweep runs the
// main layouts with real scrollbars at phone, tablet, laptop and desktop widths, from 320px, the
// width WCAG's reflow criterion measures at.
const PAGES = [
  '/',
  '/overview/',
  '/concepts/',
  '/concepts/machine/',
  '/concepts/gated-lanes/',
  '/concepts/jit-context-injection/',
  '/guides/',
  '/guides/the-statusline/',
  '/guides/troubleshooting/',
  '/glossary/',
  '/learn/',
  '/academy/',
  '/hooks/',
  '/hooks/scripts/',
  '/reference/',
  '/reference/hooks-gates/',
  '/reference/commands/adr/',
  '/trust/',
  '/faq/',
  '/enforcement/',
  '/product-tour/',
  '/getting-started/install/',
  '/changelog/',
];
const WIDTHS = [320, 360, 768, 1024, 1440];

test('no page is wider than the window, with real scrollbars', async ({ baseURL }) => {
  test.setTimeout(240_000);
  const browser = await chromium.launch({ channel: 'chrome', ignoreDefaultArgs: ['--hide-scrollbars'] });
  try {
    const page = await browser.newPage({ baseURL });
    const wide: string[] = [];
    for (const width of WIDTHS) {
      await page.setViewportSize({ width, height: 900 });
      for (const path of PAGES) {
        await page.goto(path);
        const overflow = await page.evaluate(() => {
          const root = document.documentElement;
          if (root.scrollWidth <= root.clientWidth) return null;
          // Name the widest element so a failure points at its cause.
          let culprit = '';
          let right = root.clientWidth;
          for (const element of document.body.querySelectorAll<HTMLElement>('*')) {
            const box = element.getBoundingClientRect();
            if (box.right > right + 0.5 && getComputedStyle(element).position !== 'fixed') {
              right = box.right;
              culprit = `${element.tagName.toLowerCase()}${element.className && typeof element.className === 'string' ? `.${element.className.trim().split(/\s+/).join('.')}` : ''}`;
            }
          }
          return `${root.scrollWidth - root.clientWidth}px wider, widest: ${culprit}`;
        });
        if (overflow) wide.push(`${path} at ${width}px: ${overflow}`);
      }
    }
    expect(wide).toEqual([]);
  } finally {
    await browser.close();
  }
});
