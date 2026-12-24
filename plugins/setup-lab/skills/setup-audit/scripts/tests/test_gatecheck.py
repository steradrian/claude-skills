import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.dirname(HERE)
SKILL = os.path.dirname(SCRIPTS)
sys.path.insert(0, SCRIPTS)
import feasibility as F  # noqa: E402
import gatecheck as G  # noqa: E402


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def load(path):
    return json.loads(read(path))


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


class Fixture:
    """A RUN that passes G0 and G1, with one repo holding project-level setup."""

    def __init__(self):
        self.root = tempfile.mkdtemp(prefix="gatecheck-")
        self.home = os.path.join(self.root, "home")
        os.makedirs(self.home, exist_ok=True)
        self._old_home = os.environ.get("HOME")
        os.environ["HOME"] = self.home  # the fixture's ~, so the real home's files never count
        self.lab = os.path.join(self.root, "lab")
        self.run = os.path.join(self.lab, "runs", "2026-12-23-audit")
        self.repo = os.path.join(self.root, "code", "billing-api")
        r = self.repo
        write(os.path.join(r, "CLAUDE.md"), "# repo\n")
        write(os.path.join(r, "services", "api", "CLAUDE.md"), "# nested\n")
        write(os.path.join(r, ".claude", "skills", "review-pr", "SKILL.md"), "---\nname: review-pr\n---\n")
        write(os.path.join(r, ".claude", "skills", "db-migrate", "SKILL.md"), "---\nname: db-migrate\n---\n")
        write(os.path.join(r, ".claude", "settings.json"), json.dumps({
            "permissions": {"allow": ["Bash(uv run pytest:*)"]},
            "hooks": {"PostToolUse": [{"matcher": "Edit", "hooks": [{"type": "command", "command": "ruff"}]}]}}))
        write(os.path.join(r, ".mcp.json"), json.dumps({"mcpServers": {"pg": {"command": "x", "env": {"K": "s"}}}}))
        self.instr = [os.path.join(r, "CLAUDE.md"), os.path.join(r, "services", "api", "CLAUDE.md")]
        self.skills = [os.path.join(r, ".claude", "skills", n, "SKILL.md") for n in ("db-migrate", "review-pr")]
        self.settings = os.path.join(r, ".claude", "settings.json")
        self.mcp = os.path.join(r, ".mcp.json")
        self.claude_json = os.path.join(self.root, "home", ".claude.json")
        write(self.claude_json, json.dumps({"mcpServers": {}}))
        git(["init", "-q", r])
        self.build()

    def p(self, *parts):
        return os.path.join(self.run, *parts)

    def build(self):
        os.makedirs(self.p("harness"), exist_ok=True)
        shutil.copy(os.path.join(SCRIPTS, "gatecheck.py"), self.p("harness", "gatecheck.py"))
        prereg = read(os.path.join(SKILL, "templates", "preregistration.yaml"))
        prereg = prereg.replace("min_free_disk_gb: 20", "min_free_disk_gb: 0")
        write(self.p("preregistration.yaml"), prereg)
        write(self.p("log.md"), "")
        self.config_text = f'''version: 1
confirmed: true
paths:
  os: macos
  config_dir: "{self.root}/home/.claude"
  claude_json: "{self.claude_json}"
  lab: "{self.lab}"
  cache: "{self.root}/cache"
instructions:
  shared_files: {{}}
plugin_sources: {{}}
repos:
  r1:
    path: "{self.repo}"
    stack: python-uv
    build_cache: "uv sync --frozen"
    restore: "uv sync --frozen --offline"
    detected_from: "uv.lock"
    checks:
      test: "uv run pytest -q"
budget:
  ceiling_usd: 200
api_key:
  source: deferred
  ref: null
  org: null
  org_approved: null
flows:
  fidelity: [sk:proj-r1:review-pr]
downloads:
  dependencies: false
  playwright_browsers: false
'''
        write(self.p("audit-config.yaml"), self.config_text)
        state = load(os.path.join(SKILL, "templates", "state.json"))
        state["env"].update({"main_model": "claude-sonnet-5-6", "effort": "medium", "effort_source": "cli-default",
                             "cleanup_period_days": 14, "transcript_window_days": 14,
                             "window_start": "2026-12-09T00:00:00Z"})
        state["config_hash"] = sha(self.p("audit-config.yaml"))
        state["scope"].update({"include": ["sk:proj-r1:review-pr"], "exclude": [], "plugin_source": "installed"})
        state["gates"]["G0"]["approval"] = "Yes, that scope. Test review-pr."
        state["approvals"] = [{"topic": "retention", "words": "No thanks.", "at": "2026-12-23T10:00:00Z"}]
        self.state = state
        self.save_state()
        write(self.p("preflight", "sessions.jsonl"), json.dumps({"session_id": "s1", "automated": False}) + "\n")
        write(self.p("preflight", "secret-scan.json"), json.dumps(
            {"sources": {"transcripts": 3, "history": 1, "instruction-files": 2}, "files_scanned": 6,
             "findings": {}, "personal_data": {}, "locations": [], "rotate": [], "check": [],
             "instruction_files_read": True}))
        write(self.p("preflight", "automated-sessions.json"), "{}")
        self.agents_md("fallback")
        write(self.p("preflight", "model-mix.json"), json.dumps({"claude-sonnet-5-6": 0.78}))
        shape = {k: 0 for k in G.SHAPE_KEYS}
        shape.update({"os": "macos", "claude_version": "x", "main_model": "claude-sonnet-5-6", "effort": "medium",
                      "always_on_tokens": None})
        write(self.p("preflight", "setup-shape.json"), json.dumps(shape))
        self.pf = {"r1": {"instructions": [{"path": x, "tracked": True} for x in self.instr],
                          "skills": [{"path": x, "tracked": True} for x in self.skills],
                          "agents": [], "commands": [],
                          "settings": [{"path": self.settings, "tracked": True}],
                          "mcp": [{"path": self.mcp, "tracked": True}]}}
        write(self.p("preflight", "project-files.json"), json.dumps(self.pf))
        self.write_instruction_files()
        write(self.p("preflight", "flows.json"), json.dumps([
            {"flow": "sk:proj-r1:review-pr", "source": "project:r1", "type": "review", "status": "found",
             "in_scope": True},
            {"type": "design", "flow": None, "status": "not found", "reason": "none", "searched": ["user"]},
            {"type": "fix", "flow": None, "status": "not found", "reason": "none", "searched": ["user"]}]))
        write(self.p("preflight", "tools.txt"), "lab_git_toplevel: none\nbare: yes\njq: /usr/bin/jq\n"
              "git: /usr/bin/git\npython3: 3.12\nmined_reader: available\napi_key: deferred\n"
              "free_disk_gb: 100\nlargest_checkout_gb: 0\ngitleaks: missing\n")
        self.backup()
        write(self.p("backup", "src-none.txt"), "none\n")
        # P1
        items = [{"id": f"doc:proj-r1-{i}", "kind": "doc", "source": "project:r1", "path": x, "sha256": "h",
                  "always_on_tokens": 3, "on_invoke_tokens": 0} for i, x in enumerate(self.instr)]
        items += [{"id": f"sk:proj-r1:{n}", "kind": "skill", "source": "project:r1", "path": x, "sha256": "h",
                   "always_on_tokens": 5, "on_invoke_tokens": 9}
                  for n, x in zip(("db-migrate", "review-pr"), self.skills)]
        items += [{"id": "hk:proj-r1:PostToolUse:ruff", "kind": "hook", "source": "project:r1",
                   "path": self.settings, "sha256": "h", "always_on_tokens": 0, "on_invoke_tokens": 0},
                  {"id": "perm:proj-r1:allow:Bash(uv run pytest:*)", "kind": "permission", "source": "project:r1",
                   "path": None, "sha256": "h", "always_on_tokens": 0, "on_invoke_tokens": 0},
                  {"id": "mcp:proj-r1:pg", "kind": "mcp", "source": "project:r1", "path": None, "sha256": "h",
                   "always_on_tokens": 0, "on_invoke_tokens": 0}]
        write(self.p("inventory", "items.jsonl"), "".join(json.dumps(i) + "\n" for i in items))
        write(self.p("inventory", "reconcile.txt"), "skills 2 2\nunexplained: 0\n")
        write(self.p("inventory", "usage.json"), "{}")
        write(self.p("inventory", "usage-events.jsonl"), "".join(json.dumps(
            {"kind": "skill", "name": "review-pr", "sidechain": False, "session": f"s{i}", "cwd": self.repo,
             "ts": "x"}) + "\n" for i in range(4)))
        write(self.p("inventory", "usage-spotcheck.md"), "- a confirmed\n- b confirmed\n- c confirmed\n")
        write(self.p("inventory", "collisions.md"), "none\n")
        self.refresh_feasibility(record_mode=True)

    def agents_md(self, behaviour):
        write(self.p("preflight", "loaded-instructions.json"), json.dumps(
            {"installed_version": "2.1.357", "files": [],
             "agents_md": {"behaviour": behaviour, "evidence_version": "2.1.357", "records": {},
                           "on_installed_version": True}}))

    def refresh_feasibility(self, record_mode=False):
        res = F.check(self.run)
        write(self.p("inventory", "feasibility.json"), json.dumps(res))
        if record_mode or (self.state.get("mode") or {}).get("verdict") != res["verdict"]:
            self.state["mode"] = {"name": "triage-only", "items": [], "flows": [], "verdict": res["verdict"]}
            if not any(a.get("topic") == "mode" for a in self.state["approvals"]):
                self.state["approvals"].append({"topic": "mode", "words": "Triage only, please.",
                                                "at": "2026-12-23T11:00:00Z"})
            self.save_state()
        return res

    def write_instruction_files(self):
        import instruction_files
        roots = [x["path"] for x in self.pf["r1"]["instructions"]] + [x["path"] for x in self.pf.get("parents", [])]
        data = instruction_files.walk(roots, os.path.realpath(os.path.expanduser("~")))
        write(self.p("preflight", "instruction-files.json"), json.dumps(data))
        return data

    def save_state(self):
        write(self.p("state.json"), json.dumps(self.state))

    def backup(self, extra=()):
        files = sorted([self.claude_json] + self.instr + self.skills + [self.settings, self.mcp] + list(extra))
        rels = [f.lstrip("/") for f in files]
        write(self.p("backup", "files.txt"), "\n".join(rels) + "\n")
        write(self.p("backup", "manifest.sha256"), "".join(f"{sha(f)}  {r}\n" for f, r in zip(files, rels)))
        with tarfile.open(self.p("backup", "config.tar.gz"), "w:gz") as tf:
            for f, r in zip(files, rels):
                tf.add(f, arcname=r)
        os.chmod(self.p("backup", "config.tar.gz"), 0o600)
        os.chmod(self.p("backup", "manifest.sha256"), 0o600)
        write(self.p("backup", "verify.txt"), "mismatches: 0\n")

    def set_config(self, text):
        self.config_text = text
        write(self.p("audit-config.yaml"), text)
        self.state["config_hash"] = sha(self.p("audit-config.yaml"))
        self.save_state()

    def items(self):
        return [json.loads(x) for x in read(self.p("inventory", "items.jsonl")).splitlines() if x.strip()]

    def save_items(self, items):
        write(self.p("inventory", "items.jsonl"), "".join(json.dumps(i) + "\n" for i in items))

    def fill_always_on(self):
        shape = load(self.p("preflight", "setup-shape.json"))
        shape["always_on_tokens"] = 26
        write(self.p("preflight", "setup-shape.json"), json.dumps(shape))
        self.refresh_feasibility()

    def close(self):
        if self._old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = self._old_home
        shutil.rmtree(self.root, ignore_errors=True)


