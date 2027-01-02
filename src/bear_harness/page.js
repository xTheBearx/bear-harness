// Describe the current page, draw outlines and publish the frame API.
// The debug log describes the DOM around the message box and the last
// reply. Include text lengths and short button labels. Omit chat content.
const PLAIN = /^[\w.:-]{1,40}$/,
  CONTROL = `button, [role=button], ${FIELD}`;
const DEBUG_ATTRIBUTE =
  /^(role|type|name|contenteditable|disabled|placeholder|aria-|data-)/;
function attributes(e) {
  let out = "";
  for (const a of e.getAttributeNames()) {
    if (!DEBUG_ATTRIBUTE.test(a)) continue;
    const v = e.getAttribute(a),
      hint =
        /^(placeholder|aria-label)$/.test(a) &&
        e.matches(CONTROL) &&
        v.length <= 40;
    out +=
      PLAIN.test(v) || hint
        ? `[${a}=${v}]`
        : v
          ? `[${a}=(${v.length})]`
          : `[${a}]`;
  }
  return out;
}

function caption(e) {
  let out = "";
  const own =
    "value" in e && e.matches(FIELD)
      ? e.value
      : [...e.childNodes]
          .filter((n) => n.nodeType === 3)
          .map((n) => n.data)
          .join("")
          .trim();
  const shown = e.matches("button, [role=button]")
    ? (e.innerText ?? "").trim()
    : "";
  if (shown && shown.length <= 25) out += ` "${shown.replace(/\s+/g, " ")}"`;
  else if (own) out += ` (${own.length} characters)`;
  return out;
}

function name(e) {
  let out = e.localName + (PLAIN.test(e.id) ? "#" + e.id : "");
  out += [...e.classList]
    .slice(0, 5)
    .map((c) => "." + c.slice(0, 30))
    .join("");
  out += attributes(e) + caption(e);
  return out + (visible(e) || e.querySelector("*") ? "" : " hidden");
}
const inside = (e) =>
  [...(e.shadowRoot ?? e).children].filter(
    (c) =>
      c !== layer && !c.matches("svg, script, style, link, meta, template"),
  );
function tree(root, room) {
  const lines = [];
  const walk = (e, depth) => {
    if (lines.length >= room) return;
    lines.push(" ".repeat(depth) + name(e));
    let last = "",
      same = 0;
    const rest = () => {
      if (same > 2)
        lines.push(" ".repeat(depth + 1) + `(${same - 2} more like it)`);
    };
    for (const c of inside(e)) {
      const like = c.localName + c.className;
      if (like !== last) {
        rest();
        last = like;
        same = 0;
      }
      if (++same <= 2) walk(c, depth + 1);
    }
    rest();
  };
  walk(root, 0);
  return lines.length >= room ? [...lines.slice(0, room), "(cut)"] : lines;
}
function path(e) {
  const out = [];
  for (let n = parent(e); n && n !== document.body; n = parent(n))
    out.unshift(
      n.localName +
        (n.classList[0] ? "." + n.classList[0].slice(0, 30) : "") +
        (n.getAttribute("role") ? `[role=${n.getAttribute("role")}]` : ""),
    );
  return out.join(" > ");
}
function showFollowing(start, area, show) {
  const outside = (e) => !(area && e.contains(area));
  // What comes between the last thing said and the message box, such as a
  // button to go on.
  let room = 5;
  for (let n = start; n && n !== document.body && outside(n); n = parent(n))
    for (let e = n.nextElementSibling; e && room > 0; e = e.nextElementSibling)
      if (e !== layer && visible(e) && outside(e)) {
        show("After it", e, 25);
        room--;
      }
}

function showOther(known, show) {
  // Texts elsewhere, such as code in a panel next to the chat.
  const others = [
    ...document.querySelectorAll(
      `pre, textarea, iframe, ${EDITABLE}, ` +
        "[role=dialog], [role=alert], [class*=editor]",
    ),
  ].filter(
    (e) => visible(e) && !known.some((k) => k.contains(e) || e.contains(k)),
  );
  for (const e of others
    .filter((e) => !others.some((o) => o !== e && o.contains(e)))
    .slice(-6))
    show("Elsewhere", e, 12);
}

function sketch(s, message) {
  const box = boxAt(s.input),
    last = shownReplies(s).at(-1),
    asked = shownAt(message),
    out = [];
  const area = box && around(box);
  const show = (title, e, room) => {
    if (e)
      out.push(
        `${title}, in ${path(e) || "body"}:`,
        ...tree(e, room).map((l) => "  " + l),
      );
    else out.push(`${title}: none`);
  };
  out.push(
    `${shownReplies(s).length} replies, ` +
      `${document.querySelectorAll("iframe").length} frames, ` +
      `window ${innerWidth} x ${innerHeight}`,
  );
  show("Message box", area, 60);
  show("Last message", asked, 12);
  show("Last reply", last, 90);
  showFollowing(last ?? asked, area, show);
  showOther([area, asked, last].filter(Boolean), show);
  return out.join("\n");
}

