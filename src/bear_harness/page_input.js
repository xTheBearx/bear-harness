// Select, fill and send messages in the current frame.
// The host is checked in the same step as the typing, so a page that has
// just moved on to another site can never receive the message.
const allowed = (hosts) => hosts.includes(location.hostname);

// Editors that keep the text in a form of their own. They take it only the
// way a user pastes.
const PASTED =
  "[data-slate-editor], [data-lexical-editor], .public-DraftEditor-content";

// Get ready to replace what is in the box. Returns how the text has to be
// entered.
function select(s, hosts) {
  const box = allowed(hosts) && boxAt(s.input);
  if (!box) return "";
  rest = null;
  noteIdle(box);
  usual = new WeakSet(signs().map(({ e }) => e));
  typedOnce = true;
  textOf(document.body);
  before = new Set(toolCalls("", box).map((c) => squash(c.text)));
  old = new Set(
    outer([...document.querySelectorAll(PIECE)]).map((e) =>
      squash(pieceText(e)),
    ),
  );
  box.focus();
  if ("value" in box) {
    box.select();
    return "value";
  }
  selectContents(box);
  return box.closest(PASTED) ? "paste" : "type";
}

function selectContents(box) {
  // From the first to the last place for text, leaving out a placeholder.
  const spots = [],
    walker = document.createTreeWalker(box, NodeFilter.SHOW_ALL, (n) =>
      n.nodeType === 1 && n.getAttribute("contenteditable") === "false"
        ? NodeFilter.FILTER_REJECT
        : NodeFilter.FILTER_ACCEPT,
    );
  while (walker.nextNode())
    if (!walker.currentNode.firstChild) spots.push(walker.currentNode);
  if (spots.length) {
    const from = spots[0],
      to = spots.at(-1),
      text = (n) => n.nodeType === 3,
      at = (n) => [...n.parentNode.childNodes].indexOf(n);
    getSelection().setBaseAndExtent(
      text(from) ? from : from.parentNode,
      text(from) ? 0 : at(from),
      text(to) ? to : to.parentNode,
      text(to) ? to.length : at(to),
    );
  } else getSelection().selectAllChildren(box);
}

function writeValue(box, text) {
  const proto =
    box.localName === "textarea" ? HTMLTextAreaElement : HTMLInputElement;
  Object.getOwnPropertyDescriptor(proto.prototype, "value").set.call(box, text);
  box.dispatchEvent(
    new InputEvent("input", { bubbles: true, inputType: "insertText" }),
  );
  box.dispatchEvent(new Event("change", { bubbles: true }));
}

function writeText(box, text) {
  // insertText turns empty lines into <div><br></div>, adding a newline in
  // innerText. In preformatted fields insert one escaped text node instead.
  if (
    text.includes("\n") &&
    /^(pre|pre-wrap|break-spaces)$/.test(getComputedStyle(box).whiteSpace)
  ) {
    const span = document.createElement("span");
    span.textContent = text;
    document.execCommand("insertHTML", false, span.innerHTML);
  } else document.execCommand("insertText", false, text);
}

function fill(s, text, hosts, how) {
  const box = allowed(hosts) && boxAt(s.input);
  if (!box) return false;
  if (how === "value") {
    writeValue(box, text);
  } else if (how === "type") {
    writeText(box, text);
  } else {
    const data = new DataTransfer();
    data.setData("text/plain", text);
    box.dispatchEvent(
      new ClipboardEvent("paste", {
        bubbles: true,
        cancelable: true,
        clipboardData: data,
      }),
    );
  }
  return true;
}

const typed = (s) => {
  const box = boxAt(s.input);
  return box
    ? "value" in box
      ? box.value
      : box.innerText.replace(/[\uFEFF\u200B]/g, "")
    : "";
};

function send(s, hosts, expected) {
  if (!allowed(hosts)) return false;
  // An editor can reformat a paste while we wait for Send to become enabled.
  if (typed(s).replace(/\r\n?/g, "\n") !== expected) return "changed";
  if (s.send) {
    const button = all(s.send).find((e) => visible(e) && enabled(e));
    button?.click();
    return Boolean(button);
  }
  const box = boxAt(s.input),
    key = {
      key: "Enter",
      code: "Enter",
      keyCode: 13,
      which: 13,
      bubbles: true,
      cancelable: true,
    };
  if (!box) return false;
  if (box.dispatchEvent(new KeyboardEvent("keydown", key)))
    box.closest("form")?.requestSubmit();
  box.dispatchEvent(new KeyboardEvent("keyup", key));
  return true;
}
