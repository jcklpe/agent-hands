"""Tests for in-place Slides write commands (set-notes, replace-text, replace-image); no network."""
import contextlib
import copy
import io
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import write

FIXTURE = json.loads((ROOT / "tests" / "fixtures" / "presentation.json").read_text())


def sample_png_bytes(width=12, height=8):
    sig = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return sig + struct.pack(">I", len(ihdr)) + b"IHDR" + ihdr + b"\x00\x00\x00\x00"


class FakeServer:
    def __init__(self, fail_batch_403=False, bump_revision_before_execute=False):
        self.pres = copy.deepcopy(FIXTURE)
        self.pres["revisionId"] = "rev-1"
        self.pres["slides"][1].setdefault("slideProperties", {})["notesPage"] = {
            "notesProperties": {"speakerNotesObjectId": "n2"},
            "pageElements": [{"objectId": "n2", "shape": {"text": {"textElements": [{"textRun": {"content": "\n"}}]}}}],
        }
        self.calls = []
        self.trashed = []
        self.fail_batch_403 = fail_batch_403
        self.bump_revision_before_execute = bump_revision_before_execute
        self.get_count = 0

    def api_json(self, method, url, token, body=None):
        self.calls.append((method, url, body))
        if method == "GET" and url.startswith(write.SLIDES_API):
            self.get_count += 1
            if self.bump_revision_before_execute and self.get_count == 2:
                self.pres["revisionId"] = "rev-concurrent"
            return copy.deepcopy(self.pres)
        if method == "POST" and url.endswith(":batchUpdate"):
            if self.fail_batch_403:
                raise RuntimeError("Google API returned HTTP 403: ACCESS_TOKEN_SCOPE_INSUFFICIENT")
            self.pres["revisionId"] = "rev-2"
            return {"presentationId": "synthetic-deck", "replies": [{"replaceAllText": {"occurrencesChanged": 1}}]}
        if method == "GET" and url.startswith(write.DRIVE_API + "/priv-folder"):
            return {
                "id": "priv-folder",
                "mimeType": "application/vnd.google-apps.folder",
                "trashed": False,
                "ownedByMe": True,
                "capabilities": {"canAddChildren": True},
                "permissions": [{"type": "user", "role": "owner", "deleted": False}],
            }
        if method == "GET" and url.startswith(write.DOCS_API + "/temp-doc-1"):
            return {
                "documentId": "temp-doc-1",
                "inlineObjects": {
                    "kix.1": {
                        "inlineObjectProperties": {
                            "embeddedObject": {
                                "imageProperties": {"contentUri": "https://lh3.googleusercontent.com/fake-uri"}
                            }
                        }
                    }
                },
            }
        if method == "PATCH" and url.startswith(write.DRIVE_API + "/temp-doc-1"):
            self.trashed.append((url, body))
            return {"id": "temp-doc-1", "trashed": True}
        raise AssertionError(f"Unexpected call: {method} {url}")


def run_cli(server, args, env_extra=None):
    out, err = io.StringIO(), io.StringIO()
    env = {"GOOGLE_ACCESS_TOKEN": "tok-test", "GOOGLE_SLIDES_ALIAS": "open-austin"}
    if env_extra:
        env.update(env_extra)
    with mock.patch.dict(write.os.environ, env, clear=False):
        with mock.patch.object(write, "api_json", side_effect=server.api_json):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = write.main(args)
    return code, out.getvalue(), err.getvalue()


