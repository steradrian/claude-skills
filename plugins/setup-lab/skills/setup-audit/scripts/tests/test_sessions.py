import contextlib
import io
import json
import os
import shutil
import subprocess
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

    def test_desktop_app_prompts_are_the_person(self):
        """The desktop app runs through the SDK: promptSource is sdk, origin.kind says who wrote it."""
        app = {"source": "sdk", "entrypoint": "claude-desktop"}
        rows, auto = rows_for([LONG] * 4, origin={"kind": "human"}, **app)
        self.assertEqual(auto, {})
        self.assertTrue(all(r["automated"] is False and r["first_typed_sha256"] for r in rows))
        rows, auto = rows_for(["x"], origin={"kind": "task-notification"}, **app)
        self.assertEqual(list(auto.values()), ["promptSource sdk"])
        rows, auto = rows_for(["x"], **app)
        self.assertEqual((rows[0]["automated"], rows[0]["first_user_prompt_source"]), ("pending", "claude-desktop:sdk"))
        kept = KEPT | {"claude-desktop:sdk"}
        rows = [S.session_row([user("x", **app)], kept)]
        S.classify(rows, kept, NOT_TYPED)
        self.assertIs(rows[0]["automated"], False)

    def test_a_script_stays_automated(self):
        for ep in ("sdk-cli", "sdk-py"):
            rows, auto = rows_for(["x"], source="sdk", entrypoint=ep, origin={"kind": "human"})
            self.assertEqual(list(auto.values()), [f"entrypoint {ep}"])

    def test_unknown_prompt_source_is_pending_not_excluded(self):
        rows, auto = rows_for(["make the banner bigger"], source="dictation")
        self.assertEqual(auto, {})
        self.assertEqual(rows[0]["automated"], "pending")
        rows = [S.session_row([user("make the banner bigger", source="dictation")], KEPT | {"dictation"})]
        S.classify(rows, KEPT | {"dictation"}, NOT_TYPED)
        self.assertIs(rows[0]["automated"], False)


def git(*args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@localhost", *args], check=True, capture_output=True)


class Repos(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="repos-"))
        self.cfg = os.path.join(self.root, "cfg")
        self.ws = os.path.join(self.root, "workspace")
        for name in ("api", "web"):
            git("init", "-q", os.path.join(self.ws, name))
        os.makedirs(os.path.join(self.cfg, "projects", "-p", "w2", "subagents"))

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def session(self, sid, cwd, touched=(), sub=()):
        def tool(p):
            return {"type": "assistant", "sessionId": sid, "cwd": cwd, "timestamp": "2026-12-20T10:00:01Z",
                    "message": {"content": [{"type": "tool_use", "name": "Edit", "input": {"file_path": p}}]}}
        base = os.path.join(self.cfg, "projects", "-p", sid)
        with open(base + ".jsonl", "w", encoding="utf-8") as fh:
            for e in [user("do it", sid=sid, cwd=cwd)] + [tool(p) for p in touched]:
                fh.write(json.dumps(e) + "\n")
        if sub:
            with open(os.path.join(base, "subagents", "a.jsonl"), "w", encoding="utf-8") as fh:
                fh.writelines(json.dumps(tool(p)) + "\n" for p in sub)

    def test_workspace_sessions_count_for_the_repo_they_worked_in(self):
        api, web = os.path.join(self.ws, "api"), os.path.join(self.ws, "web")
        self.session("w1", self.ws, [os.path.join(api, "a.py"), os.path.join(api, "b.py"), os.path.join(web, "c.ts")])
        self.session("w2", self.ws, sub=[os.path.join(web, "src", "new", "c.ts")])
        self.session("w3", self.ws)
        self.session("d1", api)
        rows, _, _ = S.build(self.cfg, "2026-11-20T00:00:00Z", KEPT, NOT_TYPED)
        self.assertEqual({r["session_id"]: (r["repo"], r["repo_via"]) for r in rows},
                         {"w1": (api, "workspace"), "w2": (web, "workspace"), "w3": (None, None), "d1": (api, "cwd")})
        got = S.repo_candidates(self.cfg, rows, [])
        self.assertEqual([(x["path"], x["sessions"], x["from_workspace"]) for x in got["repos"]],
                         [(api, 2, 1), (web, 1, 1)])
        self.assertEqual(got["no_repo"], [{"cwd": self.ws, "sessions": 1}])

    def test_worktree_and_deleted_directory_count_as_the_main_repo(self):
        api = os.path.join(self.ws, "api")
        git("-C", api, "commit", "-q", "--allow-empty", "-m", "x")
        tree = os.path.join(self.root, "api-fix")
        git("-C", api, "worktree", "add", "-q", tree)
        self.assertEqual(S.repo_root(tree), api)
        self.assertEqual(S.repo_root(os.path.join(api, "gone", "deeper")), api)

    def test_github_marketplace_with_a_local_clone(self):
        clone, own = os.path.join(self.ws, "web"), os.path.join(self.cfg, "plugins", "marketplaces", "acme")
        git("init", "-q", own)
        for repo in (clone, own):
            os.makedirs(os.path.join(repo, ".claude-plugin"))
            with open(os.path.join(repo, ".claude-plugin", "marketplace.json"), "w") as fh:
                fh.write("{}")
            git("-C", repo, "remote", "add", "origin", "https://user:pw@github.com/Acme/skills.git")
        with open(os.path.join(self.cfg, "plugins", "known_marketplaces.json"), "w") as fh:
            json.dump({"acme": {"source": {"source": "github", "repo": "acme/skills"}},
                       "other": {"source": {"source": "github", "repo": "else/where"}}}, fh)
        got = S.repo_candidates(self.cfg, [], S.children(self.ws) + [own])
        self.assertEqual(got["marketplace_clones"], [{"marketplace": "acme", "path": clone}])
        self.assertNotIn("pw", json.dumps(got))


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
            S.main(["--cfg", self.cfg, "--run", run, "--cutoff", "2026-11-20T00:00:00Z",
                    "--home", self.root])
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
