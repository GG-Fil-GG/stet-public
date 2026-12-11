"""Stage 2 M1–M2: MCP server, read-only folder tools, document sessions and editing tools."""

import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import anyio
import pytest
from mcp import Client, StdioServerParameters

from src.agent.registry import get_tool
from src.agent.tools import list_comments, resolve_in_workspace
from src.checkpoints import CheckpointStore
from src.document_model import parse_docx
from src.document_model.tracked_changes import list_tracked_changes
from src.mcp_server import MCP_TOOL_NAMES, McpDocumentSession, build_server
from src.mcp_server.guidance import (
    DESCRIPTION_OVERRIDES,
    FIELD_DESCRIPTION_OVERRIDES,
    INSTRUCTIONS,
    INSTRUCTIONS_CORE_LIMIT,
    INSTRUCTIONS_MAX_LENGTH,
)
from src.mcp_server.__main__ import main as mcp_main
from tests.test_support import TEST_DOCX

REPO_ROOT = Path(__file__).resolve().parent.parent


def _make_folder(tmp_path: Path) -> Path:
    root = tmp_path / "workspace"
    (root / "notes").mkdir(parents=True)
    shutil.copy(TEST_DOCX, root / "manuscript.docx")
    (root / "notes" / "brief.txt").write_text("Dose ≥10 mg; keep the tone neutral.", encoding="utf-8")
    return root


def _call(root: Path, name: str, arguments: dict | None = None):
    async def run():
        async with Client(build_server(root)) as client:
            return await client.call_tool(name, arguments or {})

    return anyio.run(run)


def _payload(result) -> dict:
    return json.loads(result.content[0].text)


def _loop_style(name: str, root: Path, **arguments):
    """Call a registry handler the way the agent loop does (inject root, resolve paths)."""
    spec = get_tool(name)
    kwargs = dict(arguments)
    if spec.requires_workspace_root:
        kwargs["workspace_root"] = root
    for arg in spec.path_args:
        kwargs[arg] = str(resolve_in_workspace(root, kwargs[arg]))
    return spec.handler(**kwargs)


def _snapshot(root: Path) -> list[str]:
    return sorted(str(p.relative_to(root)) for p in root.rglob("*"))


class TestToolListing:
    def test_lists_exactly_the_exposed_tools_with_registry_schemas(self, tmp_path):
        root = _make_folder(tmp_path)

        async def run():
            async with Client(build_server(root)) as client:
                return await client.list_tools()

        tools = anyio.run(run).tools
        assert [t.name for t in tools] == list(MCP_TOOL_NAMES)
        assert [t.name for t in tools] == [
            "list_workspace_files", "read_file", "read_document", "open_document",
            "list_comments", "find_in_document", "read_paragraph", "edit_paragraph",
            "split_paragraph", "merge_paragraphs", "insert_paragraph", "delete_paragraph",
            "move_paragraph", "set_paragraph_style", "format_text",
            "list_tables", "read_table", "edit_table", "delete_table",
            "add_comment_reply", "add_comment", "remove_comment", "resolve_tracked_changes",
            "export_document",
        ]
        for tool in tools:
            if tool.name == "open_document":
                assert tool.input_schema["required"] == ["path"]
                continue
            spec = get_tool(tool.name)
            assert tool.description == DESCRIPTION_OVERRIDES.get(tool.name, spec.description)
            expected = spec.json_schema()
            for field_name, text in FIELD_DESCRIPTION_OVERRIDES.get(tool.name, {}).items():
                expected["properties"][field_name]["description"] = text
            assert tool.input_schema == expected


