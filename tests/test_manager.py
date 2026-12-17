"""Focused unit tests for the Frappe Multibench core (no network, no root).

Run from the repository root:

    .venv/bin/python -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from manager.backups import BackupError, create_backup, restore_backup
from manager.config import (
    PORT_OFFSETS,
    PRESETS,
    PresetError,
    Settings,
    all_presets,
    custom_presets,
    delete_custom_preset,
    derived_ports,
    preset_for_tag,
    reset_settings,
    save_custom_preset,
)
from manager.ops import (
    ASKPASS_SCRIPT,
    AppGitError,
    _display_url,
    _drop_site_args,
    _git_auth_env,
    _new_site_args,
    _parse_app_specs,
    _resolve_app_target,
    parse_app_item,
    parse_create_request,
    patch_legacy_db_port,
    verify_app,
)
from manager.registry import BenchRecord, Registry, RegistryError, slugify_key
from manager.runner import Redactor, SECRET_ARG_RE
from manager.secrets import Secrets, SecretsError
from manager.services import _pid_alive, build_env
from manager.updates import (
    _ancestry,
    _compare,
    apply_blocked,
    check,
    compare_state,
    invalidate,
    local_state,
    parse_remote_slug,
    probe,
    version_tuple,
)


def make_settings(root: Path) -> Settings:
    return Settings(root=root, repo_root=Path(__file__).resolve().parent.parent, home=root, user="tester")


def make_bench(root: Path, key: str = "demo", version: str = "15.51.2", apps: list[str] | None = None) -> Path:
    apps = apps or ["frappe", "erpnext"]
    bench = root / "benches" / f"{key}-bench"
    sites = bench / "sites"
    site = sites / f"{key}.localhost"
    site.mkdir(parents=True)
    (sites / "apps.txt").write_text("\n".join(apps) + "\n", encoding="utf-8")
    ports = derived_ports(8100)
    (sites / "common_site_config.json").write_text(
        json.dumps(
            {
                "default_site": f"{key}.localhost",
                "webserver_port": ports["web"],
                "socketio_port": ports["socketio"],
                "redis_cache": f"redis://127.0.0.1:{ports['cache']}",
                "redis_queue": f"redis://127.0.0.1:{ports['queue']}",
                "db_port": str(ports["db"]),
                "file_watcher_port": ports["file_watcher"],
            }
        ),
        encoding="utf-8",
    )
    (site / "site_config.json").write_text(
        json.dumps({"db_name": f"_{key}", "installed_apps": apps}), encoding="utf-8"
    )
    frappe = bench / "apps" / "frappe" / "frappe"
    frappe.mkdir(parents=True)
    (frappe / "__init__.py").write_text(f'__version__ = "{version}"\n', encoding="utf-8")
    conf = root / "services" / "mariadb" / key / "conf"
    conf.mkdir(parents=True)
    (conf / "my.cnf").write_text("basedir=/opt/mariadb/10.6.28\n", encoding="utf-8")
    return bench


class PresetTests(unittest.TestCase):
    def test_presets_are_complete(self):
        self.assertGreaterEqual(len(PRESETS), 6)
        for key, preset in PRESETS.items():
            self.assertRegex(key, r"^v\d+$")
            for field in ("label", "frappe_ref", "frappe_version", "python", "node", "mariadb", "apps", "note"):
                self.assertIn(field, preset)
                self.assertIsInstance(preset[field], str)
            self.assertRegex(preset["python"], r"^\d+\.\d+\.\d+$")
            self.assertRegex(preset["node"], r"^\d+\.\d+\.\d+$")
            self.assertRegex(preset["mariadb"], r"^\d+\.\d+")
            for spec in preset["apps"].split():
                self.assertRegex(spec, r"^[A-Za-z0-9_.-]+(:[A-Za-z0-9._/@+-]+)?$")

    def test_preset_lookup_by_tag_or_series(self):
        self.assertEqual(preset_for_tag("v15.51.2"), "v15")
        self.assertEqual(preset_for_tag("version-15"), None)
        self.assertEqual(preset_for_tag("v16.0.0-rc1"), "v16")
        self.assertIsNone(preset_for_tag(""))

    def test_presets_default_to_erpnext_only(self):
        for key, preset in PRESETS.items():
            specs = preset["apps"].split()
            self.assertEqual(len(specs), 1, key)
            self.assertTrue(specs[0].startswith("erpnext"), key)

    def test_legacy_presets_use_python38_and_old_node(self):
        self.assertEqual(PRESETS["v11"]["python"], "3.8.20")
        self.assertEqual(PRESETS["v11"]["node"], "10.24.1")
        self.assertEqual(PRESETS["v12"]["python"], "3.8.20")
        self.assertEqual(PRESETS["v12"]["node"], "12.22.12")

    def test_legacy_constraints_are_wired_into_build_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = make_settings(Path(tmp))
            record = BenchRecord(
                key="legacy",
                name="legacy-bench",
                dir=str(Path(tmp) / "benches" / "legacy-bench"),
                site="legacy.localhost",
                frappe_version="11.1.69",
            )
            env = build_env(settings, record)
            self.assertTrue(env["UV_CONSTRAINT"].endswith("manager/constraints/v11.txt"))
            self.assertTrue(env["UV_OVERRIDE"].endswith("manager/constraints/v11-overrides.txt"))
            self.assertTrue(Path(env["UV_CONSTRAINT"]).is_file())
            self.assertTrue(Path(env["UV_OVERRIDE"]).is_file())


class CustomPresetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.settings = make_settings(self.root)
        self.settings.ensure_dirs()

    def tearDown(self):
        self.tmp.cleanup()

    def _valid(self, **overrides):
        data = {
            "label": "Staging v15",
            "frappe_ref": "v15.130.1",
            "python": "3.12.16",
            "node": "20.20.2",
            "mariadb": "10.6.28",
            "apps": "erpnext:version-15, hrms",
            "note": "Pinned staging stack",
        }
        data.update(overrides)
        return data

    def test_save_merges_with_verified_presets(self):
        key, preset = save_custom_preset(self.settings, self._valid())
        self.assertEqual(key, "custom-staging-v15")
        self.assertEqual(preset["frappe_version"], "15.130.1")
        self.assertEqual(preset["apps"], "erpnext:version-15 hrms")
        self.assertEqual(preset["custom"], "1")
        self.assertIn(key, custom_presets(self.settings))
        merged = all_presets(self.settings)
        self.assertIn(key, merged)
        self.assertIn("v15", merged)
        self.assertEqual(merged["v15"]["frappe_ref"], "v15.130.1")

    def test_key_collision_gets_suffix(self):
        first, _ = save_custom_preset(self.settings, self._valid())
        second, _ = save_custom_preset(self.settings, self._valid())
        self.assertEqual(first, "custom-staging-v15")
        self.assertEqual(second, "custom-staging-v15-2")

    def test_delete_removes_custom_preset(self):
        key, _ = save_custom_preset(self.settings, self._valid())
        delete_custom_preset(self.settings, key)
        self.assertNotIn(key, all_presets(self.settings))
        with self.assertRaises(PresetError):
            delete_custom_preset(self.settings, key)

    def test_rejects_builtin_key_and_bad_versions(self):
        with self.assertRaises(PresetError):
            save_custom_preset(self.settings, self._valid(key="v15"))
        with self.assertRaises(PresetError):
            save_custom_preset(self.settings, self._valid(python="3.12"))
        with self.assertRaises(PresetError):
            save_custom_preset(self.settings, self._valid(apps="bad app!"))
        with self.assertRaises(PresetError):
            save_custom_preset(self.settings, self._valid(frappe_ref="has space"))

    def test_branch_ref_leaves_frappe_version_empty(self):
        key, preset = save_custom_preset(
            self.settings, self._valid(label="Nightly", frappe_ref="develop", apps="")
        )
        self.assertEqual(preset["frappe_version"], "")
        self.assertEqual(all_presets(self.settings)[key]["apps"], "")

    def test_create_request_uses_custom_preset_defaults(self):
        key, _ = save_custom_preset(self.settings, self._valid())
        registry = Registry(self.settings)
        req = parse_create_request(
            registry,
            {"preset": key, "key": "custombench", "site": "custombench.localhost"},
        )
        self.assertEqual(req.preset, key)
        self.assertEqual(req.frappe_ref, "v15.130.1")
        self.assertEqual(req.python, "3.12.16")
        self.assertEqual(req.node, "20.20.2")
        self.assertEqual(req.mariadb, "10.6.28")
        self.assertEqual([spec.name for spec in req.apps], ["erpnext", "hrms"])

    def test_create_request_frappe_only_for_empty_apps(self):
        key, _ = save_custom_preset(self.settings, self._valid(label="Bare", apps=""))
        registry = Registry(self.settings)
        req = parse_create_request(
            registry,
            {"preset": key, "key": "barebench", "site": "barebench.localhost"},
        )
        self.assertEqual(req.apps, [])


class PortTests(unittest.TestCase):
    def test_derived_offsets(self):
        ports = derived_ports(8100)
        self.assertEqual(ports, {name: 8100 + offset for name, offset in PORT_OFFSETS.items()})
        self.assertEqual(ports["web"], 8100)
        self.assertEqual(ports["socketio"], 9100)
        self.assertEqual(ports["cache"], 13200)
        self.assertEqual(ports["queue"], 11200)
        self.assertEqual(ports["db"], 3400)
        self.assertEqual(ports["file_watcher"], 6800)


@unittest.skipUnless(Path("/proc").is_dir(), "needs Linux /proc")
class StackProcessTests(unittest.TestCase):
    def test_live_child_is_alive(self):
        proc = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            start_new_session=True,
        )
        try:
            self.assertTrue(_pid_alive(proc.pid))
        finally:
            proc.terminate()
            proc.wait(timeout=5)

    def test_exited_child_is_not_alive(self):
        # A stopped stack becomes a zombie until it is reaped. killpg(pid, 0)
        # still succeeds for zombies, so _pid_alive must treat it as dead.
        proc = subprocess.Popen([sys.executable, "-c", "pass"], start_new_session=True)
        try:
            deadline = time.monotonic() + 10
            became_zombie = False
            while time.monotonic() < deadline:
                try:
                    stat = Path(f"/proc/{proc.pid}/stat").read_text(encoding="utf-8", errors="replace")
                except OSError:
                    break
                if stat.rpartition(")")[2].split()[0] == "Z":
                    became_zombie = True
                    break
                time.sleep(0.02)
            self.assertTrue(became_zombie, "child did not become a zombie")
            self.assertFalse(_pid_alive(proc.pid))
        finally:
            proc.wait(timeout=5)


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.settings = make_settings(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_slugify(self):
        self.assertEqual(slugify_key("My Cool Bench!"), "my-cool-bench")
        self.assertEqual(slugify_key("  acme  "), "acme")
        self.assertEqual(slugify_key("123"), "b-123")
        self.assertEqual(len(slugify_key("a" * 80)), 31)

    def test_discovers_bench_from_disk(self):
        make_bench(self.root)
        registry = Registry(self.settings)
        records = registry.all(force=True)
        self.assertEqual([r.key for r in records], ["demo"])
        record = records[0]
        self.assertEqual(record.name, "demo-bench")
        self.assertEqual(record.site, "demo.localhost")
        self.assertEqual(record.frappe_version, "15.51.2")
        self.assertEqual(record.preset, "v15")
        self.assertEqual(record.python, PRESETS["v15"]["python"])
        self.assertEqual(record.node, PRESETS["v15"]["node"])
        self.assertEqual(record.mariadb, "10.6.28")
        self.assertEqual(record.apps, ["frappe", "erpnext"])
        self.assertEqual([s.name for s in record.sites], ["demo.localhost"])
        self.assertEqual(record.sites[0].db_name, "_demo")
        self.assertFalse(record.missing)
        self.assertEqual(record.ports["web"], 8100)

    def test_manifest_entries_survive_missing_directories(self):
        missing = BenchRecord(
            key="gone",
            name="gone-bench",
            dir=str(self.root / "benches" / "gone-bench"),
            site="gone.localhost",
            ports=derived_ports(8200),
            created_at="2026-01-01T00:00:00+00:00",
        )
        registry = Registry(self.settings)
        registry.save(missing)
        registry.invalidate()
        record = registry.get("gone")
        self.assertIsNotNone(record)
        self.assertTrue(record.missing)
        self.assertEqual(record.ports["web"], 8200)

    def test_notes_are_preserved_across_discovery(self):
        make_bench(self.root)
        registry = Registry(self.settings)
        registry.update_notes("demo", "operator note")
        registry.invalidate()
        self.assertEqual(registry.get("demo").notes, "operator note")

    def test_validate_key_rejects_duplicates(self):
        make_bench(self.root)
        registry = Registry(self.settings)
        registry.all(force=True)
        with self.assertRaises(RegistryError):
            registry.validate_key("demo")
        self.assertEqual(registry.validate_key("Second Bench"), "second-bench")

    def test_validate_site_checks_all_benches(self):
        make_bench(self.root)
        registry = Registry(self.settings)
        with self.assertRaises(RegistryError):
            registry.validate_site("demo.localhost")
        self.assertEqual(registry.validate_site("Other.LocalHost"), "other.localhost")
        for bad in ("..", "-bad", ".hidden", "bad site"):
            with self.assertRaises(RegistryError):
                registry.validate_site(bad)

    def test_allocate_ports_refuses_overlap(self):
        make_bench(self.root)
        registry = Registry(self.settings)
        registry.all(force=True)
        with self.assertRaises(RegistryError):
            registry.allocate_ports(8100)


class SecretsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / ".secrets.env"
        self.secrets = Secrets(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_ensure_generates_and_persists(self):
        values = self.secrets.ensure("demo")
        self.assertEqual(len(values), 2)
        self.assertEqual(len(self.secrets.db_password("demo")), 32)
        self.assertEqual(len(self.secrets.admin_password("demo")), 32)
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)
        text = self.path.read_text(encoding="utf-8")
        self.assertIn("MARIADB_DEMO_ROOT=", text)
        self.assertIn("ADMIN_DEMO_PASSWORD=", text)

        again = self.secrets.ensure("demo")
        self.assertEqual(values, again)

    def test_remove_and_missing(self):
        self.secrets.ensure("demo")
        self.secrets.remove("demo")
        with self.assertRaises(SecretsError):
            self.secrets.db_password("demo")
        with self.assertRaises(SecretsError):
            self.secrets.admin_password("demo")

    def test_redaction_values_skip_short_entries(self):
        self.secrets.set("SHORT", "abc")
        self.secrets.set("LONG", "a-long-secret-value")
        values = self.secrets.redaction_values()
        self.assertIn("a-long-secret-value", values)
        self.assertNotIn("abc", values)

    def test_redactor_masks_values_and_flags(self):
        self.secrets.set("LONG", "a-long-secret-value")
        redactor = Redactor(self.secrets)
        self.assertEqual(
            redactor.redact("password a-long-secret-value here"), "password **** here"
        )
        self.assertEqual(
            SECRET_ARG_RE.sub(r"\1****", "--db-root-password=a-long-secret-value"),
            "--db-root-password=****",
        )

    def test_git_credentials_are_stored_per_host(self):
        self.secrets.set_git_credential("GitHub.com", "octocat", "ghp_secret_token")
        self.assertEqual(
            self.secrets.git_credential("github.com", "octocat"),
            ("octocat", "ghp_secret_token"),
        )
        self.assertEqual(
            self.secrets.git_credential("github.com"),
            ("octocat", "ghp_secret_token"),
        )
        self.assertIsNone(self.secrets.git_credential("github.com", "someone-else"))
        self.assertIsNone(self.secrets.git_credential("gitlab.com", "octocat"))
        self.assertIn("ghp_secret_token", self.secrets.redaction_values())
        self.secrets.remove_git_credential("github.com")
        self.assertIsNone(self.secrets.git_credential("github.com", "octocat"))


class AppSpecTests(unittest.TestCase):
    def test_name_and_ref(self):
        self.assertEqual(_parse_app_specs(["erpnext:v15.47.5"]), [("erpnext", "v15.47.5", "")])
        self.assertEqual(_parse_app_specs(["crm"]), [("crm", "", "")])

    def test_git_url_with_ref(self):
        self.assertEqual(
            _parse_app_specs(["https://github.com/org/custom-app@v1.2.3"]),
            [("custom-app", "v1.2.3", "https://github.com/org/custom-app")],
        )
        self.assertEqual(
            _parse_app_specs(["https://github.com/org/custom-app"]),
            [("custom-app", "", "https://github.com/org/custom-app")],
        )

    def test_rejects_invalid_values(self):
        for bad in ("bad name", "app:", "frappe@;"):
            with self.assertRaises(RegistryError):
                _parse_app_specs([bad])

    def test_deduplicates(self):
        self.assertEqual(
            _parse_app_specs(["crm", "crm", "https://github.com/frappe/crm"]),
            [("crm", "", ""), ("crm", "", "https://github.com/frappe/crm")],
        )

    def test_resolve_app_target(self):
        self.assertEqual(_resolve_app_target("crm", "", ""), ("crm", "", "https://github.com/frappe/crm"))
        self.assertEqual(
            _resolve_app_target("", "", "https://github.com/org/custom-app@v1"),
            ("custom-app", "v1", "https://github.com/org/custom-app"),
        )
        with self.assertRaises(RegistryError):
            _resolve_app_target("crm", "", "https://github.com/org/custom-app")
        with self.assertRaises(RegistryError):
            _resolve_app_target("", "", "ext::sh -c echo")

    def test_verify_app_reads_remote_refs(self):
        output = (
            "ref: refs/heads/develop\tHEAD\n"
            "abc1234\tHEAD\n"
            "abc1234\trefs/heads/develop\n"
            "def5678\trefs/tags/v1.0.0\n"
        )
        completed = subprocess.CompletedProcess([], 0, stdout=output, stderr="")
        with patch("manager.ops._run", return_value=completed):
            result = verify_app("crm")
            self.assertEqual(result["app"]["ref"], "develop")
            self.assertTrue(result["app"]["ref_exists"])
            tagged = verify_app("crm", "v1.0.0")
            self.assertEqual(tagged["app"]["ref"], "v1.0.0")
            with self.assertRaises(RegistryError):
                verify_app("crm", "missing")

    def test_verify_app_reports_missing_repository(self):
        completed = subprocess.CompletedProcess([], 128, stdout="", stderr="fatal: repository not found")
        with patch("manager.ops._run", return_value=completed):
            with self.assertRaises(AppGitError) as caught:
                verify_app("missing-app")
        self.assertEqual(caught.exception.code, "auth_required")

    def test_verify_app_uses_environment_credentials(self):
        output = "ref: refs/heads/main\tHEAD\nabc1234\trefs/heads/main\n"
        completed = subprocess.CompletedProcess([], 0, stdout=output, stderr="")
        calls = []

        def fake_run(argv, **kwargs):
            calls.append((argv, kwargs.get("env") or {}))
            return completed

        ambient = {
            "GIT_ASKPASS": "/home/user/.vscode-server/askpass.sh",
            "VSCODE_GIT_ASKPASS_NODE": "/node",
            "VSCODE_GIT_IPC_HANDLE": "/tmp/ipc",
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "credential.helper",
            "GIT_CONFIG_VALUE_0": "cache",
        }
        with patch.dict(os.environ, ambient, clear=False), patch("manager.ops._run", side_effect=fake_run):
            result = verify_app(
                "",
                "",
                "https://github.com/CrescoAU/cresco_portal.git",
                "octocat",
                "ghp_secret_token",
            )
        self.assertEqual(result["app"]["ref"], "main")
        argv, env = calls[0]
        self.assertEqual(argv, ["git", "ls-remote", "--symref", "https://github.com/CrescoAU/cresco_portal.git"])
        self.assertNotIn("ghp_secret_token", " ".join(argv))
        self.assertEqual(env["GIT_ASKPASS"], str(ASKPASS_SCRIPT))
        self.assertEqual(env["GIT_TERMINAL_PROMPT"], "0")
        self.assertEqual(env["FM_GIT_HOST"], "github.com")
        self.assertEqual(env["FM_GIT_USERNAME"], "octocat")
        self.assertEqual(env["FM_GIT_PASSWORD"], "ghp_secret_token")
        self.assertNotIn("VSCODE_GIT_ASKPASS_NODE", env)
        self.assertNotIn("VSCODE_GIT_IPC_HANDLE", env)
        self.assertEqual(env["GIT_CONFIG_KEY_0"], "credential.helper")
        self.assertEqual(env["GIT_CONFIG_VALUE_0"], "")

    def test_verify_app_reports_wrong_credentials(self):
        completed = subprocess.CompletedProcess([], 128, stdout="", stderr="fatal: Authentication failed")
        with patch("manager.ops._run", return_value=completed):
            with self.assertRaises(AppGitError) as caught:
                verify_app("crm", url="", username="octocat", token="bad-token")
        self.assertEqual(caught.exception.code, "auth_failed")

    def test_git_auth_env_without_credentials_fails_fast(self):
        env = _git_auth_env(
            {"GIT_ASKPASS": "/usr/lib/askpass", "PATH": "/usr/bin"},
            "https://github.com/frappe/crm",
        )
        self.assertEqual(env["GIT_ASKPASS"], "true")
        self.assertNotIn("FM_GIT_PASSWORD", env)

    def test_git_auth_requires_https(self):
        with self.assertRaises(RegistryError):
            parse_app_item(
                {
                    "name": "custom",
                    "url": "ssh://git@github.com/org/custom.git",
                    "username": "octocat",
                    "token": "ghp_secret",
                }
            )

    def test_git_auth_rejects_embedded_credentials(self):
        with self.assertRaises(RegistryError):
            parse_app_item(
                {
                    "name": "custom",
                    "url": "https://octocat:ghp_secret@github.com/org/custom.git",
                }
            )
        self.assertEqual(
            _display_url("https://octocat:ghp_secret@github.com/org/custom.git"),
            "https://github.com/org/custom.git",
        )
        self.assertEqual(_display_url("https://github.com/org/custom.git"), "https://github.com/org/custom.git")

    def test_parse_app_item_keeps_credentials_out_of_label(self):
        spec = parse_app_item(
            {
                "name": "cresco_portal",
                "ref": "staging",
                "url": "https://github.com/CrescoAU/cresco_portal.git",
                "username": "octocat",
                "token": "ghp_secret",
                "remember": True,
            }
        )
        self.assertIsNotNone(spec)
        self.assertEqual(spec.label, "cresco_portal:staging")
        self.assertEqual(spec.username, "octocat")
        self.assertEqual(spec.token, "ghp_secret")
        self.assertTrue(spec.remember)


class SettingsTests(unittest.TestCase):
    def tearDown(self):
        reset_settings()

    def test_env_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["FM_ROOT"] = tmp
            os.environ["FM_PORT"] = "9099"
            os.environ["FM_HOST"] = "127.0.0.1"
            reset_settings()
            from manager.config import get_settings

            settings = get_settings()
            self.assertEqual(settings.root, Path(tmp).resolve())
            self.assertEqual(settings.port, 9099)
            self.assertEqual(settings.manager_dir, Path(tmp).resolve() / "manager")
        os.environ.pop("FM_ROOT", None)
        os.environ.pop("FM_PORT", None)
        os.environ.pop("FM_HOST", None)


class UpdateTests(unittest.TestCase):
    def _repo(self, root: Path) -> None:
        env = {
            **os.environ,
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        }
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root, check=True, env=env)
        (root / "README.md").write_text("hello\n", encoding="utf-8")
        subprocess.run(["git", "add", "README.md"], cwd=root, check=True, env=env)
        subprocess.run(["git", "commit", "-qm", "initial"], cwd=root, check=True, env=env)

    def test_remote_slug_accepts_https_and_ssh(self):
        self.assertEqual(
            parse_remote_slug("https://github.com/mokuken/frappe-multibench.git"),
            "mokuken/frappe-multibench",
        )
        self.assertEqual(
            parse_remote_slug("git@github.com:mokuken/frappe-multibench.git"),
            "mokuken/frappe-multibench",
        )
        self.assertEqual(parse_remote_slug("https://gitlab.com/team/repo.git"), "")

    def test_version_tuple_orders_tags(self):
        self.assertEqual(version_tuple("v1.10.2"), (1, 10, 2))
        self.assertEqual(version_tuple("1.0"), (1, 0))
        self.assertEqual(version_tuple("not-a-tag"), ())
        self.assertGreater(version_tuple("v1.10.0"), version_tuple("v1.9.9"))

    def test_compare_state_classifies_commits(self):
        self.assertEqual(compare_state("aaa", "aaa"), "up-to-date")
        self.assertEqual(compare_state("aaa", "bbb", commits_ahead=0, commits_behind=3), "update-available")
        self.assertEqual(compare_state("aaa", "bbb", commits_ahead=2, commits_behind=0), "ahead")
        self.assertEqual(compare_state("aaa", "bbb", commits_ahead=1, commits_behind=1), "diverged")
        self.assertEqual(compare_state("aaa", "bbb"), "update-available")
        self.assertEqual(compare_state("", "bbb"), "unknown")

    def test_apply_blocked_explains_why(self):
        clean = {"available": True, "dirty": False, "branch": "main", "upstream": "origin/main"}
        self.assertEqual(apply_blocked(clean, "update-available"), "")
        self.assertIn("local changes", apply_blocked({**clean, "dirty": True}, "update-available"))
        self.assertIn("detached", apply_blocked({**clean, "branch": "HEAD"}, "update-available"))
        self.assertIn("diverged", apply_blocked(clean, "diverged"))
        self.assertIn("ahead", apply_blocked(clean, "ahead"))

    def test_local_state_reads_the_checkout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._repo(root)
            settings = Settings(root=root, repo_root=root, home=root, user="tester")

            state = local_state(settings)
            self.assertTrue(state["available"])
            self.assertEqual(state["branch"], "main")
            self.assertEqual(len(state["commit"]), 40)
            self.assertFalse(state["dirty"])
            self.assertEqual(state["upstream"], "origin/main")

            (root / "README.md").write_text("changed\n", encoding="utf-8")
            self.assertTrue(local_state(settings)["dirty"])

    def test_probe_without_a_checkout_is_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = Settings(root=root, repo_root=root, home=root, user="tester")
            state = probe(settings)
            self.assertEqual(state["state"], "unknown")
            self.assertFalse(state["available"])
            self.assertIn("not running from a git checkout", state["error"])

    def test_compare_maps_github_counts_to_local_direction(self):
        payload = {
            "ahead_by": 3,
            "behind_by": 1,
            "commits": [
                {"commit": {"message": "new work\nbody", "author": {"date": "2026-12-14T00:00:00Z"}}}
            ],
        }
        with patch("manager.updates._api", return_value=payload):
            ahead, behind, detail = _compare("owner/repo", "a" * 40, "b" * 40)
        self.assertEqual(ahead, 1)
        self.assertEqual(behind, 3)
        self.assertEqual(detail["subject"], "new work")
        self.assertEqual(detail["date"], "2026-12-14T00:00:00Z")

    def test_probe_reports_an_available_update(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = Settings(root=root, repo_root=root, home=root, user="tester")
            local = {
                "available": True,
                "version": "1.1.0",
                "commit": "a" * 40,
                "short": "aaaaaaa",
                "branch": "main",
                "upstream": "origin/main",
                "describe": "v1.1.0-2-gaaaaaaa",
                "dirty": False,
                "remote": "https://github.com/mokuken/frappe-multibench.git",
                "slug": "mokuken/frappe-multibench",
                "repo_url": "https://github.com/mokuken/frappe-multibench",
                "error": "",
            }
            with patch("manager.updates.local_state", return_value=local), patch(
                "manager.updates._remote_sha", return_value="b" * 40
            ), patch(
                "manager.updates._compare", return_value=(0, 3, {"subject": "new work"})
            ), patch(
                "manager.updates._api", return_value=None
            ):
                state = probe(settings)
            self.assertEqual(state["state"], "update-available")
            self.assertTrue(state["available"])
            self.assertTrue(state["can_apply"])
            self.assertEqual(state["commits_behind"], 3)
            self.assertEqual(state["commits_ahead"], 0)
            self.assertEqual(state["remote"]["subject"], "new work")

    def test_ancestry_classifies_commits_without_github(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._repo(root)
            env = {
                **os.environ,
                "GIT_AUTHOR_NAME": "Test",
                "GIT_AUTHOR_EMAIL": "test@example.com",
                "GIT_COMMITTER_NAME": "Test",
                "GIT_COMMITTER_EMAIL": "test@example.com",
            }

            def head() -> str:
                return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()

            first = head()
            (root / "second.txt").write_text("x\n", encoding="utf-8")
            subprocess.run(["git", "add", "second.txt"], cwd=root, check=True, env=env)
            subprocess.run(["git", "commit", "-qm", "second"], cwd=root, check=True, env=env)
            second = head()

            self.assertEqual(_ancestry(root, second, first), (1, 0))
            self.assertEqual(_ancestry(root, first, second), (0, 1))
            self.assertEqual(_ancestry(root, second, "f" * 40), (None, None))

    def test_probe_reports_local_commits_ahead(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = Settings(root=root, repo_root=root, home=root, user="tester")
            local = {
                "available": True,
                "version": "1.1.0",
                "commit": "a" * 40,
                "short": "aaaaaaa",
                "branch": "main",
                "upstream": "origin/main",
                "describe": "v1.1.0-1-gaaaaaaa",
                "dirty": False,
                "remote": "https://github.com/mokuken/frappe-multibench.git",
                "slug": "mokuken/frappe-multibench",
                "repo_url": "https://github.com/mokuken/frappe-multibench",
                "error": "",
            }
            with patch("manager.updates.local_state", return_value=local), patch(
                "manager.updates._remote_sha", return_value="b" * 40
            ), patch(
                "manager.updates._compare", return_value=(None, None, {})
            ), patch(
                "manager.updates._ancestry", return_value=(2, 0)
            ), patch(
                "manager.updates._api", return_value=None
            ):
                state = probe(settings)
            self.assertEqual(state["state"], "ahead")
            self.assertFalse(state["available"])
            self.assertEqual(state["commits_ahead"], 2)
            self.assertEqual(state["commits_behind"], 0)

    def test_check_caches_results_until_invalidated(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = Settings(root=root, repo_root=root, home=root, user="tester")
            fake = {"ok": True, "state": "up-to-date", "available": False}
            try:
                with patch("manager.updates.probe", return_value=fake) as mocked:
                    self.assertEqual(check(settings), fake)
                    self.assertEqual(check(settings), fake)
                    self.assertEqual(mocked.call_count, 1)
                    check(settings, force=True)
                    self.assertEqual(mocked.call_count, 2)
            finally:
                invalidate(settings)

    def test_apply_update_fast_forwards_a_clone(self):
        from manager.updates import apply_update

        env = {
            **os.environ,
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        }

        def git(cwd: Path, *args: str) -> None:
            subprocess.run(["git", *args], cwd=cwd, check=True, env=env, capture_output=True)

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            origin = base / "origin.git"
            origin.mkdir()
            git(origin, "init", "-q", "--bare")

            seed = base / "seed"
            git(base, "clone", "-q", str(origin), str(seed))
            (seed / "app.txt").write_text("one\n", encoding="utf-8")
            git(seed, "add", "app.txt")
            git(seed, "commit", "-qm", "first")
            git(seed, "push", "-q", "origin", "HEAD:main")

            work = base / "work"
            git(base, "clone", "-q", str(origin), str(work))
            git(work, "checkout", "-q", "-B", "main", "origin/main")

            (seed / "app.txt").write_text("two\n", encoding="utf-8")
            git(seed, "commit", "-qam", "second")
            git(seed, "push", "-q", "origin", "HEAD:main")

            settings = Settings(root=work, repo_root=work, home=work, user="tester")

            class Context:
                def __init__(self):
                    self.steps = []
                    self.logs = []

                def step(self, message):
                    self.steps.append(message)

                def log(self, message, level="info"):
                    self.logs.append((level, message))

                def command(self, argv, **kwargs):
                    proc = subprocess.run(
                        [str(a) for a in argv],
                        cwd=kwargs.get("cwd"),
                        capture_output=True,
                        text=True,
                        env=kwargs.get("env"),
                    )
                    if proc.returncode != 0 and not kwargs.get("allow_failure"):
                        raise RuntimeError(proc.stderr)
                    return proc.returncode, proc.stdout.splitlines()

            context = Context()
            with patch("manager.updates.check", return_value={"state": "up-to-date"}):
                result = apply_update(settings, context)

            self.assertTrue(result["updated"])
            self.assertTrue(result["restart_required"])
            self.assertEqual((work / "app.txt").read_text(encoding="utf-8"), "two\n")
            self.assertEqual(local_state(settings)["dirty"], False)


class _StubContext:
    def __init__(self, on_command=None):
        self.commands: list[list[str]] = []
        self.steps: list[str] = []
        self.logs: list[tuple[str, str]] = []
        self._on_command = on_command

    def step(self, message: str) -> None:
        self.steps.append(message)

    def log(self, message: str = "", level: str = "info") -> None:
        self.logs.append((level, message))

    def command(self, argv, **_kwargs):
        recorded = [str(item) for item in argv]
        self.commands.append(recorded)
        if self._on_command:
            self._on_command(recorded)
        return 0, []


class _StubSecrets:
    def db_password(self, key: str) -> str:
        return f"{key}-db-password"


def _write_site_backup(directory: Path, site: str) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    token = site.replace(".", "_")
    for name in (
        f"20260101_000000-{token}-database.sql.gz",
        f"20260101_000000-{token}-files.tar",
        f"20260101_000000-{token}-private-files.tar",
    ):
        (directory / name).write_bytes(b"backup")


class LegacyCompatibilityTests(unittest.TestCase):
    @staticmethod
    def _record(root: Path, major: str) -> BenchRecord:
        return BenchRecord(
            key="legacy",
            name="legacy-bench",
            dir=str(root / "benches" / "legacy-bench"),
            site="legacy.localhost",
            frappe_version=f"{major}.1.0",
            ports={"db": 3307},
        )

    def test_new_site_args_vary_by_major(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            v11 = _new_site_args(
                self._record(root, "11"),
                "legacy.localhost",
                db_password="dbpw",
                admin_password="admin",
            )
            self.assertEqual(v11[:2], ["new-site", "legacy.localhost"])
            self.assertNotIn("--db-host", v11)
            self.assertNotIn("--db-port", v11)
            self.assertNotIn("--set-default", v11)
            self.assertIn("--mariadb-root-username", v11)
            self.assertIn("--mariadb-root-password", v11)

            v12 = _new_site_args(
                self._record(root, "12"),
                "legacy.localhost",
                db_password="dbpw",
                admin_password="admin",
                set_default=True,
            )
            self.assertIn("--db-host", v12)
            self.assertIn("--db-port", v12)
            self.assertNotIn("--set-default", v12)
            self.assertIn("--mariadb-root-username", v12)
            self.assertNotIn("--db-root-username", v12)

            v15 = _new_site_args(
                self._record(root, "15"),
                "legacy.localhost",
                db_password="dbpw",
                admin_password="admin",
                set_default=True,
            )
            self.assertIn("--db-host", v15)
            self.assertIn("--db-port", v15)
            self.assertIn("--set-default", v15)
            self.assertIn("--db-root-username", v15)
            self.assertNotIn("--mariadb-root-username", v15)

    def test_drop_site_args_vary_by_major(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            v11 = _drop_site_args(
                self._record(root, "11"), "legacy.localhost", db_password="dbpw", no_backup=True
            )
            self.assertEqual(
                v11,
                [
                    "drop-site",
                    "legacy.localhost",
                    "--root-login",
                    "root",
                    "--root-password",
                    "dbpw",
                    "--force",
                ],
            )

            v12 = _drop_site_args(
                self._record(root, "12"), "legacy.localhost", db_password="dbpw", no_backup=True
            )
            self.assertIn("--root-login", v12)
            self.assertIn("--no-backup", v12)
            self.assertNotIn("--db-root-username", v12)

            v15 = _drop_site_args(
                self._record(root, "15"), "legacy.localhost", db_password="dbpw", no_backup=True
            )
            self.assertIn("--db-root-username", v15)
            self.assertIn("--no-backup", v15)
            self.assertNotIn("--root-login", v15)

    def test_legacy_backup_moves_files_from_site_backup_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = make_settings(root)
            record = self._record(root, "11")
            site_backup_dir = Path(record.dir) / "sites" / record.site / "private" / "backups"

            def run_backup(_settings, _record, *args):
                return ["bench", *args]

            def fake_backup(argv):
                self.assertNotIn("--backup-path", argv)
                _write_site_backup(site_backup_dir, record.site)

            ctx = _StubContext(on_command=fake_backup)
            with patch("manager.backups.bench_argv", side_effect=run_backup):
                meta = create_backup(ctx, settings, record, record.site)

            dest = settings.backups_dir / record.key / meta["id"]
            self.assertEqual(meta["database"], "20260101_000000-legacy_localhost-database.sql.gz")
            self.assertTrue((dest / meta["database"]).is_file())
            self.assertTrue((dest / meta["public_files"]).is_file())
            self.assertTrue((dest / meta["private_files"]).is_file())
            self.assertTrue((dest / "meta.json").is_file())
            self.assertEqual(list(site_backup_dir.iterdir()), [])

    def test_modern_backup_keeps_backup_path_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = make_settings(root)
            record = self._record(root, "15")

            def run_backup(_settings, _record, *args):
                return ["bench", *args]

            def fake_backup(argv):
                dest = Path(argv[argv.index("--backup-path") + 1])
                _write_site_backup(dest, record.site)

            ctx = _StubContext(on_command=fake_backup)
            with patch("manager.backups.bench_argv", side_effect=run_backup):
                meta = create_backup(ctx, settings, record, record.site)

            self.assertIn("--backup-path", ctx.commands[0])
            self.assertTrue((settings.backups_dir / record.key / meta["id"] / meta["database"]).is_file())

    def test_restore_args_vary_by_major(self):
        def restore_argv(major: str) -> list[str]:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                settings = make_settings(root)
                record = self._record(root, major)
                sql = root / "database.sql.gz"
                sql.write_bytes(b"dump")
                ctx = _StubContext()

                def run_bench(_settings, _record, *args):
                    return ["bench", *args]

                with (
                    patch("manager.backups.bench_argv", side_effect=run_bench),
                    patch("manager.backups.stack_status", return_value={"running": False}),
                    patch("manager.backups.stop_stack", return_value={"stopped": False}),
                ):
                    restore_backup(
                        ctx,
                        settings,
                        record,
                        _StubSecrets(),
                        record.site,
                        {"database": str(sql)},
                        migrate_after=False,
                    )
                return ctx.commands[0]

        v11 = restore_argv("11")
        self.assertEqual(v11[:5], ["bench", "--site", "legacy.localhost", "--force", "restore"])
        self.assertIn("--mariadb-root-username", v11)
        self.assertIn("--mariadb-root-password", v11)
        self.assertNotIn("--db-root-username", v11)
        self.assertEqual(v11.count("--force"), 1)

        v12 = restore_argv("12")
        self.assertEqual(v12[:4], ["bench", "--site", "legacy.localhost", "restore"])
        self.assertIn("--mariadb-root-username", v12)
        self.assertIn("--force", v12)
        self.assertNotIn("--db-root-username", v12)

        v15 = restore_argv("15")
        self.assertEqual(v15[:4], ["bench", "--site", "legacy.localhost", "restore"])
        self.assertIn("--db-root-username", v15)
        self.assertIn("--db-root-password", v15)
        self.assertNotIn("--mariadb-root-username", v15)
        self.assertIn("--force", v15)

    def test_patch_legacy_db_port_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "apps" / "frappe" / "frappe"
            (app / "model").mkdir(parents=True)
            (app / "utils").mkdir()
            (app / "commands").mkdir()
            (app / "database.py").write_text(
                "connection = connect(local_infile = self.local_infile)\n", encoding="utf-8"
            )
            (app / "model" / "db_schema.py").write_text(
                'cmd = "mysql -h{host} {target}"\n\t\t\thost     = esc(frappe.db.host),\n',
                encoding="utf-8",
            )
            (app / "utils" / "backups.py").write_text(
                'def __init__(self, db_name, user, password, backup_path_db=None, backup_path_files=None,\n'
                '\t\tbackup_path_private_files=None, db_host="localhost"):\n'
                "\t\tself.db_host = db_host\n"
                "BackupGenerator(db_host = frappe.db.host)\n"
                'cmd = "mysqldump -h %(db_host)s | gzip > dump"\n',
                encoding="utf-8",
            )
            (app / "commands" / "utils.py").write_text(
                "args = ['--pager=less -SFX',]\n", encoding="utf-8"
            )
            record = BenchRecord(
                key="legacy", name="legacy-bench", dir=tmp, site="legacy.localhost", frappe_version="11.1.69"
            )
            ctx = _StubContext()

            patch_legacy_db_port(ctx, record)
            patch_legacy_db_port(ctx, record)

            self.assertIn("Patched Frappe 11 database port handling (4 files)", ctx.steps[0])
            self.assertIn("Patched Frappe 11 database port handling (0 files)", ctx.steps[1])
            self.assertIn("port = int(frappe.conf.db_port or 3306)", (app / "database.py").read_text())
            self.assertIn("-h{host} -P{port} {target}", (app / "model" / "db_schema.py").read_text())
            self.assertIn("db_port=3306", (app / "utils" / "backups.py").read_text())
            self.assertIn("'-P', frappe.conf.db_port or '3306',", (app / "commands" / "utils.py").read_text())

    def test_patch_v12_db_port_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "apps" / "frappe" / "frappe"
            (app / "database").mkdir(parents=True)
            (app / "commands").mkdir()
            (app / "database" / "db_manager.py").write_text(
                "command = '{pipe} mysql -u {user} -p{password} -h{host} {target} {source}'.format(\n"
                "\t\t\tpipe=pipe,\n"
                "\t\t\tuser=esc(user),\n"
                "\t\t\tpassword=esc(password),\n"
                "\t\t\thost=esc(frappe.db.host),\n"
                "\t\t\ttarget=esc(target),\n"
                "\t\t\tsource=source\n"
                "\t\t)\n",
                encoding="utf-8",
            )
            (app / "commands" / "utils.py").write_text(
                "args = ['-h', frappe.conf.db_host, '--pager=less -SFX',]\n", encoding="utf-8"
            )
            record = BenchRecord(
                key="legacy", name="legacy-bench", dir=tmp, site="legacy.localhost", frappe_version="12.28.1"
            )
            ctx = _StubContext()

            patch_legacy_db_port(ctx, record)
            patch_legacy_db_port(ctx, record)

            self.assertIn("Patched Frappe 12 database port handling (2 files)", ctx.steps[0])
            self.assertIn("Patched Frappe 12 database port handling (0 files)", ctx.steps[1])
            manager_source = (app / "database" / "db_manager.py").read_text()
            self.assertIn("-h{host} -P{port} {target}", manager_source)
            self.assertIn("port=esc(str(frappe.conf.db_port or 3306)),", manager_source)
            self.assertIn("'-P', frappe.conf.db_port or '3306',", (app / "commands" / "utils.py").read_text())

    def test_backup_requires_database_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = make_settings(root)
            record = self._record(root, "11")
            ctx = _StubContext()

            def run_backup(_settings, _record, *args):
                return ["bench", *args]

            with patch("manager.backups.bench_argv", side_effect=run_backup):
                with self.assertRaises(BackupError):
                    create_backup(ctx, settings, record, record.site)


class V14V15ConstraintTests(unittest.TestCase):
    def test_v14_v15_url_deps_constraints_are_wired_into_build_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = make_settings(Path(tmp))
            for major, version in (("14", "14.99.4"), ("15", "15.0.0")):
                record = BenchRecord(
                    key=f"v{major}",
                    name=f"v{major}-bench",
                    dir=str(Path(tmp) / "benches" / f"v{major}-bench"),
                    site=f"v{major}.localhost",
                    frappe_version=version,
                )
                env = build_env(settings, record)
                constraint = Path(env["UV_CONSTRAINT"])
                self.assertTrue(constraint.as_posix().endswith(f"manager/constraints/v{major}.txt"))
                self.assertTrue(constraint.is_file())
                text = constraint.read_text(encoding="utf-8")
                self.assertIn("gunicorn @ git+https://github.com/frappe/gunicorn@", text)
                if major == "14":
                    self.assertIn("rq @ git+https://github.com/frappe/rq@", text)
                if major == "15":
                    self.assertIn("PyPika @ git+https://github.com/frappe/pypika@", text)

if __name__ == "__main__":
    unittest.main()
