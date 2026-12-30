// Identify replies and read tool calls in the current conversation.
// Finds the reply to a message that was just sent, on a page whose replies
// are not known yet: the longest text that follows the message inside the
// conversation. Pages may format the message (Markdown), so only the letters
// and digits of its start count.
const squash = (t) => (t ?? "").replace(/[^\p{L}\p{N}]+/gu, "");

// Complete tool calls on the page that are not part of the message just sent
// (its instructions hold an example).
const WHOLE = /^[ \t]*@@tool[ \t\u00a0]+\S+[^]*?^[ \t]*@@end\s*$/m;
function callContainer(at, box) {
  const code = at.closest(EDITOR);
  if (code) return code;
  at = at.closest("pre") ?? at;
  for (
    let i = 0;
    i < 4 &&
    !WHOLE.test(at.innerText) &&
    at.parentElement &&
    at.parentElement !== document.body &&
    !(box && at.parentElement.contains(box));
    i++
  )
    at = at.parentElement;
  return at;
}

function callVisible(at, box) {
  return !(
    !shown(at) ||
    at.closest("script, style, textarea") ||
    layer?.contains(at) ||
    box?.contains(at)
  );
}

function toolCalls(sent, box) {
  const found = new Map();
  const walker = document.createTreeWalker(
    document.body,
    NodeFilter.SHOW_TEXT,
    (n) => (n.data.includes("@@") ? 1 : 3),
  );
  while (walker.nextNode()) {
    const source = walker.currentNode.parentElement;
    if (!callVisible(source, box)) continue;
    const at = callContainer(source, box);
    const text = textIn(at),
      call = text.match(WHOLE);
    if (call && !sent.includes(squash(call[0]))) found.set(at, { at, text });
  }
  return [...found.values()].filter(
    (c) => ![...found.keys()].some((e) => e !== c.at && c.at.contains(e)),
  );
}
// The calls already on the page when the last message was typed.
let before = null;

function userMessage(sent, box) {
  const start = sent.slice(0, 80),
    end = sent.slice(-40);
  const has = (e, parts) => {
    if (e === box || e === layer || !shown(e)) return false;
    let text = squash(e.innerText);
    if (box && e.contains(box)) text = text.replace(squash(box.innerText), "");
    const at = text.indexOf(parts[0]);
    return at >= 0 && (parts.length === 1 || text.includes(parts[1], at));
  };
  // A page may shorten a long message; then its start has to do.
  const parts = [[start, end], [start]].find(
    (p) => start && has(document.body, p),
  );
  if (!parts) return null;
  let user = document.body;
  for (
    let next = user;
    next;
    next = [...user.children].findLast((e) => has(e, parts))
  )
    user = next;
  return user;
}

function unanchoredCalls(sent, box) {
  // The page does not show the message in a form that can be found. A tool
  // call that was not there before it was sent is still a sure sign of the
  // reply.
  const fresh = before
    ? toolCalls(sent, box).filter((c) => !before.has(squash(c.text)))
    : [];
  return {
    sent: fresh.length > 0,
    selector: "",
    text: "",
    calls: fresh.map((c) => c.text),
  };
}

const wordy = (e) => {
  const buttons = [...e.querySelectorAll("button, [role=button]")]
    .map((b) => squash(b.innerText))
    .join("");
  return (
    shown(e) &&
    !e.matches("button, [role=button]") &&
    squash(e.innerText).length > buttons.length
  );
};

function bestSibling(n, box, fits) {
  let reply = null;
  for (let e = n.nextElementSibling; e; e = e.nextElementSibling)
    if (
      !(box && e.contains(box)) &&
      fits(e) &&
      (!reply || e.innerText.length > reply.innerText.length)
    )
      reply = e;
  return reply;
}

function findAnswer(user, box, calls) {
  // With a tool call after the message, the reply is the part that holds it.
  const fits = (e) =>
    wordy(e) && (!calls.length || calls.some((c) => e.contains(c.at)));
  let reply = null;
  for (
    let n = user;
    !reply &&
    n.parentElement &&
    !(box && n.parentElement.contains(box) && n.contains(box));
    n = n.parentElement
  ) {
    reply = bestSibling(n, box, fits);
    // Beyond here is the page around the chat.
    if (box && n.parentElement.contains(box)) break;
  }
  return reply;
}

function answerSelector(reply, user) {
  const text = reply.innerText;
  for (
    let next = reply;
    next;
    next = [...reply.children].find(
      (c) =>
        squash(c.innerText) === squash(text) &&
        !c.matches("p, pre, ul, ol, table, h1, h2, h3, h4"),
    )
  )
    reply = next;
  return replies(reply, user);
}

function learn(s, message) {
  const box = boxAt(s.input),
    sent = squash(message);
  textOf(document.body);
  const user = userMessage(sent, box);
  if (!user) return unanchoredCalls(sent, box);
  const calls = toolCalls(sent, box).filter(
    (c) =>
      !before?.has(squash(c.text)) && // never run an old call again
      user.compareDocumentPosition(c.at) & Node.DOCUMENT_POSITION_FOLLOWING &&
      !user.contains(c.at),
  );
  const texts = calls.map((c) => c.text);
  const reply = findAnswer(user, box, calls);
  if (!reply) return { sent: true, selector: "", text: "", calls: texts };
  const text = reply.innerText;
  const selector = answerSelector(reply, user);
  return { sent: true, selector, text, calls: texts };
}

