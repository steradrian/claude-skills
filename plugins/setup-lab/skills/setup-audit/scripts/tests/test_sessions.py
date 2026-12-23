import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import sessions as S  # noqa: E402

KEPT, NOT_TYPED = set(S.KEPT_DEFAULT), set(S.NOT_TYPED_DEFAULT)
LONG = "Implement the hero section from the attached Figma frame, pixel exact please."
CMD = "<command-message>fe-kit:review</command-message>\n<command-name>/fe-kit:review</command-name>"


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def user(text, source="typed", sid="s", ts="2026-12-20T10:00:00Z", **kw):
    e = {"type": "user", "sessionId": sid, "timestamp": ts, "cwd": "/r", "entrypoint": kw.pop("entrypoint", "cli"),
         "isSidechain": False, "message": {"role": "user", "content": text}}
    if source is not None:
        e["promptSource"] = source
    e.update(kw)
    return e


def rows_for(first_messages, **kw):
    rows = [S.session_row([user(t, sid=f"s{i}", **kw)], KEPT) for i, t in enumerate(first_messages)]
    auto = S.classify(rows, KEPT, NOT_TYPED)
    return rows, auto


class Normalise(unittest.TestCase):
    def test_command_tag_is_compared_as_slash_name(self):
        self.assertEqual(S.normalise(CMD), "/fe-kit:review")
        self.assertTrue(S.is_bare_command(S.normalise(CMD)))
        with_args = CMD + "\n<command-args>src/app.tsx</command-args>"
        self.assertEqual(S.normalise(with_args), "/fe-kit:review src/app.tsx")
        self.assertFalse(S.is_bare_command(S.normalise(with_args)))

    def test_block_list_content_is_text_blocks_joined(self):
        content = [{"type": "text", "text": "a"}, {"type": "image", "source": {}}, {"type": "text", "text": "b"}]
        self.assertEqual(S.message_text(content), "a\nb")


class Automated(unittest.TestCase):
    def test_typed_retries_are_never_automated(self):
        rows, auto = rows_for([LONG] * 4)
        self.assertEqual(auto, {})
        self.assertTrue(all(r["automated"] is False for r in rows))

    def test_slash_command_sessions_are_human(self):
        rows, auto = rows_for([CMD] * 3, source=None)
        self.assertEqual(auto, {})
        rows, auto = rows_for([CMD] * 3)
        self.assertEqual(auto, {})

    def test_repeated_long_prompt_without_prompt_source_is_automated(self):
        rows, auto = rows_for([LONG] * 3, source=None)
        self.assertEqual(len(auto), 3)
        rows, auto = rows_for([LONG] * 2, source=None)
        self.assertEqual(auto, {})
        rows, auto = rows_for(["continue"] * 5, source=None)
        self.assertEqual(auto, {})

    def test_sdk_entrypoint_and_known_non_typed_values(self):
        rows, auto = rows_for(["x"], entrypoint="sdk-cli")
        self.assertEqual(list(auto.values()), ["entrypoint sdk-cli"])
        rows, auto = rows_for(["x"], source="scheduled")
        self.assertEqual(list(auto.values()), ["promptSource scheduled"])

    def test_unknown_prompt_source_is_pending_not_excluded(self):
        rows, auto = rows_for(["make the banner bigger"], source="dictation")
        self.assertEqual(auto, {})
        self.assertEqual(rows[0]["automated"], "pending")
        rows = [S.session_row([user("make the banner bigger", source="dictation")], KEPT | {"dictation"})]
        S.classify(rows, KEPT | {"dictation"}, NOT_TYPED)
        self.assertIs(rows[0]["automated"], False)


class EndToEnd(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="sessions-")
        self.cfg = os.path.join(self.root, "cfg")
        os.makedirs(os.path.join(self.cfg, "projects", "-r"))

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def session(self, sid, entries):
        with open(os.path.join(self.cfg, "projects", "-r", f"{sid}.jsonl"), "w") as fh:
            fh.write(json.dumps({"type": "summary", "summary": "x"}) + "\n")
            for e in entries:
                fh.write(json.dumps(e) + "\n")

    def test_window_files_and_no_text_stored(self):
        self.session("old", [user("old prompt", sid="old", ts="2026-10-01T00:00:00Z")])
        self.session("new", [user("old prompt", sid="new", ts="2026-12-01T00:00:00Z")])
        self.session("dict", [user("bigger banner", source="dictation", sid="dict")])
        run = os.path.join(self.root, "run")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            S.main(["--cfg", self.cfg, "--run", run, "--cutoff", "2026-11-20T00:00:00Z"])
        # N19: stdout holds only the two tools.txt lines; the summary goes to stderr.
        self.assertEqual([ln.split(":")[0] for ln in out.getvalue().splitlines()], ["entrypoints", "prompt_sources"])
        self.assertIn("sessions: 2", err.getvalue())
        rows = [json.loads(x) for x in read(os.path.join(run, "preflight", "sessions.jsonl")).splitlines()]
        self.assertEqual(sorted(r["session_id"] for r in rows), ["dict", "new"])
        raw = read(os.path.join(run, "preflight", "sessions.jsonl"))
        self.assertNotIn("old prompt", raw)
        pending = json.loads(read(os.path.join(run, "preflight", "prompt-sources-pending.json")))
        self.assertEqual(pending["dictation"]["sessions"], 1)


if __name__ == "__main__":
    unittest.main()
