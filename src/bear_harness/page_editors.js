// Read ordinary and virtual editors without losing wrapped lines.
const visible = (e) =>
  e.getClientRects().length > 0 && getComputedStyle(e).visibility !== "hidden";
const enabled = (e) =>
  !e.disabled && e.getAttribute("aria-disabled") !== "true";
const EDITABLE = "[contenteditable]:not([contenteditable=false])";

// querySelectorAll that also looks inside open shadow roots when the page
// itself has no match.
function all(selector, root = document) {
  if (!selector) return [];
  const found = [...root.querySelectorAll(selector)];
  if (found.length) return found;
  return [...root.querySelectorAll("*")].flatMap((e) =>
    e.shadowRoot ? all(selector, e.shadowRoot) : [],
  );
}
const first = (selector) => all(selector).find(visible);

// Regenerated answers can leave an inactive branch at the end of the DOM.
// Test layout visibility, not viewport intersection (long replies may be off
// screen).
const shown = (e) =>
  visible(e) && !e.closest('[hidden], [aria-hidden="true"], [inert]');
const shownReplies = (s) => all(s.reply).filter(shown);

// The message box, also when the selector stands for the panel around it.
const FIELD = `textarea, input:not([type]), input[type=text], ${EDITABLE}`;
const area = (e) =>
  e.getBoundingClientRect().width * e.getBoundingClientRect().height;
function fieldIn(e) {
  if (!e || e.matches(FIELD)) return e;
  return all(FIELD, e)
    .filter((f) => visible(f) && !f.parentElement?.closest(EDITABLE))
    .sort((a, b) => area(b) - area(a))[0];
}
function boxAt(selector) {
  const e = first(selector);
  return fieldIn(e) ?? e;
}

// Some pages leave parts that are scrolled out of view undrawn, and the
// browser then gives no text for them. This has them drawn, and returns the
// text.
function textOf(e) {
  for (let n = e; n; n = parent(n)) unhide(n);
  e.querySelectorAll("*").forEach(unhide);
  return textIn(e);
}
function unhide(e) {
  if (getComputedStyle(e).contentVisibility === "auto")
    e.style.setProperty("content-visibility", "visible", "important");
}

// The text of a code block. Many pages put each line in a block of its own,
// and then the browser's text has a blank line twice, or not at all.
function codeOf(e) {
  const parts = [...e.children],
    bare = [...e.childNodes].some((n) => n.nodeType === 3 && n.data.trim());
  if (bare || !parts.length) return e.innerText ?? "";
  if (parts.length === 1 && e.childNodes.length === 1) return codeOf(parts[0]);
  const block = (c) =>
    /^(block|flex|grid|list-item|flow-root)$/.test(getComputedStyle(c).display);
  if (/flex|grid/.test(getComputedStyle(e).display) || !parts.every(block))
    return e.innerText;
  return parts.map((c) => codeOf(c).replace(/\n$/, "")).join("\n");
}
function textIn(e) {
  if (e.matches(EDITOR)) return editorText(e);
  if (e.matches("pre")) return codeOf(e);
  let text = e.innerText ?? "";
  for (const ed of e.querySelectorAll(EDITOR)) {
    const shown = ed.innerText.trim();
    if (shown) text = text.replace(shown, () => editorText(ed));
  }
  for (const p of e.querySelectorAll("pre")) {
    if (p.closest(EDITOR)) continue;
    const drawn = p.innerText.trim(),
      code = codeOf(p).trim();
    if (drawn !== code) text = text.replace(drawn, () => code);
  }
  return text;
}

