"""Focused unit tests for the Frappe Manager core (no network, no root).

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
    _git_auth_env,
    _parse_app_specs,
    _resolve_app_target,
    parse_app_item,
    parse_create_request,
    verify_app,
)
from manager.registry import BenchRecord, Registry, RegistryError, slugify_key
from manager.runner import Redactor, SECRET_ARG_RE
from manager.secrets import Secrets, SecretsError
from manager.services import _pid_alive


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
        self.assertGreaterEqual(len(PRESETS), 4)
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


if __name__ == "__main__":
    unittest.main()
