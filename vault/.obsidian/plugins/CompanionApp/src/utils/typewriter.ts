/**
 * Letter-by-letter reveal for already rendered (markdown) HTML.
 *
 * The markdown is rendered first, then every text node is emptied and filled
 * back in order. Formatting (bold, lists, code blocks, tables) is therefore
 * correct from the first character and never "jumps" at the end. Elements
 * whose text has not been reached yet are hidden, so empty bullets, code
 * boxes or table borders do not show up before their content.
 */

const PENDING_CLASS = "ai-chat-typing-pending";

export interface TypewriterOptions {
  /** Minimum typing speed. */
  charsPerSecond?: number;
  /** Long replies are sped up so that typing never takes longer than this. */
  maxDurationMs?: number;
  /** Called after every update (e.g. to keep the chat scrolled down). */
  onProgress?: () => void;
  /** Called once, after the last character (or after finish()). */
  onDone?: () => void;
}

export interface TypewriterHandle {
  /** Show the whole text immediately. */
  finish(): void;
}

interface Entry {
  node: Text;
  full: string;
  pos: number;
}

export function typewrite(root: HTMLElement, options: TypewriterOptions = {}): TypewriterHandle {
  const { charsPerSecond = 80, maxDurationMs = 5000, onProgress, onDone } = options;

  const entries: Entry[] = [];
  // first entry index inside each element => when the element becomes visible
  const revealAt = new Map<Element, number>();

  // elements without text (rules, images) are revealed together with the
  // first text that follows them; the last slot is revealed at the very end
  const standalone: Element[][] = [[]];

  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    if (n.nodeType === Node.ELEMENT_NODE) {
      const el = n as Element;
      if (el.matches("hr, img, svg, canvas")) standalone[entries.length]?.push(el);
      continue;
    }
    const node = n as Text;
    const full = node.data;
    if (!full.trim()) continue; // whitespace between blocks stays untouched
    const index = entries.length;
    entries.push({ node, full, pos: 0 });
    standalone.push([]);
    for (let el = node.parentElement; el && el !== root; el = el.parentElement) {
      // ancestors above an already registered element are registered too
      if (revealAt.has(el)) break;
      revealAt.set(el, index);
    }
  }

  if (entries.length === 0) {
    onDone?.();
    return { finish() { /* nothing to reveal */ } };
  }

  const reveal: Element[][] = standalone.map((els) => [...els]);
  for (const [el, index] of revealAt) {
    reveal[index]?.push(el);
  }
  for (const els of reveal) for (const el of els) el.classList.add(PENDING_CLASS);
  for (const entry of entries) entry.node.data = "";

  const total = entries.reduce((sum, e) => sum + e.full.length, 0);
  const cps = Math.max(charsPerSecond, total / (maxDurationMs / 1000));
  const start = performance.now();

  let cursor = 0;
  let typed = 0;
  let rafId = 0;
  let done = false;

  const finish = (): void => {
    if (done) return;
    done = true;
    window.cancelAnimationFrame(rafId);
    for (const entry of entries) entry.node.data = entry.full;
    for (const els of reveal) for (const el of els) el.classList.remove(PENDING_CLASS);
    onProgress?.();
    onDone?.();
  };

  const tick = (now: number): void => {
    if (done) return;
    // the view was re-rendered or closed while typing
    if (!root.isConnected) {
      finish();
      return;
    }

    const target = Math.min(total, Math.floor(((now - start) / 1000) * cps));
    let remaining = target - typed;

    while (remaining > 0 && cursor < entries.length) {
      const entry = entries[cursor];
      if (!entry) break;

      if (entry.pos === 0) {
        for (const el of reveal[cursor] ?? []) el.classList.remove(PENDING_CLASS);
      }

      let take = Math.min(remaining, entry.full.length - entry.pos);
      entry.pos += take;
      // never cut an emoji (surrogate pair) in half
      const last = entry.full.charCodeAt(entry.pos - 1);
      if (last >= 0xd800 && last <= 0xdbff && entry.pos < entry.full.length) {
        entry.pos += 1;
        take += 1;
      }

      entry.node.data = entry.full.slice(0, entry.pos);
      typed += take;
      remaining -= take;
      if (entry.pos >= entry.full.length) cursor += 1;
    }

    if (typed >= total) {
      finish();
      return;
    }
    onProgress?.();
    rafId = window.requestAnimationFrame(tick);
  };

  rafId = window.requestAnimationFrame(tick);
  return { finish };
}