/** scroll-regions.ts - a diagram or a table that scrolls sideways takes keyboard focus.
 *
 * A labeled diagram keeps a legible drawing scale on a phone and scrolls inside its figure, and a
 * complex table keeps its scroll shell. A keyboard reader can scroll only what can take focus
 * (WCAG 2.1.1), and not every browser makes a scroller focusable by itself. So while one of these
 * regions scrolls, it gets `tabindex="0"` and a name that says what it is; when it fits again, both
 * go. Expressive Code does the same for code blocks. Without JavaScript the region still scrolls,
 * by pointer, touch or the browser's own scroller focus.
 */

const REGIONS = '.sl-markdown-content :is(.ca-diagram, .ca-table-shell)';

let observer: ResizeObserver | undefined;

/** The name the region announces on focus, unless the author named it. */
function nameFor(region: HTMLElement): string {
  return region.matches('.ca-table-shell') ? 'Table, scrolls sideways' : 'Diagram, scrolls sideways';
}

function update(region: HTMLElement) {
  const scrolls = region.scrollWidth > region.clientWidth + 1;
  const marked = region.dataset.caScrollRegion === 'true';
  // A figure keeps its own role; a table's shell is a plain box, which needs a role to carry a
  // name, and a group is one that adds no landmark.
  const shell = region.matches('.ca-table-shell');
  if (scrolls && !marked) {
    region.tabIndex = 0;
    if (shell && !region.hasAttribute('role')) region.setAttribute('role', 'group');
    if (!region.hasAttribute('aria-label')) region.setAttribute('aria-label', nameFor(region));
    region.dataset.caScrollRegion = 'true';
  } else if (!scrolls && marked) {
    region.removeAttribute('tabindex');
    if (shell && region.getAttribute('role') === 'group') region.removeAttribute('role');
    if (region.getAttribute('aria-label') === nameFor(region)) region.removeAttribute('aria-label');
    delete region.dataset.caScrollRegion;
  }
}

function mount() {
  observer?.disconnect();
  const regions = [...document.querySelectorAll<HTMLElement>(REGIONS)];
  if (regions.length === 0) return;
  observer = new ResizeObserver((entries) => {
    for (const entry of entries) update(entry.target as HTMLElement);
  });
  for (const region of regions) {
    update(region);
    observer.observe(region);
  }
}

document.addEventListener('astro:page-load', mount);
document.addEventListener('astro:before-swap', () => observer?.disconnect());

// A module, so its helpers stay out of the global scope that script files share.
export {};
