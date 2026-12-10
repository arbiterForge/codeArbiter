/** scroll-regions.ts - a diagram or a table that scrolls sideways takes keyboard focus.
 *
 * A labeled diagram keeps a legible drawing scale on a phone and scrolls inside its figure, and a
 * complex table keeps its scroll shell. A keyboard reader can scroll only what can take focus
 * (WCAG 2.1.1), and not every browser makes a scroller focusable by itself. So while one of these
 * regions scrolls, it gets `tabindex="0"` and a name that says what it is; when it fits again, both
 * go. A figure with a caption is named by its caption, as Firefox and Safari already name it, and
 * the scrolling is said in its description, so focus never replaces the caption with a generic
 * name. Expressive Code does the same for code blocks. Without JavaScript the region still
 * scrolls, by pointer, touch or the browser's own scroller focus.
 */

const REGIONS = '.sl-markdown-content :is(.ca-diagram, .ca-table-shell)';

let observer: ResizeObserver | undefined;

/** The name the region announces on focus when nothing else names it. */
function nameFor(region: HTMLElement): string {
  return region.matches('.ca-table-shell') ? 'Table, scrolls sideways' : 'Diagram, scrolls sideways';
}

const HINT = 'ca-scroll-hint';
let captions = 0;

/** One hidden sentence that a captioned figure's description points to. */
function hint(): string {
  if (!document.getElementById(HINT)) {
    const sentence = document.createElement('span');
    sentence.id = HINT;
    sentence.hidden = true;
    sentence.textContent = 'Scrolls sideways.';
    document.body.append(sentence);
  }
  return HINT;
}

/** Marks what this script added, so it removes exactly that when the region fits again. */
const ADDED = 'caScrollAdded';

function update(region: HTMLElement) {
  const scrolls = region.scrollWidth > region.clientWidth + 1;
  const marked = region.dataset.caScrollRegion === 'true';
  // A figure keeps its own role; a table's shell is a plain box, which needs a role to carry a
  // name, and a group is one that adds no landmark.
  const shell = region.matches('.ca-table-shell');
  if (scrolls && !marked) {
    const added: string[] = [];
    region.tabIndex = 0;
    if (shell && !region.hasAttribute('role')) { region.setAttribute('role', 'group'); added.push('role'); }
    const caption = region.matches('figure') ? region.querySelector(':scope > figcaption') : null;
    if (!region.hasAttribute('aria-label') && !region.hasAttribute('aria-labelledby')) {
      if (caption) {
        // Name the figure by its caption and say the scrolling in its description.
        if (!caption.id) {
          caption.id = `ca-scroll-caption-${++captions}`;
          region.dataset.caScrollCaption = caption.id;
        }
        region.setAttribute('aria-labelledby', caption.id);
        added.push('aria-labelledby');
        if (!region.hasAttribute('aria-describedby')) { region.setAttribute('aria-describedby', hint()); added.push('aria-describedby'); }
      } else {
        region.setAttribute('aria-label', nameFor(region));
        added.push('aria-label');
      }
    }
    region.dataset[ADDED] = added.join(' ');
    region.dataset.caScrollRegion = 'true';
  } else if (!scrolls && marked) {
    region.removeAttribute('tabindex');
    for (const attribute of (region.dataset[ADDED] ?? '').split(' ').filter(Boolean)) region.removeAttribute(attribute);
    // The caption id this script generated goes too; an author's own id stays.
    const generated = region.dataset.caScrollCaption;
    if (generated) {
      const caption = region.querySelector(':scope > figcaption');
      if (caption?.id === generated) caption.removeAttribute('id');
      delete region.dataset.caScrollCaption;
    }
    delete region.dataset[ADDED];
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
