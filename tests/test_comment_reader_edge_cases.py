"""Regression tests for the comment-reader issues in docs/comment_reading_issues.md.

Three reader bugs found while checking Stet's comment model against the browser
review export:

1. A multi-paragraph comment was indexed by its LAST paraId only, so aux-file
   entries that key on an earlier paragraph missed — and `commentsExtended.xml`
   then fell back to file position, which can land a resolved flag / reply on the
   wrong comment. paraIds are also now matched case-insensitively.
2. UTC timestamps (`commentsExtensible.xml`) were read with the wrong key (and a
   missing `NS_W16` namespace that raised a swallowed NameError), so
   `Comment.date_utc` was never populated. They key on `w16cex:durableId`.
3. Comment ranges inside footnotes/endnotes were ignored, leaving the comment
   with no anchor.

The committed fixture ``comment_edge_cases.docx`` is built to exercise all three
(see tests/test_support.py for how it is constructed):
- comment 10 ("Reviewer A"): body-anchored, unresolved;
- comment 11 ("Reviewer B"): multi-paragraph body, resolved, aux files key on its
  FIRST paraId (lowercase), and its `commentsExtended` entry is placed before
  A's so the removed positional fallback would have misassigned it;
- comment 12 ("Reviewer C"): anchored inside a footnote.
"""

from datetime import timezone

import pytest

from src.document_model import parse_docx
from tests.test_support import COMMENT_EDGE_CASES_DOCX, DUMMY_DOCX, require_synthetic_file


@pytest.fixture(scope="module")
def model():
    return parse_docx(require_synthetic_file(COMMENT_EDGE_CASES_DOCX))


# --------------------------------------------------------------------------- #
# Issue 1: every comment paragraph paraId is indexed (not just the last),
# matched case-insensitively, and the positional fallback is gone.
# --------------------------------------------------------------------------- #

class TestMultiParagraphCommentMatching:
    def test_resolved_flag_follows_the_first_paraid(self, model):
        # Comment 11's done="1" entry keys on its FIRST paraId ("7bbbbbbb").
        # Under the old last-paraId-only map this missed and the positional
        # fallback set the flag on comment 10 instead.
        assert model.comments.get_comment("11").is_resolved is True
        assert model.comments.get_comment("10").is_resolved is False
        assert model.comments.get_comment("12").is_resolved is False

    def test_last_paraid_still_stored_as_comment_para_id(self, model):
        # Stet keeps writing a single Comment.para_id (the last paragraph's).
        assert model.comments.get_comment("11").para_id == "7CCCCCCC"

    def test_paraid_match_is_case_insensitive(self, model):
        # The commentsExtended entry used lowercase "7bbbbbbb" while comments.xml
        # uses uppercase "7BBBBBBB"; the match must still succeed.
        assert model.comments.get_comment("11").is_resolved is True

    def test_unmatched_entry_is_skipped_not_guessed(self, model):
        # Every resolved flag lands on exactly the intended comment — no comment
        # is resolved by accident of file order.
        resolved = {c.comment_id for c in model.comments.comments.values() if c.is_resolved}
        assert resolved == {"11"}


# --------------------------------------------------------------------------- #
# Issue 2: date_utc populated by joining w16cex:durableId -> commentsIds.
# --------------------------------------------------------------------------- #

class TestUtcTimestamps:
    def test_date_utc_populated_via_durable_id(self, model):
        c = model.comments.get_comment("11")
        assert c.durable_id == "7D000011"
        assert c.date_utc is not None
        utc = c.date_utc.astimezone(timezone.utc)
        assert (utc.year, utc.month, utc.day, utc.hour, utc.minute) == (2026, 2, 2, 10, 0)

    def test_date_utc_populated_on_a_plain_existing_document(self):
        # dummy.docx (authored by Word) also carries commentsExtensible entries;
        # before the fix these raised a swallowed NameError and never populated.
        m = parse_docx(require_synthetic_file(DUMMY_DOCX))
        populated = [c for c in m.comments.comments.values() if c.date_utc is not None]
        assert populated, "expected date_utc to be filled from commentsExtensible.xml"


# --------------------------------------------------------------------------- #
# Issue 3: comments anchored in a footnote map to the body reference mark.
# --------------------------------------------------------------------------- #

class TestFootnoteAnchors:
    def test_footnote_comment_anchored_at_reference(self, model):
        anchor = model.comments.get_comment("12").anchor
        assert anchor is not None, "footnote-anchored comment lost its anchor"
        # The footnote reference sits right after "Sentence with a footnote".
        assert anchor.para_id == "7A00000F"
        assert anchor.start_offset == len("Sentence with a footnote")

    def test_body_anchored_comments_unaffected(self, model):
        a10 = model.comments.get_comment("10").anchor
        a11 = model.comments.get_comment("11").anchor
        assert a10 is not None and a10.para_id == "7A00000A"
        assert a11 is not None and a11.para_id == "7A00000B"

    def test_all_root_comments_have_anchors(self, model):
        for thread in model.comments.threads.values():
            assert thread.root.anchor is not None, f"thread {thread.thread_id} root unanchored"