def git(args):
    subprocess.run(["git"] + args, check=True, capture_output=True)


def failing(result):
    return [c["check"] for c in result["checks"] if not c["pass"]]


class GateCheck(unittest.TestCase):
    def setUp(self):
        self.f = Fixture()

    def tearDown(self):
        self.f.close()

    def test_g0_passes_and_writes_gate_file(self):
        res = G.run_gate(self.f.run, "G0")
        self.assertEqual(failing(res), [])
        self.assertEqual(len(res["checks"]), 19)
        on_disk = load(self.f.p("gates", "G0.json"))
        self.assertTrue(on_disk["pass"])

    def test_g0_project_skill_not_listed_fails(self):
        write(os.path.join(self.f.repo, ".claude", "agents", "fixer.md"), "---\nname: fixer\n---\n")
        res = G.run_gate(self.f.run, "G0")
        self.assertEqual(failing(res), ["Every repo in scope scanned for project files; none missing"])

    def test_g0_project_file_not_backed_up_fails(self):
        rels = [r for r in read(self.f.p("backup", "files.txt")).split("\n") if "review-pr" not in r]
        write(self.f.p("backup", "files.txt"), "\n".join(rels))
        res = G.run_gate(self.f.run, "G0")
        self.assertIn("Backup verified; archive mode 600; every project file backed up", failing(res))

    def test_g0_missing_flow_type_row_fails(self):
        flows = load(self.f.p("preflight", "flows.json"))
        write(self.f.p("preflight", "flows.json"), json.dumps([x for x in flows if x["type"] != "design"]))
        res = G.run_gate(self.f.run, "G0")
        self.assertEqual(failing(res), ["Every flow type has a row (found or not); flows in scope approved"])

    def test_g0_key_needed_unless_deferred(self):
        text = self.f.config_text.replace("source: deferred", "source: macos-keychain")
        write(self.f.p("audit-config.yaml"), text)
        self.f.state["config_hash"] = sha(self.f.p("audit-config.yaml"))
        self.f.save_state()
        res = G.run_gate(self.f.run, "G0")
        self.assertEqual(failing(res), ["API key present and organization approved, or deferred to G2"])

    def test_g0_effort_source_and_downloads_required(self):
        self.f.state["env"]["effort_source"] = ""
        self.f.save_state()
        text = self.f.config_text.replace("dependencies: false", "dependencies: null")
        write(self.f.p("audit-config.yaml"), text)
        self.f.state["config_hash"] = sha(self.f.p("audit-config.yaml"))
        self.f.save_state()
        res = G.run_gate(self.f.run, "G0")
        self.assertEqual(failing(res), ["Model, effort and effort source recorded", "Downloads answered"])

    def test_g0_mined_reader_missing_fails(self):
        tools = read(self.f.p("preflight", "tools.txt")).replace("available", "missing")
        write(self.f.p("preflight", "tools.txt"), tools)
        self.assertEqual(failing(G.run_gate(self.f.run, "G0")),
                         ["Tools present and setup-lab:mined-reader available"])

    def test_g1_passes_once_always_on_filled(self):
        res = G.run_gate(self.f.run, "G1")
        self.assertEqual(failing(res), ["always_on_tokens filled in the setup shape"])
        self.f.fill_always_on()
        self.assertEqual(failing(G.run_gate(self.f.run, "G1")), [])

    def test_g1_missing_project_items_fail(self):
        shape = load(self.f.p("preflight", "setup-shape.json"))
        shape["always_on_tokens"] = 26
        write(self.f.p("preflight", "setup-shape.json"), json.dumps(shape))
        items = [json.loads(x) for x in read(self.f.p("inventory", "items.jsonl")).splitlines() if x.strip()]
        items = [i for i in items if i["kind"] not in ("permission",) and "review-pr" not in i["id"]]
        write(self.f.p("inventory", "items.jsonl"), "".join(json.dumps(i) + "\n" for i in items))
        self.f.refresh_feasibility()
        res = G.run_gate(self.f.run, "G1")
        self.assertEqual(failing(res), ["Every project file, instruction file, hook, permission and server has an item; docs and memory backed up"])
        probs = res["checks"][1]["value"]["problems"]
        self.assertEqual(len(probs), 2)

    def test_missing_project_scan_fails_g0_and_g1(self):
        os.remove(self.f.p("preflight", "project-files.json"))
        self.assertIn("Every repo in scope scanned for project files; none missing",
                      failing(G.run_gate(self.f.run, "G0")))
        self.assertIn("Every project file, instruction file, hook, permission and server has an item; docs and memory backed up",
                      failing(G.run_gate(self.f.run, "G1")))

    # --- teammate 2 findings

    def test_g0_ignores_macos_metadata_members(self):
        """B1: AppleDouble `._x` members are not backed-up files; G0 must not fail on them."""
        with tarfile.open(self.f.p("backup", "config.tar.gz"), "r:gz") as tf:
            members = [(m, tf.extractfile(m).read()) for m in tf.getmembers() if m.isfile()]
        with tarfile.open(self.f.p("backup", "config.tar.gz"), "w:gz") as tf:
            for m, data in members:
                tf.addfile(m, io.BytesIO(data))
                meta = tarfile.TarInfo(os.path.join(os.path.dirname(m.name), "._" + os.path.basename(m.name)))
                blob = b"\x00\x05\x16\x07apple-double"
                meta.size = len(blob)
                tf.addfile(meta, io.BytesIO(blob))
        os.chmod(self.f.p("backup", "config.tar.gz"), 0o600)
        res = G.run_gate(self.f.run, "G0")
        self.assertEqual(failing(res), [])
        backup_row = [c for c in res["checks"] if c["check"].startswith("Backup verified")][0]
        self.assertEqual(backup_row["value"]["macos_metadata_members_ignored"], len(members))

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("xattr"), "macOS xattr only")
    def test_documented_tar_command_on_file_with_xattr(self):
        """B1: the P0.3 tar command on a file carrying an extended attribute passes G0."""
        target = self.f.instr[0]
        subprocess.run(["xattr", "-w", "com.example.setup-lab-test", "1", target], check=True)
        files_txt = self.f.p("backup", "files.txt")
        archive = self.f.p("backup", "config.tar.gz")
        os.remove(archive)
        cmd = ('TAR_META=(); tar --version 2>/dev/null | grep -q bsdtar && TAR_META=(--no-xattrs --no-mac-metadata); '
               'COPYFILE_DISABLE=1 tar "${TAR_META[@]}" -czf "$1" -C / -T "$2"')
        subprocess.run(["bash", "-c", cmd, "_", archive, files_txt], check=True)
        os.chmod(archive, 0o600)
        with tarfile.open(archive, "r:gz") as tf:
            self.assertFalse([m.name for m in tf.getmembers() if os.path.basename(m.name).startswith("._")])
        self.assertEqual(failing(G.run_gate(self.f.run, "G0")), [])

    def test_g0_pending_prompt_source_fails(self):
        write(self.f.p("preflight", "sessions.jsonl"),
              json.dumps({"session_id": "s1", "automated": "pending"}) + "\n")
        self.assertEqual(failing(G.run_gate(self.f.run, "G0")),
                         ["Transcript window measured; automated sessions listed; no session pending"])

    def test_g0_scope_and_flows_words_from_approvals(self):
        self.f.state["gates"]["G0"]["approval"] = None
        self.f.save_state()
        self.assertIn("Scope approved by the person", failing(G.run_gate(self.f.run, "G0")))
        self.f.state["approvals"] += [{"topic": "scope", "words": "That scope.", "at": "x"},
                                      {"topic": "flows", "words": "Test review-pr.", "at": "x"}]
        self.f.save_state()
        self.assertEqual(failing(G.run_gate(self.f.run, "G0")), [])

    def test_imports_must_be_listed_backed_up_and_inventoried(self):
        """M5: an @import target is reached, backed up and has a doc item."""
        conv = os.path.join(self.f.repo, "docs", "conventions.md")
        write(conv, "Use inline styles for one-off values.\n")
        write(self.f.instr[0], "# repo\n@docs/conventions.md\n")
        res = G.run_gate(self.f.run, "G0")
        self.assertEqual(failing(res), ["Every repo in scope scanned for project files; none missing"])
        self.f.write_instruction_files()
        self.assertIn("Backup verified; archive mode 600; every project file backed up",
                      failing(G.run_gate(self.f.run, "G0")))
        self.f.backup(extra=[conv])
        self.assertEqual(failing(G.run_gate(self.f.run, "G0")), [])
        self.f.fill_always_on()
        res = G.run_gate(self.f.run, "G1")
        self.assertEqual(failing(res),
                         ["Every project file, instruction file, hook, permission and server has an item; docs and memory backed up"])
        self.f.save_items(self.f.items() + [{"id": "doc:proj-r1-docs-conventions.md", "kind": "doc",
                                             "source": "project:r1", "path": conv, "sha256": "h",
                                             "always_on_tokens": 9, "on_invoke_tokens": 0}])
        self.assertEqual(failing(G.run_gate(self.f.run, "G1")), [])

    def test_parent_instruction_file_needs_parents_entry(self):
        """M12: a CLAUDE.md above the repo is listed once under `parents` with the repos it applies to."""
        parent = os.path.join(os.path.dirname(self.f.repo), "CLAUDE.md")
        write(parent, "Use pnpm.\n")
        self.assertIn("Every repo in scope scanned for project files; none missing", failing(G.run_gate(self.f.run, "G0")))
        self.f.pf["parents"] = [{"path": parent, "repos": ["r1"], "tracked": None}]
        write(self.f.p("preflight", "project-files.json"), json.dumps(self.f.pf))
        self.f.write_instruction_files()
        self.f.backup(extra=[parent])
        self.assertEqual(failing(G.run_gate(self.f.run, "G0")), [])

    def test_g1_no_src_accepts_installed_without_a_question(self):
        """M6: with no plugin source, plugin_source is `installed` and needs no G1 approval."""
        self.f.fill_always_on()
        write(self.f.p("inventory", "version-mismatch-fe-kit.txt"), "installed 0.3.0, manifest 0.3.1\n")
        self.assertEqual(failing(G.run_gate(self.f.run, "G1")), [])
        self.f.state["scope"]["plugin_source"] = "SRC | installed"
        self.f.save_state()
        self.assertEqual(failing(G.run_gate(self.f.run, "G1")),
                         ["Drift recorded; the person's choice recorded if drift exists"])

    def test_g1_duplicate_ids_fail(self):
        """m3: the same hook in settings.json and settings.local.json needs distinct IDs."""
        self.f.fill_always_on()
        items = self.f.items()
        self.f.save_items(items + [dict(items[0])])
        self.assertIn("Every item has a unique ID, path, source, sha256 and costs", failing(G.run_gate(self.f.run, "G1")))

    def test_block_list_in_config_is_refused(self):
        """M13: `- item` lines are refused, not silently mis-parsed."""
        write(self.f.p("audit-config.yaml"), self.f.config_text.replace(
            "  fidelity: [sk:proj-r1:review-pr]", "  fidelity:\n    - sk:proj-r1:review-pr\n    - sk:x:y"))
        with self.assertRaises(SystemExit):
            G.run_gate(self.f.run, "G0")

    def test_lab_that_does_not_exist_yet_is_checked_at_nearest_parent(self):
        """m1: a LAB path that does not exist must not pass the git check by failing to cd."""
        repo = os.path.join(self.f.root, "dotfiles")
        os.makedirs(repo)
        subprocess.run(["git", "init", "-q", repo], check=True)
        self.assertIsNotNone(G.in_git_repo(os.path.join(repo, "setup-lab", "not-yet")))

    def test_unknown_gate_refused(self):
        with self.assertRaises(SystemExit):
            G.run_gate(self.f.run, "G7")


if __name__ == "__main__":
    unittest.main()