class TestReadTools:
    def test_list_workspace_files_matches_loop(self, tmp_path):
        root = _make_folder(tmp_path)
        result = _call(root, "list_workspace_files")
        assert not result.is_error
        assert _payload(result) == json.loads(json.dumps(_loop_style("list_workspace_files", root)))

    def test_read_file_matches_loop_and_keeps_real_characters(self, tmp_path):
        root = _make_folder(tmp_path)
        result = _call(root, "read_file", {"path": "notes/brief.txt"})
        assert not result.is_error
        assert _payload(result) == json.loads(json.dumps(_loop_style("read_file", root, path="notes/brief.txt")))
        assert "≥10 mg" in result.content[0].text
        assert "\\u2265" not in result.content[0].text

    def test_read_document_matches_loop(self, tmp_path):
        root = _make_folder(tmp_path)
        result = _call(root, "read_document", {"path": "manuscript.docx"})
        assert not result.is_error
        payload = _payload(result)
        assert payload == json.loads(json.dumps(_loop_style("read_document", root, path="manuscript.docx")))
        assert payload["thread_count"] > 0


class TestErrors:
    def test_relative_path_outside_folder_refused(self, tmp_path):
        root = _make_folder(tmp_path)
        (tmp_path / "secret.txt").write_text("x", encoding="utf-8")
        result = _call(root, "read_file", {"path": "../secret.txt"})
        assert result.is_error
        assert _payload(result)["error"] == "outside_workspace"

    def test_absolute_path_outside_folder_refused(self, tmp_path):
        root = _make_folder(tmp_path)
        outside = tmp_path / "elsewhere.docx"
        shutil.copy(TEST_DOCX, outside)
        result = _call(root, "read_document", {"path": str(outside)})
        assert result.is_error
        assert _payload(result)["error"] == "outside_workspace"

    def test_missing_file_is_not_found(self, tmp_path):
        root = _make_folder(tmp_path)
        result = _call(root, "read_file", {"path": "notes/missing.txt"})
        assert result.is_error
        assert _payload(result)["error"] == "not_found"

    def test_invalid_arguments_and_unknown_tool_then_valid_call(self, tmp_path):
        root = _make_folder(tmp_path)

        async def run():
            async with Client(build_server(root)) as client:
                bad_args = await client.call_tool("read_file", {"wrong": "x"})
                unknown = await client.call_tool("create_document", {"path": "new.docx"})
                good = await client.call_tool("read_file", {"path": "notes/brief.txt"})
                return bad_args, unknown, good

        bad_args, unknown, good = anyio.run(run)
        assert bad_args.is_error and _payload(bad_args)["error"] == "invalid_arguments"
        assert unknown.is_error and _payload(unknown)["error"] == "unknown_tool"
        assert not good.is_error


class TestFolderUntouched:
    def test_calls_write_nothing(self, tmp_path):
        root = _make_folder(tmp_path)
        before = _snapshot(root)
        _call(root, "list_workspace_files")
        _call(root, "read_document", {"path": "manuscript.docx"})
        _call(root, "read_file", {"path": "notes/brief.txt"})
        assert _snapshot(root) == before
        assert not (root / ".stet").exists()


class TestStdioEntryPoint:
    def test_subprocess_lists_and_calls_tools(self, tmp_path):
        root = _make_folder(tmp_path)
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "src.mcp_server", "--root", str(root)],
            cwd=str(REPO_ROOT),
        )

        async def run():
            async with Client(params) as client:
                tools = await client.list_tools()
                files = await client.call_tool("list_workspace_files", {})
                return tools, files, client.instructions

        tools, files, instructions = anyio.run(run)
        assert instructions == INSTRUCTIONS
        assert [t.name for t in tools.tools] == list(MCP_TOOL_NAMES)
        assert not files.is_error
        assert any(f["path"] == "manuscript.docx" for f in _payload(files)["files"])

    def test_missing_root_exits_non_zero(self, tmp_path):
        assert mcp_main(["--root", str(tmp_path / "nope")]) != 0

    def test_missing_root_subprocess_exit_code(self, tmp_path):
        proc = subprocess.run(
            [sys.executable, "-m", "src.mcp_server", "--root", str(tmp_path / "nope")],
            cwd=REPO_ROOT, capture_output=True, text=True, timeout=60,
        )
        assert proc.returncode != 0
        assert proc.stdout == ""
        assert "folder not found" in proc.stderr