// Virtual editors draw only visible lines. Reassemble their text by
// scrolling past each line, keeping line numbers separate.
const KINDS = {
  ".cm-editor": {
    line: ".cm-line",
    number: ".cm-lineNumbers .cm-gutterElement",
    from: ".cm-content",
    tall: ".cm-content",
    all: (ed) => !ed.querySelector(".cm-gap"),
  },
  ".CodeMirror": {
    line: ".CodeMirror-code .CodeMirror-line",
    number: ".CodeMirror-linenumber",
    from: ".CodeMirror-sizer",
    tall: ".CodeMirror-sizer",
  },
  ".monaco-editor": {
    line: ".view-lines > .view-line",
    number: ".margin-view-overlays .line-numbers",
    from: ".lines-content",
    tall: ".margin",
    all: (ed) => height(ed) <= ed.clientHeight + 1,
  },
  ".ace_editor": {
    line: ".ace_text-layer > .ace_line, .ace_line_group",
    number: ".ace_gutter-cell",
    from: ".ace_scroller",
    tall: ".ace_scrollbar-v > *",
  },
};
const EDITOR = Object.keys(KINDS).join(", ");
const kindOf = (ed) => KINDS[Object.keys(KINDS).find((k) => ed.matches(k))];
function letters(e) {
  // Editors can show tabs and blank lines as other characters. Ignore
  // Monaco's indentation on wrapped rows.
  if (e.localName === "span" && e.getAttribute("class") === "") return "";
  let out = "";
  for (const n of e.childNodes)
    if (e.matches(".ace_line_group") && out)
      out += letters(n).replace(/^\u00a0+/, ""); // the same for Ace
    else
      out +=
        n.nodeType === 3
          ? n.data
          : n.hasAttribute?.("cm-text")
            ? n.getAttribute("cm-text")
            : letters(n);
  return out;
}
function lineNumbers(ed, kind) {
  const numbers = new Map();
  for (const n of ed.querySelectorAll(kind.number))
    if (/^\s*\d+\s*$/.test(n.textContent) && visible(n))
      numbers.set(
        Math.round(n.getBoundingClientRect().top),
        Number(n.textContent),
      );
  return numbers;
}

// Read visible rows from top to bottom, including any line numbers.
function rowsOf(ed) {
  const kind = kindOf(ed);
  const numbers = lineNumbers(ed, kind);
  const from =
    (ed.querySelector(kind.from)?.getBoundingClientRect().top ?? 0) -
    (ed.querySelector(".ace_scrollbar-v")?.scrollTop ?? 0);
  const out = [];
  for (const e of ed.querySelectorAll(kind.line)) {
    const box = e.getBoundingClientRect(),
      top = Math.round(box.top);
    const near = [0, -1, 1, -2, 2].find((d) => numbers.has(top + d));
    out.push({
      e,
      y: box.top - from,
      h: box.height,
      n: near === undefined ? 0 : numbers.get(top + near),
      text: letters(e).replace(/[\u200b\u200c\ufeff]/g, ""),
    });
  }
  out.sort((a, b) => a.y - b.y);
  return mergeRows(out, numbers.size);
}

function mergeRows(out, numbered) {
  const plain = (lines) =>
    lines.map((l) => ({ ...l, text: l.text.replace(/\u00a0/g, " ") }));
  if (!numbered) return plain(out);
  // A long line can take several rows, of which only the first has the
  // number.
  const lines = [];
  for (const row of out) {
    if (row.n) lines.push(row);
    else if (lines.length) {
      lines.at(-1).text += row.text;
      lines.at(-1).h += row.h;
    }
  }
  return plain(lines);
}
const follows = (a, b) =>
  a.n && b.n ? b.n === a.n + 1 : Math.abs(a.y + a.h - b.y) <= 2;
