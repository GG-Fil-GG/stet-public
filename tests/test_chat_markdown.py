"""Agent-reply markdown renderer tests (Hardening H2).

``static/js/chat_markdown.js`` is plain JS; these cases run it under Node so the
escape-first guarantee is checked automatically. Skips (with a reason) only when
Node is not installed.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

RENDERER = Path(__file__).resolve().parent.parent / "static" / "js" / "chat_markdown.js"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js not installed; chat_markdown.js not exercised")


def render_all(texts: list[str]) -> list[str]:
    script = (
        f"const {{ renderChatMarkdown }} = require({json.dumps(str(RENDERER))});"
        "const inputs = JSON.parse(require('fs').readFileSync(0, 'utf8'));"
        "process.stdout.write(JSON.stringify(inputs.map(renderChatMarkdown)));"
    )
    out = subprocess.run(
        [NODE, "-e", script], input=json.dumps(texts), capture_output=True, text=True, check=True
    )
    return json.loads(out.stdout)


def render(text: str) -> str:
    return render_all([text])[0]


class TestInline:
    def test_bold_italic_code(self):
        assert render("**Abstract** is *fine* and `x_y`") == (
            "<p><strong>Abstract</strong> is <em>fine</em> and <code>x_y</code></p>"
        )

    def test_underscore_italic_and_bold(self):
        assert render("_one_ and __two__") == "<p><em>one</em> and <strong>two</strong></p>"

    def test_snake_case_is_not_italic(self):
        assert render("see edit_paragraph and add_comment_reply") == (
            "<p>see edit_paragraph and add_comment_reply</p>"
        )

    def test_markup_inside_code_is_literal(self):
        assert render("`**not bold**`") == "<p><code>**not bold**</code></p>"

    def test_lone_asterisks_stay_literal(self):
        assert render("2 * 3 = 6") == "<p>2 * 3 = 6</p>"


class TestBlocks:
    def test_paragraphs_and_line_breaks(self):
        assert render("First line\nsecond line\n\nNext para") == (
            "<p>First line<br>second line</p><p>Next para</p>"
        )

    def test_bullet_list(self):
        assert render("Changes:\n- one\n* two") == (
            "<p>Changes:</p><ul><li>one</li><li>two</li></ul>"
        )

    def test_numbered_list_keeps_start(self):
        assert render("1. a\n2. b") == "<ol><li>a</li><li>b</li></ol>"
        assert render("3. c") == '<ol start="3"><li>c</li></ol>'

    def test_nested_list(self):
        assert render("- top\n  - child\n- next") == (
            "<ul><li>top<ul><li>child</li></ul></li><li>next</li></ul>"
        )

    def test_list_type_switch(self):
        assert render("- a\n1. b") == "<ul><li>a</li></ul><ol><li>b</li></ol>"

    def test_headings_render_as_bold_lines(self):
        assert render("## Summary\nText") == (
            '<p class="ws-md-heading"><strong>Summary</strong></p><p>Text</p>'
        )

    def test_empty_input(self):
        assert render("") == ""


class TestEscaping:
    def test_script_tag_is_escaped(self):
        html = render("<script>alert(1)</script>")
        assert "<script" not in html
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html

    def test_img_onerror_is_escaped(self):
        html = render('<img src=x onerror="alert(1)">')
        assert "<img" not in html
        assert "&lt;img" in html and "&quot;" in html

    def test_markdown_links_are_not_produced(self):
        html = render("[click](javascript:alert(1)) ![i](x.png)")
        assert "<a" not in html and "<img" not in html
        assert "[click](javascript:alert(1))" in html

    def test_markup_inside_bold_is_escaped(self):
        assert render("**<b>x</b>**") == "<p><strong>&lt;b&gt;x&lt;/b&gt;</strong></p>"

    def test_only_whitelisted_tags_are_emitted(self):
        import re

        sample = "# H\n**b** *i* `c`\n- a\n  - b\n1. x\n<div onclick=x>'\"&"
        tags = set(re.findall(r"</?([a-z]+)", render(sample)))
        assert tags <= {"p", "br", "strong", "em", "code", "ul", "ol", "li"}