# --------------------------------------------------------------------------- #
# M2: document sessions and editing tools
# --------------------------------------------------------------------------- #

PARA_ID = "61E53057"  # anchors thread 1 in the synthetic test.docx
THREAD_ID = "1"
NEW_TEXT = "Stetomab lowers blood pressure in resistant hypertension by blocking aldosterone synthase."
REPLY = "Toned down; the sentence now states the mechanism of action."
DOCUMENT_TOOLS = (
    "list_comments", "find_in_document", "read_paragraph", "edit_paragraph", "add_comment_reply",
    "add_comment", "remove_comment", "resolve_tracked_changes", "export_document",
)


def _calls(root: Path, *calls: tuple[str, dict]) -> list:
    """Run several calls in one client session (one server, one open document)."""

    async def run():
        async with Client(build_server(root)) as client:
            return [await client.call_tool(name, args) for name, args in calls]

    return anyio.run(run)


def _error(result) -> str:
    assert result.is_error
    return _payload(result)["error"]


def _ok(result) -> dict:
    assert not result.is_error, result.content[0].text
    return _payload(result)


def _checkpoint_count(root: Path) -> int:
    folder = root / ".stet" / "mcp" / "checkpoints"
    return len(CheckpointStore(folder).list()) if folder.exists() else 0


def _docx_signature(path: Path) -> dict:
    """What a revision changes, without timestamps: text, tracked changes, comment threads."""
    model = parse_docx(path)
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8")
    threads = list_comments(model, "all")["threads"]
    return {
        "paragraphs": [p.plain_text for p in model.body.iter_paragraphs()],
        "changes": [(c["kind"], c["author"], c["text"]) for c in list_tracked_changes(xml)],
        "threads": [
            (t["thread_id"], t["status"], [(c["author"], c["text"], c["is_reply"]) for c in t["comments"]])
            for t in threads
        ],
    }


class TestOpenDocument:
    def test_summary_of_a_freshly_opened_document(self, tmp_path):
        root = _make_folder(tmp_path)
        (opened,) = _calls(root, ("open_document", {"path": "manuscript.docx"}))
        payload = _ok(opened)
        expected = _loop_style("read_document", root, path="manuscript.docx")
        assert {k: payload[k] for k in expected} == json.loads(json.dumps(expected))
        assert payload["restored_unsaved_work"] is False
        assert "restored_saved_at" not in payload

    @pytest.mark.parametrize("tool", DOCUMENT_TOOLS)
    def test_document_tools_need_an_open_document(self, tmp_path, tool):
        root = _make_folder(tmp_path)
        args = {"path": "copy.docx"} if tool == "export_document" else {}
        (result,) = _calls(root, (tool, args))
        assert _error(result) == "no_document_open"
        assert "open_document" in _payload(result)["message"]

    def test_missing_outside_and_non_docx_paths(self, tmp_path):
        root = _make_folder(tmp_path)
        shutil.copy(TEST_DOCX, tmp_path / "outside.docx")
        missing, outside, text = _calls(
            root,
            ("open_document", {"path": "nope.docx"}),
            ("open_document", {"path": "../outside.docx"}),
            ("open_document", {"path": "notes/brief.txt"}),
        )
        assert _error(missing) == "not_found"
        assert _error(outside) == "outside_workspace"
        assert _error(text) == "unsupported_format"

    def test_unknown_open_document_argument_is_invalid(self, tmp_path):
        root = _make_folder(tmp_path)
        (result,) = _calls(root, ("open_document", {"path": "manuscript.docx", "mode": "w"}))
        assert _error(result) == "invalid_arguments"