function unbroken(lines) {
  const gap = lines.findIndex((l, i) => i > 0 && !follows(lines[i - 1], l));
  return gap < 0 ? lines : lines.slice(0, gap);
}
function height(ed) {
  // of all lines together
  const e = ed.querySelector(kindOf(ed).tall);
  return e ? Math.max(e.getBoundingClientRect().height, e.scrollHeight) : 0;
}
function whole(ed, lines) {
  // whether every line is drawn
  if (!lines.length || unbroken(lines).length < lines.length || unsure(ed))
    return false;
  const sum = lines.reduce((s, l) => s + l.h, 0);
  // CodeMirror marks what it leaves out. The others are measured.
  return (
    kindOf(ed).all?.(ed) ||
    (!ed.matches(".cm-editor") &&
      sum >= height(ed) - Math.min(12, lines[0].h * 0.8))
  );
}
// Whether the last line of all is among these: nothing comes after it, or
// only empty space.
function atEnd(ed, lines) {
  const last = lines.at(-1),
    gap = [...ed.querySelectorAll(".cm-gap")].at(-1);
  if (
    !last ||
    (gap &&
      last.e.compareDocumentPosition(gap) & Node.DOCUMENT_POSITION_FOLLOWING)
  )
    return false;
  const under =
    ed.getBoundingClientRect().bottom -
    last.e.getBoundingClientRect().top -
    last.h;
  return (
    last.y + last.h >= height(ed) - 12 || under > 30 || ed.matches(".cm-editor")
  );
}
// Without line numbers, Monaco does not show whether a row starts a line or
// goes on with one.
function unsure(ed) {
  const lines = ed.querySelector(".view-lines"),
    width = (e) => e?.getBoundingClientRect().width ?? 0;
  if (
    !lines ||
    ed.querySelector(".margin-view-overlays .line-numbers") ||
    width(lines) > width(ed)
  )
    return false;
  return (
    Math.max(
      0,
      ...[...lines.querySelectorAll(".view-line > span")].map(width),
    ) >
    width(lines) * 0.6
  );
}
// The harness never runs a call with this line in it: a part of the text is
// not known.
const CUT = (ed) => `@@cut ${Math.round(height(ed))}`;
let rolled = new WeakMap(),
  full = false;
function editorText(ed) {
  const now = rowsOf(ed),
    known = full && rolled.get(ed);
  if (
    known?.done &&
    now.every((l) => known.lines.get(keyOf(l))?.text.startsWith(l.text))
  ) {
    const lines = sorted(known.lines),
      run = unbroken(lines);
    return (
      run.map((l) => l.text).join("\n") +
      (run.length < lines.length || !known.end || known.unsure
        ? "\n" + CUT(ed)
        : "")
    );
  }
  return whole(ed, now) ? now.map((l) => l.text).join("\n") : CUT(ed);
}
const keyOf = (l) => l.n || `y${Math.round(l.y)}`;
const sorted = (lines) =>
  [...lines.values()].sort((a, b) => (a.n && b.n ? a.n - b.n : a.y - b.y));

function scrollers(ed) {
  const own = [
    ...ed.querySelectorAll(
      ".cm-scroller, .CodeMirror-scroll, .ace_scrollbar-v",
    ),
  ];
  for (let n = ed; n; n = parent(n))
    if (n.scrollHeight > n.clientHeight + 1) own.push(n);
  return own.map((e) => ({ e, top: e.scrollTop }));
}
function wheel(ed, by) {
  // Monaco scrolls by itself, so it has to be told as a mouse does
  ed.querySelector(".view-lines")?.dispatchEvent(
    new WheelEvent("wheel", {
      deltaY: by,
      wheelDeltaY: -2.4 * by,
      bubbles: true,
      cancelable: true,
    }),
  );
}
function scrollTo(ed, line, y) {
  const bar = ed.querySelector(".ace_scrollbar-v"),
    monaco = ed.matches(".monaco-editor");
  if (bar || monaco)
    ed.scrollIntoView({ block: "nearest", behavior: "instant" });
  if (bar) bar.scrollTop = y;
  else if (monaco) wheel(ed, y - (rowsOf(ed)[0]?.y ?? 0));
  else if (line) line.scrollIntoView({ block: "start", behavior: "instant" });
  else {
    for (const e of ed.querySelectorAll(".cm-scroller, .CodeMirror-scroll"))
      e.scrollTop = 0;
    ed.scrollIntoView({ block: "start", behavior: "instant" });
  }
}
// Go on collecting the lines of the editors that hold the reply. Returns
// whether there is more to do, after a moment in which they can draw.
function beginScroll(ed, now) {
  const r = {
    lines: new Map(),
    done: false,
    end: false,
    still: 0,
    reach: 0,
    at: scrollers(ed),
    y: now[0]?.y ?? 0,
  };
  rolled.set(ed, r);
  if (whole(ed, now)) {
    now.forEach((l) => r.lines.set(keyOf(l), l));
    r.done = r.end = true;
    return false;
  }
  scrollTo(ed, null, 5); // Ace takes no notice of the first move
  return true;
}

