/* Stet workspace preview (Stage 3 M3).
 *
 * Renders the preview copy (GET /document/preview) with docx-preview and
 * decorates it using the hidden bookmarks Stet adds (src/workspace/preview.py):
 *   _stet_p_{paraId}                 paragraph start (chat links)
 *   _stet_c_{threadId}_s / _e        comment range (card <-> text, shading)
 *   _stet_r_{n}_{i|d|f}_{author}_s/_e  tracked change (author colour, marks)
 * docx-preview turns each bookmark into an empty <span id="name">.
 *
 * Exposes window.StetPreview.
 */
(() => {
  "use strict";

  const PALETTE = ["#2563eb", "#b91c1c", "#7c3aed", "#c2410c", "#0f766e", "#be185d", "#4d7c0f", "#a16207"];
  const STET_COLOUR = "#059669";
  const STET_AUTHOR = "Stet";
  const KIND = { i: "Inserted", d: "Deleted", f: "Formatted" };
  const OPTIONS = {
    className: "docx",
    inWrapper: true,
    breakPages: true,
    experimental: true,
    renderChanges: true,
    renderComments: false,
    renderHeaders: true,
    renderFooters: true,
    renderFootnotes: true,
    renderEndnotes: true,
    useBase64URL: true,
  };
  const hasHighlight = Boolean(window.CSS && CSS.highlights && window.Highlight);

  let seq = 0;
  let current = null;
  let commentRanges = new Map();
  let warned = false;
  let observed = null;

  function observe(stage) {
    if (observed === stage || !window.ResizeObserver) return;
    observed = stage;
    new ResizeObserver(() => current && fitWidth(current)).observe(stage);
  }

  function warnNoHighlight() {
    if (warned || hasHighlight) return;
    warned = true;
    console.info("Stet preview: CSS Highlight API not available; commented text is not shaded.");
  }

  function authorColour(authors, index) {
    const name = authors[index];
    if (name === STET_AUTHOR) return STET_COLOUR;
    const others = authors.filter((a) => a !== STET_AUTHOR);
    return PALETTE[Math.max(0, others.indexOf(name)) % PALETTE.length];
  }

  function byId(root, id) {
    return root ? root.querySelector(`#${CSS.escape(id)}`) : null;
  }

  function between(start, end) {
    const out = [];
    for (let n = start.nextSibling; n && n !== end; n = n.nextSibling) {
      if (n.nodeType === 1 && !(n.id && n.id.startsWith("_stet_"))) out.push(n);
    }
    return out;
  }

  function decorateChanges(root, authors) {
    root.querySelectorAll('span[id^="_stet_r_"][id$="_s"]').forEach((start) => {
      const parts = start.id.split("_"); // ["", "stet", "r", n, kind, author, "s"]
      const kind = parts[4];
      const author = Number(parts[5]);
      const end = byId(root, start.id.slice(0, -1) + "e");
      if (!end || end.parentNode !== start.parentNode) return;
      const colour = authorColour(authors, author);
      const title = `${KIND[kind] || "Changed"} by ${authors[author] || "unknown"}`;
      between(start, end).forEach((el) => {
        el.classList.add(kind === "f" ? "stet-formatted" : "stet-change");
        el.style.setProperty("--stet-author", colour);
        el.title = title;
      });
    });
  }

  function collectCommentRanges(root) {
    const ranges = new Map();
    root.querySelectorAll('span[id^="_stet_c_"][id$="_s"]').forEach((start) => {
      const end = byId(root, start.id.slice(0, -1) + "e");
      if (!end) return;
      const range = new Range();
      range.setStartAfter(start);
      range.setEndBefore(end);
      ranges.set(start.id.slice("_stet_c_".length, -2), range);
    });
    return ranges;
  }

  function fitWidth(root) {
    const wrapper = root.querySelector(".docx-wrapper") || root;
    const page = wrapper.querySelector("section.docx");
    wrapper.style.zoom = "";
    if (!page) return;
    const available = root.clientWidth;
    const needed = page.offsetWidth + 32;
    if (available > 0 && needed > available) wrapper.style.zoom = String(available / needed);
  }

  /** Render the open document into `stage`. Resolves false when a newer render superseded it. */
  async function render(workspaceId, stage) {
    const mine = ++seq;
    if (!window.docx || !window.docx.renderAsync) throw new Error("docx-preview not loaded");
    const resp = await fetch(`/api/workspace/${workspaceId}/document/preview`, { cache: "no-store" });
    if (!resp.ok) throw new Error(`Preview request failed (${resp.status})`);
    const authors = JSON.parse(resp.headers.get("X-Stet-Change-Authors") || "[]");
    const blob = await resp.blob();
    if (mine !== seq) return false;

    const next = document.createElement("div");
    next.className = "ws-preview-doc is-rendering";
    stage.appendChild(next);
    try {
      await window.docx.renderAsync(blob, next, next, OPTIONS);
    } catch (e) {
      next.remove();
      throw e;
    }
    if (mine !== seq) {
      next.remove();
      return false;
    }
    if (current && current !== next) current.remove();
    current = next;
    next.classList.remove("is-rendering");
    decorateChanges(next, authors);
    commentRanges = collectCommentRanges(next);
    fitWidth(next);
    observe(stage);
    return true;
  }

  function clear() {
    seq++;
    if (current) current.remove();
    current = null;
    commentRanges = new Map();
    if (hasHighlight) {
      ["stet-comment", "stet-comment-resolved", "stet-flash"].forEach((n) => CSS.highlights.delete(n));
    }
  }

  function active() {
    return Boolean(current && current.isConnected);
  }

  /** Shade commented text; `comments` are the thread rows from GET /document. */
  function shadeComments(comments) {
    if (!hasHighlight) return warnNoHighlight();
    const open = new Highlight();
    const resolved = new Highlight();
    const status = new Map((comments || []).map((t) => [String(t.thread_id), t.status]));
    commentRanges.forEach((range, id) => {
      (status.get(id) === "resolved" ? resolved : open).add(range);
    });
    CSS.highlights.set("stet-comment", open);
    CSS.highlights.set("stet-comment-resolved", resolved);
  }

  function scrollTo(el) {
    const target = el.closest("p, td, li") || el.parentElement || el;
    target.scrollIntoView({ behavior: "smooth", block: "center" });
    return target;
  }

  function flashElement(el) {
    el.classList.add("ws-flash");
    setTimeout(() => el.classList.remove("ws-flash"), 1200);
  }

  function revealComment(threadId) {
    const start = byId(current, `_stet_c_${threadId}_s`);
    if (!active() || !start) return false;
    const target = scrollTo(start);
    const range = commentRanges.get(String(threadId));
    if (hasHighlight && range) {
      CSS.highlights.set("stet-flash", new Highlight(range));
      setTimeout(() => CSS.highlights.delete("stet-flash"), 1200);
    } else {
      flashElement(target);
    }
    return true;
  }

  function revealParagraph(paraId) {
    const mark = byId(current, `_stet_p_${paraId}`);
    if (!active() || !mark) return false;
    flashElement(scrollTo(mark));
    return true;
  }

  function caretAt(x, y) {
    if (document.caretPositionFromPoint) {
      const pos = document.caretPositionFromPoint(x, y);
      return pos ? { node: pos.offsetNode, offset: pos.offset } : null;
    }
    if (document.caretRangeFromPoint) {
      const r = document.caretRangeFromPoint(x, y);
      return r ? { node: r.startContainer, offset: r.startOffset } : null;
    }
    return null;
  }

  /** Thread id of the commented text at a click, or null. */
  function threadAt(event) {
    if (!active() || !current.contains(event.target)) return null;
    const caret = caretAt(event.clientX, event.clientY);
    if (!caret) return null;
    for (const [id, range] of commentRanges) {
      try {
        if (range.isPointInRange(caret.node, caret.offset)) return id;
      } catch (e) {
        /* point in another document fragment */
      }
    }
    return null;
  }

  window.StetPreview = { render, clear, active, shadeComments, revealComment, revealParagraph, threadAt };
})();