class TestRoundTrip:
    def test_mcp_output_matches_the_agent_loop_path(self, tmp_path):
        root = _make_folder(tmp_path)
        results = _calls(
            root,
            ("open_document", {"path": "manuscript.docx"}),
            ("edit_paragraph", {"para_id": PARA_ID, "new_text": NEW_TEXT, "addresses_thread_id": THREAD_ID}),
            ("add_comment_reply", {"thread_id": THREAD_ID, "text": REPLY}),
            ("export_document", {"path": "out/mcp.docx"}),
        )
        for result in results:
            _ok(result)

        model = parse_docx(root / "manuscript.docx")
        get_tool("edit_paragraph").handler(
            model=model, para_id=PARA_ID, new_text=NEW_TEXT, addresses_thread_id=THREAD_ID
        )
        get_tool("add_comment_reply").handler(model=model, thread_id=THREAD_ID, text=REPLY)
        get_tool("export_document").handler(model=model, path="out/loop.docx", workspace_root=root)

        mcp_sig = _docx_signature(root / "out" / "mcp.docx")
        assert mcp_sig == _docx_signature(root / "out" / "loop.docx")
        assert any(kind == "insertion" and author == "Stet" for kind, author, _ in mcp_sig["changes"])
        assert any(kind == "deletion" and author == "Stet" for kind, author, _ in mcp_sig["changes"])
        thread = next(t for t in mcp_sig["threads"] if t[0] == THREAD_ID)
        assert ("Stet", REPLY, True) in thread[2]

    def test_checkpoint_before_each_mutating_call_only(self, tmp_path):
        root = _make_folder(tmp_path)
        _calls(
            root,
            ("open_document", {"path": "manuscript.docx"}),
            ("list_comments", {}),
            ("read_paragraph", {"para_id": PARA_ID}),
            ("edit_paragraph", {"para_id": PARA_ID, "new_text": NEW_TEXT}),
            ("add_comment_reply", {"thread_id": THREAD_ID, "text": REPLY}),
        )
        assert _checkpoint_count(root) == 2

    def test_escape_codes_in_arguments_are_decoded(self, tmp_path):
        root = _make_folder(tmp_path)
        *_, read = _calls(
            root,
            ("open_document", {"path": "manuscript.docx"}),
            ("edit_paragraph", {"para_id": PARA_ID, "new_text": "Patients aged \\u226518 years were enrolled."}),
            ("read_paragraph", {"para_id": PARA_ID}),
        )
        text = _payload(read)["text"]
        assert "aged ≥18 years" in text
        assert "\\u2265" not in text


class TestUnsavedWork:
    def test_restored_after_restart(self, tmp_path):
        root = _make_folder(tmp_path)
        _calls(
            root,
            ("open_document", {"path": "manuscript.docx"}),
            ("edit_paragraph", {"para_id": PARA_ID, "new_text": NEW_TEXT}),
        )
        opened, read = _calls(
            root,
            ("open_document", {"path": "manuscript.docx"}),
            ("read_paragraph", {"para_id": PARA_ID}),
        )
        payload = _ok(opened)
        assert payload["restored_unsaved_work"] is True
        assert payload["restored_saved_at"]
        assert NEW_TEXT in _payload(read)["text"]

    def test_after_a_save_a_restart_opens_the_pristine_original(self, tmp_path):
        root = _make_folder(tmp_path)
        _calls(
            root,
            ("open_document", {"path": "manuscript.docx"}),
            ("edit_paragraph", {"para_id": PARA_ID, "new_text": NEW_TEXT}),
            ("export_document", {"path": "copy.docx"}),
        )
        (opened,) = _calls(root, ("open_document", {"path": "manuscript.docx"}))
        assert _ok(opened)["restored_unsaved_work"] is False

    def test_switching_documents_with_unsaved_changes_is_refused_unless_discarded(self, tmp_path):
        root = _make_folder(tmp_path)
        shutil.copy(TEST_DOCX, root / "other.docx")
        _, _, refused, discarded = _calls(
            root,
            ("open_document", {"path": "manuscript.docx"}),
            ("edit_paragraph", {"para_id": PARA_ID, "new_text": NEW_TEXT}),
            ("open_document", {"path": "other.docx"}),
            ("open_document", {"path": "other.docx", "discard_unsaved": True}),
        )
        assert _error(refused) == "unsaved_changes"
        assert "export_document" in _payload(refused)["message"]
        assert _ok(discarded)["path"].endswith("other.docx")
        (reopened,) = _calls(root, ("open_document", {"path": "manuscript.docx"}))
        assert _ok(reopened)["restored_unsaved_work"] is False

    def test_reopening_the_same_document(self, tmp_path):
        root = _make_folder(tmp_path)
        _, _, again, read_again, discarded, read_discarded = _calls(
            root,
            ("open_document", {"path": "manuscript.docx"}),
            ("edit_paragraph", {"para_id": PARA_ID, "new_text": NEW_TEXT}),
            ("open_document", {"path": "manuscript.docx"}),
            ("read_paragraph", {"para_id": PARA_ID}),
            ("open_document", {"path": "manuscript.docx", "discard_unsaved": True}),
            ("read_paragraph", {"para_id": PARA_ID}),
        )
        _ok(again)
        assert NEW_TEXT in _payload(read_again)["text"]
        _ok(discarded)
        assert NEW_TEXT not in _payload(read_discarded)["text"]