// outlines
const style = /*BEAR_STYLE*/ {};
let layer = null,
  wanted = {},
  hover = null;
function outline(e, text, color, dash) {
  const r = e.getBoundingClientRect(),
    d = document.createElement("div"),
    t = document.createElement("div");
  const line = style.stroke,
    pad = 2 * line;
  d.style.cssText = `
    position:fixed;left:${r.left - pad}px;top:${r.top - pad}px;
    width:${r.width + pad}px;height:${r.height + pad}px;
    border:${line}px ${dash ? "dashed" : "solid"} ${color};
    border-radius:${style.radius}px;`;
  t.style.cssText = `
    position:absolute;left:-${line}px;
    top:${r.top < style.row + pad ? line : -style.row}px;
    background:${color};color:${style.text};
    font:${style.weight} ${style.body}px ${style.font};
    padding:${style.padding}px ${style.gap}px;
    border-radius:${style.radius}px;white-space:nowrap;`;
  t.textContent = text;
  d.append(t);
  layer.shadowRoot.append(d);
}
function draw() {
  if (!layer?.isConnected) {
    layer = document.createElement("div");
    layer.style.cssText =
      "all:initial;position:fixed;inset:0;" +
      "pointer-events:none;z-index:2147483647;";
    layer.attachShadow({ mode: "open" });
    document.documentElement.append(layer);
  }
  layer.shadowRoot.replaceChildren();
  for (const [text, selector] of Object.entries(wanted)) {
    const e = all(selector).filter(visible).at(-1);
    if (e) outline(e, text, style.found);
  }
  if (hover) outline(hover, "Click to choose", style.pick, true);
}
let timer = 0;
function marks(next) {
  wanted = next;
  const on = Object.keys(wanted).length > 0 || picking;
  if (on && !timer) timer = setInterval(draw, 250);
  if (!on && timer) {
    clearInterval(timer);
    timer = 0;
    layer?.remove();
    layer = null;
  }
  return true;
}

// picking
let picking = null,
  result = null,
  reply = null;
const EVENTS = ["pointerdown", "mousedown", "pointerup", "mouseup", "click"];
const target = (ev) => {
  const e = ev.composedPath().find((n) => n.nodeType === 1);
  if (picking === "input") {
    // A click next to the text, or on a hint that lies over it, means the
    // field in that panel.
    const known = e.closest(FIELD);
    for (
      let n = e, i = 0;
      !known && n && n !== document.body && i < 5;
      n = parent(n), i++
    )
      if (fieldIn(n)) return fieldIn(n);
    return known || e;
  }
  if (picking === "send")
    return e.closest("button, [role=button], input[type=submit]") || e;
  return e;
};
const over = (ev) => {
  hover = target(ev);
  draw();
};
const swallow = (ev) => {
  ev.preventDefault();
  ev.stopImmediatePropagation();
  if (ev.type !== "click") return;
  const e = target(ev),
    kind = picking;
  pickStop();
  if (kind === "reply") {
    reply = e;
    result = "clicked";
  } else if (kind === "user") result = reply ? replies(reply, e) : "";
  else result = control(e);
};
const key = (ev) => {
  if (ev.key === "Escape") {
    ev.preventDefault();
    pickStop();
    result = "cancelled";
  }
};
function pickStop() {
  picking = hover = null;
  EVENTS.forEach((n) => window.removeEventListener(n, swallow, true));
  window.removeEventListener("pointerover", over, true);
  window.removeEventListener("keydown", key, true);
  marks(wanted);
  if (layer) draw();
  return true;
}
function pickStart(kind) {
  pickStop();
  result = null;
  picking = kind;
  EVENTS.forEach((n) => window.addEventListener(n, swallow, true));
  window.addEventListener("pointerover", over, true);
  window.addEventListener("keydown", key, true);
  marks(wanted);
  return true;
}
const pickResult = () => {
  const r = result;
  result = null;
  return r;
};

window.__wh = {
  detect,
  signIn,
  state,
  learn,
  answered,
  ignoreSigns,
  unroll,
  read,
  pressMore,
  settle,
  later,
  select,
  fill,
  typed,
  send,
  marks,
  pickStart,
  pickStop,
  pickResult,
  sketch,
};
