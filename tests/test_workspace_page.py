"""Workspace UI shell page smoke tests (Stage 1, Milestone 5).

The three-panel agentic UI is JS-driven; these tests only assert that the page
route serves and references its static assets. UI behavior is covered by the M4
JSON API tests plus manual QA.
"""


def test_workspace_page_serves(client):
    res = client.get("/workspace")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/html")
    body = res.text
    assert "/static/js/workspace.js" in body
    assert "/static/css/workspace.css" in body
    # Cache-busting version token so browsers refetch updated assets.
    assert "/static/js/workspace.js?v=" in body
    assert "/static/css/workspace.css?v=" in body
    # Three-panel anchors the JS binds to.
    assert 'id="ws-file-tree"' in body
    assert 'id="ws-document-body"' in body
    assert 'id="ws-chat-messages"' in body
    # M6a: the comments side list rail.
    assert 'id="ws-comments"' in body
    # M9b: workspace-config controls in the settings modal.
    assert 'id="ws-tool-error-policy"' in body
    assert 'id="ws-checkpoint-policy"' in body
    assert 'id="ws-max-agent-steps"' in body
    assert 'id="ws-max-checkpoints"' in body
    # M9c-prep: context trim budget control.
    assert 'id="ws-context-token-budget"' in body


def test_chat_messages_preserve_line_breaks(client):
    """M9h: multi-paragraph replies must not collapse into one line.

    H2: agent replies now go through the markdown renderer (paragraphs/<br>,
    covered in test_chat_markdown.py); user messages keep pre-wrap.
    """
    css = client.get("/static/css/workspace.css").text
    js = client.get("/static/js/workspace.js").text
    assert "white-space: pre-wrap" in css.split(".ws-msg-user {", 1)[1].split("}", 1)[0]
    assert js.count('<div class="ws-msg-text">') == 2  # history replay + live result
    assert js.count("agentTextHtml(") == 3  # definition + both render paths


def test_chat_markdown_loaded_before_workspace_js(client):
    """H2: renderChatMarkdown must exist when workspace.js renders history."""
    body = client.get("/workspace").text
    md = body.index("/static/js/chat_markdown.js?v=")
    assert md < body.index("/static/js/workspace.js?v=")
    assert client.get("/static/js/chat_markdown.js").status_code == 200


def test_chat_turns_have_step_summary(client):
    """H2: each tool-using turn shows a clickable step summary; Details toggles all."""
    js = client.get("/static/js/workspace.js").text
    css = client.get("/static/css/workspace.css").text
    assert 'class="ws-steps-summary"' in js
    assert "function setStepsOpen" in js
    assert "#ws-chat-messages .ws-steps-summary" in js  # global toggle drives every summary
    assert ".ws-steps-summary" in css


def test_citation_warnings_in_chat_and_save(client):
    """H3: degraded/removed citation badges, summary counts, and the save warning."""
    js = client.get("/static/js/workspace.js").text
    css = client.get("/static/css/workspace.css").text
    assert "function stepCitationNotes" in js
    assert "will be saved as plain text" in js
    assert "removed_citation_texts" in js
    assert 'citationCount("degraded_citations")' in js
    assert 'citationCount("removed_citations")' in js
    assert "function saveToast" in js
    assert js.count("saveToast(") >= 3  # definition + Save + Save a copy
    assert ".ws-step-warn" in css


def test_reply_only_and_noop_notes_in_chat(client):
    """H4: 'reply only, no edit' / 'no change' step notes and their summary counts."""
    js = client.get("/static/js/workspace.js").text
    assert "r.thread_edited === false" in js and "reply only, no edit" in js
    assert "r.unchanged" in js and "no change" in js
    assert "without an edit" in js
    assert "without change" in js


def test_comment_bubbles_hide_referenced_text(client):
    """H4: bubbles no longer quote the anchored text (the model still receives it)."""
    js = client.get("/static/js/workspace.js").text
    css = client.get("/static/css/workspace.css").text
    assert "ws-comment-quote" not in js and "ws-comment-quote" not in css
    assert "scrollToAnchor(t.thread_id)" in js


def test_progress_polling_refreshes_document(client):
    """H2: the poll re-renders the document when doc_revision grows."""
    js = client.get("/static/js/workspace.js").text
    assert "data.doc_revision" in js
    assert "refreshDocument({ silent: true })" in js


def test_root_redirects_to_workspace(client):
    """M9c route flip: `/` is a temporary redirect to the workspace."""
    res = client.get("/", follow_redirects=False)
    assert res.status_code == 307
    assert res.headers["location"] == "/workspace"
    followed = client.get("/")
    assert followed.status_code == 200
    assert 'id="ws-chat-messages"' in followed.text


def test_card_ui_served_at_legacy(client):
    res = client.get("/legacy")
    assert res.status_code == 200
    assert 'hx-post="/upload"' in res.text


def test_ui_cross_links(client):
    assert 'href="/legacy"' in client.get("/workspace").text
    assert 'href="/workspace"' in client.get("/legacy").text


def test_card_ui_navigation_stays_in_legacy():
    """Card UI "go home" navigations must not bounce into the workspace via `/`."""
    from pathlib import Path
    templates = Path(__file__).resolve().parent.parent / "templates"
    for rel in ("base.html", "partials/thread_list.html"):
        text = (templates / rel).read_text(encoding="utf-8")
        assert "location.href = '/'" not in text, rel
        assert "location.href = '/legacy'" in text, rel