class TestCopiesOnly:
    @pytest.mark.parametrize("target", ["manuscript.docx", "./manuscript.docx", "notes/../manuscript.docx", "ABSOLUTE"])
    @pytest.mark.parametrize("overwrite", [False, True])
    def test_original_is_never_overwritten(self, tmp_path, target, overwrite):
        root = _make_folder(tmp_path)
        original_bytes = (root / "manuscript.docx").read_bytes()
        path = str(root / "manuscript.docx") if target == "ABSOLUTE" else target
        *_, saved = _calls(
            root,
            ("open_document", {"path": "manuscript.docx"}),
            ("edit_paragraph", {"para_id": PARA_ID, "new_text": NEW_TEXT}),
            ("export_document", {"path": path, "overwrite": overwrite}),
        )
        assert _error(saved) == "original_protected"
        assert (root / "manuscript.docx").read_bytes() == original_bytes

    def test_existing_copy_needs_overwrite_and_stays_updatable(self, tmp_path):
        root = _make_folder(tmp_path)
        (root / "copy.docx").write_bytes(b"old")
        results = _calls(
            root,
            ("open_document", {"path": "manuscript.docx"}),
            ("edit_paragraph", {"para_id": PARA_ID, "new_text": NEW_TEXT}),
            ("export_document", {"path": "copy.docx"}),
            ("export_document", {"path": "copy.docx", "overwrite": True}),
            ("add_comment_reply", {"thread_id": THREAD_ID, "text": REPLY}),
            ("export_document", {"path": "copy.docx", "overwrite": True}),
        )
        assert _error(results[2]) == "overwrite_requires_confirmation"
        for result in results[3:]:
            _ok(result)
        sig = _docx_signature(root / "copy.docx")
        assert any(text == REPLY for _, _, comments in sig["threads"] for _, text, _ in comments)

    def test_app_state_files_never_written(self, tmp_path):
        root = _make_folder(tmp_path)
        original_bytes = (root / "manuscript.docx").read_bytes()
        _calls(
            root,
            ("open_document", {"path": "manuscript.docx"}),
            ("edit_paragraph", {"para_id": PARA_ID, "new_text": NEW_TEXT}),
            ("export_document", {"path": "copy.docx"}),
        )
        assert not (root / ".stet" / "workspace.json").exists()
        assert not (root / ".stet" / "config.json").exists()
        assert sorted(p.name for p in (root / ".stet").iterdir()) == ["mcp"]
        assert (root / "manuscript.docx").read_bytes() == original_bytes