function collectRows(ed, now, r) {
  for (const l of now)
    if (l.text.length > (r.lines.get(keyOf(l))?.text.length ?? -1))
      r.lines.set(keyOf(l), l);
  r.end ||= atEnd(ed, now);
  r.unsure ||= unsure(ed);
  const run = unbroken(sorted(r.lines)),
    end = run.at(-1);
  r.still = run.length > r.reach ? 0 : r.still + 1;
  r.reach = run.length;
  if (r.still < 4) {
    const reached = now.findLast((l) => run.some((k) => keyOf(k) === keyOf(l)));
    scrollTo(ed, reached?.e, end?.y ?? 0);
    return true;
  }
  r.done = true;
  if (ed.matches(".monaco-editor")) wheel(ed, r.y - (now[0]?.y ?? 0));
  for (const { e, top } of r.at) e.scrollTop = top;
  return false;
}

function unroll(s, message, first) {
  if (first) rolled = new WeakMap();
  const last = shownReplies(s).at(-1),
    parts = [...(last ? [last] : []), ...besides(s, message)];
  for (const ed of parts.flatMap((p) =>
    p.matches(EDITOR) ? [p] : [...p.querySelectorAll(EDITOR)],
  )) {
    if (!shown(ed)) continue;
    const now = rowsOf(ed);
    let r = rolled.get(ed);
    if (r?.done) continue;
    if (!r) {
      if (beginScroll(ed, now)) return true;
      continue;
    }
    if (!r.top) {
      r.top = true;
      scrollTo(ed, null, 0);
      return true;
    }
    if (collectRows(ed, now, r)) return true;
  }
  return false;
}

// Text next to the chat, such as code in a panel, that was not on the page
// when the message was typed. What belongs to the conversation itself does
// not count.
const PIECE = `pre, textarea, ${EDITOR}, ${EDITABLE}`;
const outer = (list) =>
  list.filter((e) => !list.some((o) => o !== e && o.contains(e)));
const pieceText = (e) =>
  ("value" in e
    ? e.value
    : e.matches(EDITOR + ", pre")
      ? textIn(e)
      : e.innerText) ?? "";
let old = null;
function besides(s, message) {
  const said = shownReplies(s),
    last = said.at(-1),
    box = boxAt(s.input),
    sent = squash(message);
  if (!old || !last) return [];
  let found = outer(
    [...document.querySelectorAll(PIECE)].filter(
      (e) =>
        shown(e) &&
        !said.some((r) => r.contains(e)) &&
        !(box && around(box).contains(e)) &&
        !e.contains(box),
    ),
  );
  found = found.filter((e) => {
    const text = pieceText(e),
      t = squash(text);
    return (
      (t.length >= 20 || text.startsWith("@@cut")) &&
      !old.has(t) &&
      !sent.includes(t)
    );
  });
  if (!found.length || message === undefined) return found;
  let chat = shownAt(message) ?? last;
  while (chat && !(chat.contains(last) && chat !== last)) chat = parent(chat);
  return found.filter((e) => !chat?.contains(e));
}
