// Locate the message controls and inspect reply activity.
// selectors
const quote = (v) => '"' + v.replace(/["\\]/g, "\\$&") + '"';
// Values with long digit runs or colons are usually generated and change on
// every visit.
const steady = (v) => v && v.length < 80 && !/\d{3}|[:\n]/.test(v);
const classes = (e) =>
  [...e.classList].filter(steady).map((c) => "." + CSS.escape(c));
const parent = (e) => e.parentElement || (e.getRootNode().host ?? null);
const NAMES = [
  "data-testid",
  "data-test-id",
  "name",
  "id",
  "aria-label",
  "title",
  "role",
  "type",
];

function control(e) {
  const root = e.getRootNode(),
    tag = e.localName;
  const options = NAMES.filter((a) => steady(e.getAttribute(a))).map(
    (a) => `${tag}[${a}=${quote(e.getAttribute(a))}]`,
  );
  options.push(
    tag,
    ...classes(e).map((c) => tag + c),
    tag + classes(e).join(""),
  );
  // Last, as it is in the user's language, and some pages change it all the
  // time.
  if (steady(e.getAttribute("placeholder")))
    options.push(`${tag}[placeholder=${quote(e.getAttribute("placeholder"))}]`);
  const found = options.find((s) => root.querySelectorAll(s).length === 1);
  if (found) return found;
  const path = [];
  for (let n = e; n && n.localName !== "body"; n = n.parentElement) {
    const index = [...n.parentNode.children].indexOf(n) + 1;
    path.unshift(`${n.localName}:nth-child(${index})`);
  }
  return path.join(" > ");
}

function replySelectors(e) {
  const tag = e.localName,
    options = [];
  const data = e
    .getAttributeNames()
    .filter((a) => a.startsWith("data-") || a === "role");
  for (const a of data) {
    const v = e.getAttribute(a);
    if (steady(v) && !/\d|^(true|false)$/.test(v))
      options.push(`${tag}[${a}=${quote(v)}]`);
  }
  for (const a of data) options.push(`${tag}[${a}]`);
  options.push(...classes(e).map((c) => tag + c));
  if (e.classList.length) options.push(tag + classes(e).join(""));
  return options;
}

function replySelector(root, user, e, least) {
  for (const s of replySelectors(e)) {
    const hits = [...root.querySelectorAll(s)].filter(shown);
    if (
      hits.length >= least &&
      hits.at(-1) === e &&
      !hits.some(
        (m) =>
          m.contains(user) || user.contains(m) || m.parentElement?.closest(s),
      )
    )
      return s;
  }
  return "";
}

// A selector for every AI reply and no user message, given one of each.
function replies(reply, user) {
  const root = reply.getRootNode(),
    chain = [];
  for (let n = reply; n && n.nodeType === 1 && !n.contains(user); n = parent(n))
    chain.unshift(n);
  // Prefer a selector already seen to match several replies.
  for (const least of [2, 1])
    for (const e of chain) {
      const selector = replySelector(root, user, e, least);
      if (selector) return selector;
    }
  return "";
}

// automatic detection
const REPLY = [
  '[data-message-author-role="assistant"]',
  '[data-role="assistant"]',
  '[data-author="assistant"]',
  '[data-message-role="assistant"]',
  '[data-sender="assistant"]',
  "div[data-activeresponse]",
  '[data-testid*="assistant-message"]',
  '[data-testid*="bot-message"]',
  ".assistant-message",
  ".message.assistant",
  ".bot-message",
  ".ai-message",
  ".message-assistant",
  ".message-bot",
];
const label = (e) =>
  [
    e.getAttribute("aria-label"),
    e.getAttribute("data-testid"),
    e.title,
    e.id,
    e.innerText,
    e.value,
  ]
    .filter((v) => typeof v === "string")
    .join(" ")
    .toLowerCase();

const SKIP = /stop|cancel|voice|dictat|micro|attach|upload|file|model/;
// Some editors write their placeholder into the box as real text.
function content(box) {
  const text = ("value" in box ? box.value : box.innerText).trim();
  const hints = [box, ...box.querySelectorAll("*")].flatMap((e) =>
    ["aria-placeholder", "placeholder", "data-placeholder"].map((a) =>
      e.getAttribute(a)?.trim(),
    ),
  );
  const drawn = [
    ...box.querySelectorAll('[contenteditable=false], [class*="placeholder"]'),
  ].map((e) => (e.innerText ?? "").trim());
  return [...hints, ...drawn].includes(text) ? "" : text;
}
function around(box) {
  // the message box with its buttons
  let area = box.closest("form") ?? box;
  if (area === box)
    for (
      let next = parent(box);
      next && next !== document.body;
      next = parent(next)
    ) {
      if (next.getBoundingClientRect().height > Math.max(300, innerHeight / 2))
        break; // the page, not the box's frame
      area = next;
    }
  return area;
}
const near = (box) =>
  [...around(box).querySelectorAll("button, [role=button]")].filter(
    (b) => visible(b) && enabled(b),
  );
// Which buttons are usable while the box is empty. One that joins them once
// there is text is the send button, even if nothing about it says so. Once
// the harness has typed, only typing again updates this, so the stop button
// shown during a reply is not taken for one that is always there.
let idle = null,
  typedOnce = false;
const noteIdle = (box) => {
  if (!content(box)) idle = new WeakSet(near(box));
};

// A stop button that was not there before the message was sent: a reply is
// being written.
function writing(box) {
  return (
    Boolean(box && idle) &&
    near(box).some(
      (b) =>
        !idle.has(b) &&
        /\bstop\b/.test(label(b)) &&
        !/record|listen|dictat|voice/.test(label(b)),
    )
  );
}

// Other signs that a reply is being written: something marked as busy or
// streaming, or a status such as "Generating response". They are less sure
// than a stop button, so they only make the harness wait longer. Those shown
// before the message was sent mean something else.
const BUSY =
  '[aria-busy="true"], ' +
  '[data-is-streaming="true"], [data-streaming="true"], ' +
  '[role="progressbar"]:not([aria-valuenow]), .result-streaming, ' +
  '[class*="typing-indicator"]';
const STATUS = '[role="status"], [aria-live="polite"], [aria-live="assertive"]';
const AT_WORK = new RegExp(
  "^\\W*(generating|thinking|processing|typing|writing|loading|" +
    "working|searching|reasoning|answering)\\b.{0,60}$",
  "i",
);
let usual = new WeakSet(),
  stale = new Set();
function signs() {
  const found = [...document.querySelectorAll(BUSY)]
    .filter(visible)
    .map((e) => ({ e, sign: BUSY.split(", ").find((s) => e.matches(s)) }));
  for (const e of document.querySelectorAll(STATUS)) {
    const text = (e.innerText ?? "").trim();
    if (AT_WORK.test(text) && visible(e))
      found.push({ e, sign: text.toLowerCase().replace(/\d+/g, "") });
  }
  // It went off after all.
  for (const sign of stale)
    if (!found.some((f) => f.sign === sign)) stale.delete(sign);
  return found.filter(({ e, sign }) => !usual.has(e) && !stale.has(sign));
}
// A sign that stays on long after the text stopped changing says nothing
// about replies.
function ignoreSigns() {
  for (const { sign } of signs()) stale.add(sign);
  return true;
}

function inputHint(e) {
  return ["placeholder", "aria-label", "name"]
    .map((attribute) => e.getAttribute(attribute) ?? "")
    .join(" ")
    .toLowerCase();
}

function writable(e) {
  return (
    visible(e) &&
    enabled(e) &&
    !e.readOnly &&
    e.getAttribute("aria-readonly") !== "true" &&
    !REPLY.some((r) => e.closest(r)) &&
    !/search|filter/.test(inputHint(e)) &&
    !e.parentElement?.closest(EDITABLE)
  );
}

function inputBox() {
  const boxes = [
    ...all("textarea"),
    ...all(EDITABLE),
    ...all("input[type=text], input:not([type])").filter((e) =>
      /ask|message|chat|prompt/.test(inputHint(e)),
    ),
  ].filter(writable);
  const score = (e) =>
    (/ask|message|chat|prompt|question/.test(inputHint(e)) ? 1e4 : 0) +
    e.getBoundingClientRect().bottom +
    e.getBoundingClientRect().width / 10;
  return boxes.sort((a, b) => score(b) - score(a))[0];
}

function findSend(box, out) {
  for (
    let area = parent(box), i = 0;
    area && i < 6 && !out.send;
    area = parent(area), i++
  ) {
    const buttons = [
      ...area.querySelectorAll("button, [role=button], input[type=submit]"),
    ].filter((b) => visible(b) && !SKIP.test(label(b)));
    const send =
      buttons.find((b) => /\b(send|submit|ask)\b|send/.test(label(b))) ??
      buttons.find((b) => b.getAttribute("type") === "submit");
    if (send) out.send = control(send);
  }
  detectRevealed(box, out);
}

function detectRevealed(box, out) {
  if (!typedOnce) noteIdle(box);
  if (!out.send && idle && content(box)) {
    const revealed = near(box)
      .filter((b) => !idle.has(b) && !SKIP.test(label(b)))
      .at(-1);
    if (revealed) out.send = control(revealed);
  }
}

// Whether the page asks the user to sign in. Words help only in some
// languages, so a no is not certain.
const SIGN_IN = /^(sign|log) ?in\b|^(continue|sign in|log in) with /i;

function signIn() {
  const fields =
    "input[type=password], input[type=email], input[autocomplete~=username]";
  return (
    all(fields).some(visible) ||
    all("button, a, [role=button], input[type=submit]").some(
      (e) => visible(e) && SIGN_IN.test((e.innerText || e.value || "").trim()),
    )
  );
}

function detect() {
  const out = { input: "", send: "", reply: "" };
  if (all("input[type=password]").some(visible)) return out; // a sign-in page
  const box = inputBox();
  if (box) {
    out.input = control(box);
    findSend(box, out);
  }
  out.reply =
    REPLY.find((s) =>
      all(s).some((e) => shown(e) && !(box && e.contains(box))),
    ) ?? "";
  return out;
}

// talking
function replyState(s, last, text) {
  return {
    more: more(s) ? words(more(s)) : "",
    beside: besides(s).reduce(
      (sum, e) =>
        sum + pieceText(e).length + (e.matches(EDITOR) ? height(e) : 0),
      0,
    ),
    empty: Boolean(
      last &&
        !text &&
        [...last.querySelectorAll("button, [role=button]")].some(visible),
    ),
  };
}

function state(s) {
  const found = shownReplies(s),
    last = found.at(-1),
    text = last ? said(last) : "",
    box = boxAt(s.input);
  return {
    host: location.hostname,
    input: Boolean(boxAt(s.input)),
    // Better than the selector in use.
    field: box && !box.matches(s.input) ? control(box) : "",
    send: all(s.send).some(visible),
    sendable: s.send ? all(s.send).some((e) => visible(e) && enabled(e)) : true,
    busy: s.busy
      ? all(s.busy).some((e) => visible(e) && enabled(e))
      : writing(boxAt(s.input)),
    writing: signs().length > 0,
    signs: signs().map((f) => f.sign.split(/\s+/).slice(0, 2).join(" ")),
    blocked: all(s.blocked).some(visible),
    count: found.length,
    text,
    ...replyState(s, last, text),
  };
}

// The button for the rest of an answer that was cut off.
const words = (b) =>
  (
    (b.innerText ?? "").trim() ||
    b.getAttribute("aria-label") ||
    b.title ||
    ""
  ).trim();
const MORE = new RegExp(
  "^(continue|keep|resume) (generating|generation|writing|" +
    "answering|going|(the )?(response|answer|reply|output))$|^continue$",
  "i",
);
function more(s) {
  const last = shownReplies(s).at(-1);
  return (
    last &&
    all("button, [role=button]").findLast(
      (b) =>
        MORE.test(words(b)) &&
        visible(b) &&
        enabled(b) &&
        (last.contains(b) ||
          last.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING) &&
        !b.closest("dialog, [role=dialog], [role=alertdialog], nav, aside"),
    )
  );
}
function pressMore(s, hosts) {
  const button = allowed(hosts) && more(s);
  button?.click();
  return Boolean(button);
}
