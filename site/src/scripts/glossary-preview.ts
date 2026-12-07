/** glossary-preview.ts - a glossary term's definition, shown beside it on hover or keyboard focus.
 *
 * The build (scripts/glossary/rehype-glossary-terms.ts) makes each term a link to its glossary
 * entry carrying the entry's definition. This script adds two things, and nothing else:
 * - every term link is described by its definition (`aria-describedby`), so a screen reader
 *   reads the definition after the term without anyone hovering;
 * - a card shows the definition beside the term on mouse hover or keyboard focus. Following the
 *   way WCAG 1.4.13 asks of content on hover or focus, the pointer can move onto the card, Escape
 *   closes it without moving focus, and it stays while the pointer or keyboard focus is on the
 *   term or the card.
 * A touch reader follows the link to the glossary instead, as everyone does without JavaScript.
 */

const SHOW_AFTER_MS = 280;
const HIDE_AFTER_MS = 180;

let controller: AbortController | undefined;
let card: HTMLDivElement | undefined;
let descriptions: HTMLDivElement | undefined;
let showTimer = 0;
let hideTimer = 0;

function clearTimers() {
  window.clearTimeout(showTimer);
  window.clearTimeout(hideTimer);
}

/** Definition text with `code` spans as code elements; text only, never markup. */
function fill(target: HTMLElement, text: string) {
  target.replaceChildren();
  text.split(/(`[^`]+`)/).forEach((piece, index) => {
    if (index % 2 === 1) {
      const code = document.createElement('code');
      code.textContent = piece.slice(1, -1);
      target.append(code);
    } else if (piece) {
      target.append(piece);
    }
  });
}

function unmount() {
  clearTimers();
  controller?.abort();
  controller = undefined;
  card?.remove();
  descriptions?.remove();
  card = undefined;
  descriptions = undefined;
}

function mount() {
  unmount();
  const terms = [...document.querySelectorAll<HTMLAnchorElement>('a.ca-term[data-term-def]')];
  if (terms.length === 0) return;
  controller = new AbortController();
  const { signal } = controller;

  // One description per term, hidden: a description is read even from a hidden element.
  descriptions = document.createElement('div');
  descriptions.hidden = true;
  descriptions.className = 'ca-term-descriptions';
  for (const term of terms) {
    const slug = term.dataset.term ?? '';
    const id = `ca-term-def-${slug}`;
    if (!descriptions.querySelector(`#${CSS.escape(id)}`)) {
      const description = document.createElement('span');
      description.id = id;
      description.textContent = (term.dataset.termDef ?? '').replace(/`/g, '');
      descriptions.append(description);
    }
    const describedBy = new Set((term.getAttribute('aria-describedby') ?? '').split(/\s+/).filter(Boolean));
    describedBy.add(id);
    term.setAttribute('aria-describedby', [...describedBy].join(' '));
  }
  document.body.append(descriptions);

  // The visible card repeats the description for sighted readers, so assistive technology skips it.
  card = document.createElement('div');
  card.className = 'ca-term-card';
  card.hidden = true;
  card.setAttribute('aria-hidden', 'true');
  card.innerHTML = '<p class="ca-term-card__kicker">Glossary</p><p class="ca-term-card__name"></p><p class="ca-term-card__def"></p>';
  document.body.append(card);
  const name = card.querySelector<HTMLElement>('.ca-term-card__name')!;
  const definition = card.querySelector<HTMLElement>('.ca-term-card__def')!;

  let current: HTMLAnchorElement | null = null;
  let dismissed: HTMLAnchorElement | null = null;

  const place = (term: HTMLAnchorElement, pointerX?: number) => {
    const rects = [...term.getClientRects()];
    // A term wrapped over two lines: use the line under the pointer, else the first.
    const rect = (pointerX === undefined ? undefined : rects.find((r) => pointerX >= r.left && pointerX <= r.right)) ?? rects[0] ?? term.getBoundingClientRect();
    const margin = 8;
    const width = card!.offsetWidth;
    const height = card!.offsetHeight;
    // The page's own box, without any scrollbar: the window's inner size counts a scrollbar that
    // takes space, and a card placed under it would widen the page.
    const view = document.documentElement;
    const left = Math.min(Math.max(margin, rect.left), view.clientWidth - width - margin);
    const below = rect.bottom + 8;
    const top = below + height + margin <= view.clientHeight || rect.top - height - 8 < margin ? below : rect.top - height - 8;
    card!.style.left = `${Math.round(left + window.scrollX)}px`;
    card!.style.top = `${Math.round(top + window.scrollY)}px`;
    card!.dataset.side = top === below ? 'below' : 'above';
  };

  const show = (term: HTMLAnchorElement, pointerX?: number) => {
    clearTimers();
    if (dismissed === term) return;
    current = term;
    name.textContent = term.dataset.termName ?? term.textContent ?? '';
    fill(definition, term.dataset.termDef ?? '');
    card!.hidden = false;
    place(term, pointerX);
    card!.dataset.open = 'true';
  };

  const hide = () => {
    clearTimers();
    current = null;
    if (!card) return;
    card.hidden = true;
    delete card.dataset.open;
  };

  // A term that has keyboard focus keeps its card, so the pointer passing over the page cannot
  // close a card the reader opened from the keyboard.
  const focused = (): HTMLAnchorElement | null => {
    const active = document.activeElement;
    return active instanceof HTMLAnchorElement && terms.includes(active) && active !== dismissed && active.matches(':focus-visible') ? active : null;
  };

  const hideSoon = () => {
    window.clearTimeout(showTimer);
    window.clearTimeout(hideTimer);
    hideTimer = window.setTimeout(() => {
      // Decide from where the pointer is now, not from the order the leave and enter events came
      // in: a pointer resting on the card or back on the term keeps the card.
      if (card?.matches(':hover') || current?.matches(':hover')) return;
      const held = focused();
      if (held) show(held);
      else hide();
    }, HIDE_AFTER_MS);
  };

  for (const term of terms) {
    term.addEventListener('pointerenter', (event) => {
      if (event.pointerType === 'touch') return;
      // Entering the term again is a new request, even after Escape closed the card.
      if (dismissed === term) dismissed = null;
      window.clearTimeout(hideTimer);
      if (current === term) return;
      const x = event.clientX;
      showTimer = window.setTimeout(() => show(term, x), current ? 0 : SHOW_AFTER_MS);
    }, { signal });
    term.addEventListener('pointerleave', (event) => {
      if (event.pointerType === 'touch') return;
      hideSoon();
    }, { signal });
    term.addEventListener('focus', () => {
      if (term.matches(':focus-visible')) show(term);
    }, { signal });
    term.addEventListener('blur', () => {
      if (dismissed === term) dismissed = null;
      // Focus has left, but a pointer resting on the term or its card still holds the card.
      if (card?.matches(':hover') || current?.matches(':hover')) return;
      hide();
    }, { signal });
  }

  card.addEventListener('pointerenter', () => window.clearTimeout(hideTimer), { signal });
  card.addEventListener('pointerleave', hideSoon, { signal });
  document.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape' || !current) return;
    dismissed = current;
    hide();
  }, { signal });
  window.addEventListener('resize', hide, { signal });
}

document.addEventListener('astro:page-load', mount);
document.addEventListener('astro:before-swap', unmount);

// A module, so its helpers stay out of the global scope that script files share.
export {};
