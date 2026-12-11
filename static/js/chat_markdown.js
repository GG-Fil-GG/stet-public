/* Safe markdown subset for agent chat replies (Hardening H2).
 *
 * Escape first, then format: the input is HTML-escaped before any markup is
 * recognised, and the only tags ever emitted are the ones below. No links,
 * images, or raw HTML are produced from model text.
 *
 * Supported: paragraphs (blank line), line breaks, "- " / "* " bullets and
 * "1. " numbered lists (one nesting level by indentation), **bold**,
 * *italic* / _italic_, `inline code`, and #–### headings (bold lines).
 */
(function (root) {
  "use strict";

  function escapeHtml(s) {
    return s
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function renderInline(text) {
    const codes = [];
    let out = text.replace(/`([^`]+)`/g, (_, c) => {
      codes.push(c);
      return `\u0000${codes.length - 1}\u0000`;
    });
    out = out
      .replace(/\*\*(\S(?:.*?\S)?)\*\*/g, "<strong>$1</strong>")
      .replace(/__(\S(?:.*?\S)?)__/g, "<strong>$1</strong>")
      .replace(/\*([^\s*](?:[^*]*?[^\s*])?)\*/g, "<em>$1</em>")
      .replace(
        /(^|[^A-Za-z0-9_])_([^\s_](?:[^_]*?[^\s_])?)_(?![A-Za-z0-9_])/g,
        "$1<em>$2</em>"
      );
    return out.replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${codes[Number(i)]}</code>`);
  }

  function renderChatMarkdown(text) {
    const source = String(text == null ? "" : text)
      .replace(/\u0000/g, "")
      .replace(/\r\n?/g, "\n");
    const lines = escapeHtml(source).split("\n");
    const out = [];
    const stack = []; // open list tags; each has an open <li>
    let para = [];

    const closeTo = (depth) => {
      while (stack.length > depth) out.push(`</li></${stack.pop()}>`);
    };
    const flushPara = () => {
      if (para.length) {
        out.push(`<p>${para.map(renderInline).join("<br>")}</p>`);
        para = [];
      }
    };

    for (const line of lines) {
      if (!line.trim()) {
        flushPara();
        closeTo(0);
        continue;
      }
      const heading = /^\s{0,3}(#{1,3})\s+(.+?)\s*#*\s*$/.exec(line);
      if (heading) {
        flushPara();
        closeTo(0);
        out.push(`<p class="ws-md-heading"><strong>${renderInline(heading[2])}</strong></p>`);
        continue;
      }
      const item = /^(\s*)(?:([-*+])|(\d+)[.)])\s+(.*)$/.exec(line);
      if (item) {
        flushPara();
        const indent = item[1].replace(/\t/g, "  ").length;
        const depth = indent >= 2 && stack.length ? 2 : 1;
        const tag = item[2] ? "ul" : "ol";
        closeTo(depth);
        if (stack.length === depth && stack[depth - 1] !== tag) closeTo(depth - 1);
        if (stack.length === depth) {
          out.push("</li><li>");
        } else {
          const start = tag === "ol" && Number(item[3]) !== 1 ? ` start="${Number(item[3])}"` : "";
          out.push(`<${tag}${start}><li>`);
          stack.push(tag);
        }
        out.push(renderInline(item[4]));
        continue;
      }
      if (stack.length && /^\s+/.test(line)) {
        out.push(`<br>${renderInline(line.trim())}`);
        continue;
      }
      closeTo(0);
      para.push(line.trim());
    }
    flushPara();
    closeTo(0);
    return out.join("");
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { renderChatMarkdown };
  } else {
    root.renderChatMarkdown = renderChatMarkdown;
  }
})(typeof window !== "undefined" ? window : globalThis);