// The part of the page that shows the message, or null.
function shownAt(message) {
  const start = squash(message).slice(0, 80);
  let user = null;
  if (start)
    for (
      let e = document.body;
      e;
      e = [...e.children].findLast(
        (c) => c !== layer && shown(c) && squash(textOf(c)).includes(start),
      )
    )
      user = e;
  return user === document.body ? null : user;
}

// Whether the last reply comes after the message, so it answers that one and
// not an earlier one. Null if the page does not show the message.
function answered(s, message) {
  const user = shownAt(message),
    last = shownReplies(s).at(-1);
  if (!user || !last) return null;
  return Boolean(
    user.compareDocumentPosition(last) & Node.DOCUMENT_POSITION_FOLLOWING,
  );
}

// Collect button rows, code headers and token counts outside reply text.
const BUTTON = "button, [role=button]";
function buttonRows(reply) {
  const TEXT = "p, pre, li, table, blockquote, h1, h2, h3, h4, h5, h6";
  const extra = [];
  const walk = (e) => {
    for (const c of e.children) {
      const text = (c.innerText ?? "").trim(),
        small =
          c.matches(BUTTON) || (c.querySelector(BUTTON) && text.length <= 60);
      if (
        small &&
        !c.matches(TEXT) &&
        !c.querySelector(TEXT) &&
        !c.closest(TEXT)
      ) {
        if (text) extra.push(text);
      } else walk(c);
    }
  };
  walk(reply);
  return extra;
}

// Some sites add a screen reader heading like "Duck.ai said".
function stripHeadings(reply, drawn) {
  const labels = [];
  let full = drawn;
  for (const h of reply.querySelectorAll(
    'h1, h2, h3, h4, h5, h6, [id^="heading-"]',
  )) {
    const line = (h.innerText ?? "").trim(),
      size = h.getBoundingClientRect();
    const label =
      h.id.startsWith("heading-") || (size.width <= 1 && size.height <= 1);
    if (!label || !line || !full.trimStart().startsWith(line)) continue;
    full = full.trimStart().slice(line.length);
    labels.push(h);
  }
  return { full, labels };
}

function stripButtonRows(text, extra) {
  let from = 0;
  for (const x of extra) {
    for (
      let at = text.indexOf(x, from);
      at >= 0;
      at = text.indexOf(x, at + 1)
    ) {
      const end = at + x.length; // only whole lines, never part of a sentence
      if (
        (at && text[at - 1] !== "\n") ||
        (end < text.length && text[end] !== "\n")
      )
        continue;
      text = text.slice(0, at) + text.slice(end);
      from = at;
      break;
    }
  }
  return text;
}

function said(reply) {
  const drawn = textOf(reply);
  const extra = buttonRows(reply);
  const { full, labels } = stripHeadings(reply, drawn);
  const text = stripButtonRows(full, extra);
  // Some sites put a draft in a field where the user can change it.
  const drafts = [...reply.querySelectorAll("textarea")]
    .map((t) => t.value.trim())
    .filter(Boolean);
  if (drafts.length) return [text, ...drafts].join("\n\n");
  if (text.trim()) return text;
  // A very short reply can share a row with buttons, but buttons alone are
  // no reply.
  const walker = document.createTreeWalker(reply, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const at = walker.currentNode.parentElement;
    if (
      walker.currentNode.data.trim() &&
      !at.closest(BUTTON) &&
      visible(at) &&
      !labels.some((h) => h.contains(at))
    )
      return full;
  }
  return "";
}

function read(s, message) {
  const last = shownReplies(s).at(-1);
  if (!last) return { text: "", blocks: [], panel: "" };
  full = true;
  try {
    const blocks = outer(
      [...last.querySelectorAll(`pre, ${EDITOR}`)].filter(shown),
    );
    return {
      text: said(last),
      blocks: blocks.map(textIn),
      panel: besides(s, message).map(pieceText).join("\n\n"),
    };
  } finally {
    full = false;
  }
}

// After a turn the user may get another answer on the page: a second opinion
// from another AI, or a new try. It counts only while the conversation is
// the same one, and only if it is new.
let rest = null;
function settle(s, message) {
  textOf(document.body);
  const last = shownReplies(s).at(-1),
    anchor = shownAt(message) ?? last;
  before = new Set(toolCalls("", boxAt(s.input)).map((c) => squash(c.text)));
  rest = anchor && {
    anchor,
    sign: squash(anchor.innerText).slice(0, 200),
    last,
    size: -1,
    found: null,
  };
  return rest ? (last ? said(last) : "") : null;
}
function freshReply(last) {
  return (
    last &&
    last !== rest.last &&
    last !== rest.anchor &&
    rest.anchor.compareDocumentPosition(last) & Node.DOCUMENT_POSITION_FOLLOWING
  );
}

function later(s, message) {
  if (
    !rest?.anchor.isConnected ||
    !squash(rest.anchor.innerText).includes(rest.sign)
  )
    return null;
  // Looking closer takes long on a long page.
  const size = document.body.textContent.length;
  if (size === rest.size) return rest.found;
  const last = shownReplies(s).at(-1),
    calls = learn(s, message).calls ?? [];
  let found = { text: "", blocks: [] };
  if (freshReply(last)) {
    const { text, blocks } = read(s, message);
    found = { text, blocks };
  }
  if (calls.length && !found.text.includes("@@tool"))
    found = { text: calls.map((c) => c.trim()).join("\n"), blocks: calls };
  Object.assign(rest, { size, found });
  return found;
}
