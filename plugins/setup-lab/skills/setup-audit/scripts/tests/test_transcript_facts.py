import contextlib
import datetime as dt
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import transcript_facts as T  # noqa: E402

NOW = dt.datetime.now(dt.timezone.utc)


def ago(days, seconds=0):
    return (NOW - dt.timedelta(days=days) + dt.timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")


class Facts(unittest.TestCase):
    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp(prefix="facts-"))
        self.cfg = os.path.join(self.home, ".claude")
        self.run_dir = os.path.join(self.home, "run")
        self.cwd = os.path.join(self.home, "code", "api")
        for d in (os.path.join(self.cfg, "projects", "-p"), os.path.join(self.run_dir, "preflight"), self.cwd):
            os.makedirs(d)
        self.automated = {}
        self.lines = []
        self.n = 0

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def entry(self, kind, ts, sid="s", **kw):
        self.n += 1
        e = {"type": kind, "uuid": f"u{self.n}", "sessionId": sid, "timestamp": ts, "cwd": self.cwd,
             "isSidechain": False, "version": "2.1.357", "entrypoint": "cli", **kw}
        self.lines.append(e)
        return e

    def say(self, ts, model="claude-opus-5-5", effort="high", sid="s", **kw):
        return self.entry("assistant", ts, sid, effort=effort,
                          message={"id": f"m{self.n}", "model": model, "content": []}, **kw)

    def call(self, ts, name, sid="s", tool="Agent", **kw):
        inp = {"skill": name} if tool == "Skill" else {"subagent_type": name}
        return self.entry("assistant", ts, sid, message={"id": f"m{self.n}", "content": [
            {"type": "tool_use", "id": f"toolu_{self.n}", "name": tool, "input": inp}]}, **kw)

    def typed(self, ts, text="go on", sid="s"):
        return self.entry("user", ts, sid, promptSource="typed", message={"content": text})

    def collect(self, copies=(), model=None):
        def dump(name, rows):
            with open(os.path.join(self.cfg, "projects", "-p", name), "w", encoding="utf-8") as fh:
                fh.writelines(json.dumps(r) + "\n" for r in rows)
        dump("a.jsonl", self.lines)
        if copies:
            dump("b.jsonl", copies)
        with open(os.path.join(self.run_dir, "preflight", "automated-sessions.json"), "w", encoding="utf-8") as fh:
            json.dump(self.automated, fh)
        return T.collect(self.cfg, self.run_dir, ago(60), "2.1.357", ["/work/"], 14, self.home, model)

    # ------------------------------------------------------------- model and effort

    def test_model_is_proposed_only_when_recent_use_agrees(self):
        for i in range(90):
            self.say(ago(40, i), sid=f"old{i % 9}")
        for i in range(10):
            self.say(ago(1, i), "claude-opus-5-6", sid=f"new{i % 2}")
        mix, _, _ = self.collect()
        self.assertEqual(mix["models"]["claude-opus-5-5"]["share"], 0.9)
        self.assertEqual(mix["recent"], {"claude-opus-5-6": {"messages": 10, "share": 1.0}})
        self.assertIsNone(mix["propose"])

    def test_last_sessions_on_another_model_means_ask(self):
        for i in range(95):
            self.say(ago(5, i), sid=f"old{i % 9}")
        self.assertEqual(self.collect()[0]["propose"], "claude-opus-5-5")
        for i in range(5):
            self.say(ago(1, i), "claude-opus-5-6", sid=f"new{i}")
        mix, _, _ = self.collect()
        self.assertEqual(mix["last_sessions"], {"claude-opus-5-6": 5})
        self.assertIsNone(mix["propose"])

    def test_effort_comes_from_the_transcript(self):
        for i in range(10):
            self.say(ago(2, i), effort="high" if i < 8 else "xhigh")
        effort = self.collect()[0]["effort"]
        self.assertEqual((effort["propose"], effort["sessions_with_a_switch"]), ("high", 1))
        for i in range(10):
            self.say(ago(1, i), effort="medium")
        self.assertIsNone(self.collect()[0]["effort"]["propose"])
        self.say(ago(1), "claude-opus-5-6", effort="xhigh")
        effort = self.collect(model="claude-opus-5-6")[0]["effort"]
        self.assertEqual((effort["model"], effort["propose"]), ("claude-opus-5-6", "xhigh"))

    def test_automated_sidechain_old_and_harness_messages_do_not_count(self):
        self.say(ago(1), sid="bot")
        self.automated = {"bot": "entrypoint sdk-cli"}
        self.say(ago(1), isSidechain=True)
        self.say(ago(80))
        self.say(ago(1), cwd="/work/r-1")
        self.assertEqual(self.collect()[0]["models"], {})

    # ------------------------------------------------------------- usage and credit

    def test_copied_transcript_lines_count_once(self):
        self.call(ago(1), "core:pr-reviewer")
        self.call(ago(1), "core:review", tool="Skill")
        self.entry("user", ago(1), message={"content": "<command-name>/core:review</command-name>"})
        _, usage, _ = self.collect(copies=list(self.lines))
        self.assertEqual(sorted((r["kind"], r["name"]) for r in usage),
                         [("agent", "core:pr-reviewer"), ("command", "core:review"), ("skill", "core:review")])

    def credit(self):
        flows = [{"flow": "sk:core:review", "dispatches": [{"agent": "core:pr-reviewer"}]},
                 {"flow": "sk:user:create-checkin", "dispatches": [{"agent": "general-purpose"}]}]
        return T.credit(self.collect()[1], flows)

    def test_credit_needs_a_flow_that_dispatches_the_agent_and_is_near(self):
        self.call(ago(1, 0), "create-checkin", tool="Skill")
        self.call(ago(1, 1), "general-purpose")                 # the flow's own call
        self.call(ago(1, 2), "core:pr-reviewer")                # create-checkin never dispatches this one
        for i in range(T.MAX_TURNS + 1):
            self.typed(ago(1, 3 + i))
        self.call(ago(1, 20), "general-purpose")                # long after: the person's own request
        res = self.credit()
        self.assertEqual(res["flows"]["sk:user:create-checkin"]["general-purpose"]["main"], 1)
        self.assertEqual(res["flows"]["sk:core:review"], {})
        self.assertEqual({k: v["main"] for k, v in res["uncredited"].items()},
                         {"core:pr-reviewer": 1, "general-purpose": 1})

    def test_credit_ignores_built_in_commands_and_uses_attribution(self):
        self.entry("user", ago(1, 0), message={"content": "<command-name>/core:review</command-name>"})
        self.entry("user", ago(1, 1), message={"content": "<command-name>/model</command-name>"})
        self.call(ago(1, 2), "core:pr-reviewer")
        self.call(ago(1, 3), "core:pr-reviewer", sid="other", attributionSkill="review", attributionPlugin="core@acme")
        self.assertEqual(self.credit()["flows"]["sk:core:review"]["core:pr-reviewer"]["main"], 2)

    # ------------------------------------------------------------- AGENTS.md

    def record(self, *paths, version="2.1.357", content="", days=1):
        self.entry("attachment", ago(days), version=version, attachment={"type": "instructions", "files": [
            {"path": p, "type": "Project", "content": content} for p in paths]})

    def behaviour(self):
        return self.collect()[2]["agents_md"]

    def test_agents_md_fallback_is_detected_and_newest_version_decides(self):
        user, home = os.path.join(self.cfg, "CLAUDE.md"), os.path.join(self.home, "AGENTS.md")
        self.assertEqual(self.behaviour()["behaviour"], "unknown")
        with open(home, "w", encoding="utf-8") as fh:
            fh.write("x\n")
        old = NOW.timestamp() - 90 * 86400
        os.utime(home, (old, old))
        self.record(user, version="2.1.99")                     # present, eligible, not loaded
        got = self.behaviour()
        self.assertEqual((got["behaviour"], got["on_installed_version"]), ("not-loaded", False))
        self.record(user, home)
        got = self.behaviour()
        self.assertEqual((got["behaviour"], got["evidence_version"], got["on_installed_version"]),
                         ("fallback", "2.1.357", True))

    def test_agents_md_next_to_claude_md_is_import_or_always(self):
        pair = (os.path.join(self.cwd, "CLAUDE.md"), os.path.join(self.cwd, "AGENTS.md"))
        self.record(*pair, content="@AGENTS.md\n")
        self.assertEqual(self.behaviour()["behaviour"], "unknown")
        self.record(*pair)
        self.assertEqual(self.behaviour()["behaviour"], "always")

    def test_cli_writes_files_without_text(self):
        self.typed(ago(1), "my zebra prompt")
        self.record(os.path.join(self.home, "AGENTS.md"), content="zebra rule")
        self.collect()
        flows = os.path.join(self.run_dir, "preflight", "flows.json")
        with open(flows, "w", encoding="utf-8") as fh:
            fh.write("[]")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(T.main(["collect", "--cfg", self.cfg, "--run", self.run_dir, "--cutoff", ago(60),
                                     "--claude-version", "2.1.357", "--home", self.home]), 0)
            self.assertEqual(T.main(["credit", "--run", self.run_dir]), 0)
        text = out.getvalue()
        for rel in ("preflight/model-mix.json", "preflight/loaded-instructions.json", "preflight/flow-credit.json",
                    "inventory/usage-events.jsonl"):
            with open(os.path.join(self.run_dir, rel), encoding="utf-8") as fh:
                text += fh.read()
        self.assertNotIn("zebra", text)


if __name__ == "__main__":
    unittest.main()