class SlidesWriteTests(unittest.TestCase):
    def test_set_notes_preview_never_mutates_and_execute_builds_nested_bullets(self):
        srv = FakeServer()
        notes = "Quick cues\n- Parent point\n  - Nested cue\n- Second point"
        code, out, err = run_cli(srv, ["set-notes", "--presentation-id", "synthetic-deck", "--slide", "1", "--text", notes])
        self.assertEqual(code, 0, err)
        self.assertIn("DRY RUN", out)
        self.assertIn("Preview SHA-256:", out)
        self.assertEqual(len([c for c in srv.calls if c[0] == "POST"]), 0)

        code, out, err = run_cli(srv, ["set-notes", "--presentation-id", "synthetic-deck", "--slide", "1", "--text", notes, "--execute"])
        self.assertEqual(code, 0, err)
        posts = [c for c in srv.calls if c[0] == "POST"]
        self.assertEqual(len(posts), 1)
        payload = posts[0][2]
        self.assertEqual(payload["writeControl"], {"requiredRevisionId": "rev-1"})
        reqs = payload["requests"]
        self.assertEqual(reqs[0]["deleteText"], {"objectId": "n1", "textRange": {"type": "ALL"}})
        self.assertEqual(reqs[1]["insertText"]["text"], "Quick cues\nParent point\n\tNested cue\nSecond point")
        self.assertEqual(reqs[2], {"deleteParagraphBullets": {"objectId": "n1", "textRange": {"type": "ALL"}}})
        self.assertEqual(reqs[3]["createParagraphBullets"]["textRange"], {"type": "FIXED_RANGE", "startIndex": 11, "endIndex": 48})

    def test_set_notes_on_empty_shape_skips_delete_text_and_handles_revision_mismatch(self):
        srv = FakeServer(bump_revision_before_execute=True)
        code, out, err = run_cli(srv, ["set-notes", "--presentation-id", "synthetic-deck", "--slide", "2", "--text", "- Only cue", "--execute"])
        self.assertEqual(code, 1)
        self.assertIn("revision mismatch", err)

        srv2 = FakeServer()
        code, out, err = run_cli(srv2, ["set-notes", "--presentation-id", "synthetic-deck", "--slide", "2", "--text", "- Only cue", "--execute"])
        self.assertEqual(code, 0, err)
        reqs = [c for c in srv2.calls if c[0] == "POST"][0][2]["requests"]
        self.assertFalse(any("deleteText" in r for r in reqs))
        self.assertEqual(reqs[0]["insertText"]["objectId"], "n2")

    def test_403_surfaces_slides_write_scope_hint(self):
        srv = FakeServer(fail_batch_403=True)
        code, _, err = run_cli(srv, ["set-notes", "--presentation-id", "synthetic-deck", "--slide", "1", "--text", "- Cue", "--execute"])
        self.assertEqual(code, 1)
        self.assertIn("setup-google-services/scripts/authorize auth open-austin --slides-write", err)

    def test_replace_text_unique_guard_and_shape_bullets(self):
        srv = FakeServer()
        code, _, err = run_cli(srv, ["replace-text", "--presentation-id", "synthetic-deck", "--old", "missing string", "--new", "X"])
        self.assertEqual(code, 1)
        self.assertIn("was not found", err)

        code, out, err = run_cli(srv, ["replace-text", "--presentation-id", "synthetic-deck", "--slide", "1", "--old", "Welcome", "--new", "Austin Sync", "--execute"])
        self.assertEqual(code, 0, err)
        req = [c for c in srv.calls if c[0] == "POST"][0][2]["requests"][0]["replaceAllText"]
        self.assertEqual(req["pageObjectIds"], ["s1"])
        self.assertEqual(req["containsText"]["text"], "Welcome")

        srv_shape = FakeServer()
        code, out, err = run_cli(
            srv_shape,
            ["replace-text", "--presentation-id", "synthetic-deck", "--object-id", "body", "--new", "- Top\n  - Sub", "--bullets", "--execute"],
        )
        self.assertEqual(code, 0, err)
        reqs = [c for c in srv_shape.calls if c[0] == "POST"][0][2]["requests"]
        self.assertEqual(reqs[1]["insertText"]["text"], "Top\n\tSub")
        self.assertEqual(reqs[3]["createParagraphBullets"]["objectId"], "body")

    def test_replace_image_stages_carrier_requires_expect_and_cleans_up(self):
        srv = FakeServer()
        with tempfile.TemporaryDirectory() as td:
            img_path = Path(td) / "chart.png"
            img_path.write_bytes(sample_png_bytes(40, 20))
            code, out, err = run_cli(
                srv,
                ["replace-image", "--presentation-id", "synthetic-deck", "--object-id", "image", "--image-file", str(img_path), "--temporary-folder", "priv-folder"],
                env_extra={"GOOGLE_SLIDES_IMAGE_IMPORT_ENABLED": "true"},
            )
            self.assertEqual(code, 0, err)
            preview_hash = next(line.split(": ", 1)[1] for line in out.splitlines() if line.startswith("Preview SHA-256: "))

            # Missing --expect fails cleanly
            code, _, err = run_cli(
                srv,
                ["replace-image", "--presentation-id", "synthetic-deck", "--object-id", "image", "--image-file", str(img_path), "--temporary-folder", "priv-folder", "--execute"],
                env_extra={"GOOGLE_SLIDES_IMAGE_IMPORT_ENABLED": "true"},
            )
            self.assertEqual(code, 1)
            self.assertIn("requires --expect PREVIEW_SHA256", err)

            # Execute with mocked carrier upload verifies replaceImage + trash cleanup
            with mock.patch.object(write, "stage_image_via_carrier_doc", return_value="temp-doc-1"):
                code, out, err = run_cli(
                    srv,
                    ["replace-image", "--presentation-id", "synthetic-deck", "--object-id", "image", "--image-file", str(img_path), "--temporary-folder", "priv-folder", "--expect", preview_hash, "--execute"],
                    env_extra={"GOOGLE_SLIDES_IMAGE_IMPORT_ENABLED": "true"},
                )
            self.assertEqual(code, 0, err)
            self.assertIn("Replaced image image on slide 1 in place", out)
            batch_req = [c for c in srv.calls if c[0] == "POST"][0][2]["requests"][0]["replaceImage"]
            self.assertEqual(batch_req["url"], "https://lh3.googleusercontent.com/fake-uri")
            self.assertEqual(batch_req["imageReplaceMethod"], "CENTER_INSIDE")
            self.assertEqual(len(srv.trashed), 1)
            self.assertEqual(srv.trashed[0][1], {"trashed": True})


if __name__ == "__main__":
    unittest.main()