class TestMcpDocumentSession:
    def test_nothing_written_until_a_document_is_opened(self, tmp_path):
        root = _make_folder(tmp_path)
        session = McpDocumentSession.for_folder(root)
        assert session.stet_dir == root.resolve() / ".stet" / "mcp"
        assert session.working_dir == root.resolve() / ".stet" / "mcp" / "working"
        session.persist()
        assert not (root / ".stet").exists()

    def test_open_checkpoint_and_mark_saved(self, tmp_path):
        root = _make_folder(tmp_path)
        session = McpDocumentSession.for_folder(root)
        assert session.open("manuscript.docx")["restored_unsaved_work"] is False
        session.checkpoint("before edit")
        get_tool("edit_paragraph").handler(model=session.document, para_id=PARA_ID, new_text=NEW_TEXT)
        session.sync_working_model()
        assert any(session.working_dir.iterdir())
        session.check_save_target("copy.docx")
        session.mark_saved()
        assert session.unsaved_changes is False
        assert not any(session.working_dir.iterdir())
        assert _checkpoint_count(root) == 1


# --------------------------------------------------------------------------- #
# M3: guidance for external models
# --------------------------------------------------------------------------- #

DASH_DOCX = TEST_DOCX.parent / "dash_family.docx"
DASH_PARA = "7E000002"  # "Follow-up spanned 2018–2024 in all study arms."


class TestGuidance:
    def test_client_receives_the_instructions(self, tmp_path):
        root = _make_folder(tmp_path)

        async def run():
            async with Client(build_server(root)) as client:
                return client.instructions

        assert anyio.run(run) == INSTRUCTIONS

    def test_core_rules_fit_in_the_first_512_characters(self):
        core = INSTRUCTIONS[:INSTRUCTIONS_CORE_LIMIT]
        for phrase in (
            "open_document", "edit_paragraph", "tracked", "export_document", "never overwritten",
            "addresses_thread_id", "add_comment_reply", "[CITATION_n]", "number",
        ):
            assert phrase in core, phrase
        assert len(INSTRUCTIONS) <= INSTRUCTIONS_MAX_LENGTH

    def test_overrides_apply_to_the_mcp_listing_only(self, tmp_path):
        root = _make_folder(tmp_path)

        async def run():
            async with Client(build_server(root)) as client:
                return {t.name: t for t in (await client.list_tools()).tools}

        listed = anyio.run(run)
        assert "open_document" in listed["read_document"].description
        assert "never overwritten" in listed["export_document"].description
        assert "Ask the user" in listed["export_document"].input_schema["properties"]["overwrite"]["description"]
        registry_export = get_tool("export_document")
        assert registry_export.description == "Serialize the open document to a .docx at a path."
        assert "Ask the user" not in registry_export.json_schema()["properties"]["overwrite"]["description"]
        assert get_tool("read_document").description == "Parse a .docx and return a summary (counts, title, author)."

    def test_no_placeholder_text_reaches_the_client(self, tmp_path):
        root = tmp_path / "workspace"
        root.mkdir()
        shutil.copy(DASH_DOCX, root / "dash.docx")

        async def run():
            async with Client(build_server(root)) as client:
                tools = (await client.list_tools()).tools
                results = [
                    await client.call_tool("open_document", {"path": "dash.docx"}),
                    await client.call_tool("read_paragraph", {"para_id": DASH_PARA}),
                    await client.call_tool("edit_paragraph", {
                        "para_id": DASH_PARA, "new_text": "Follow-up spanned 2018–2024 in every study arm.",
                    }),
                    await client.call_tool("read_paragraph", {"para_id": DASH_PARA}),
                ]
                return client.instructions, tools, results

        instructions, tools, results = anyio.run(run)
        texts = [instructions] + [t.description + json.dumps(t.input_schema, ensure_ascii=False) for t in tools]
        texts += [r.content[0].text for r in results]
        assert all("__UNICODE_" not in text for text in texts)
        assert not any(r.is_error for r in results)
        assert "2018–2024" in results[1].content[0].text
        assert "2018–2024 in every study arm" in results[3].content[0].text
