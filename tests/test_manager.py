"""Focused unit tests for the Frappe Manager core (no network, no root).

Run from the repository root:

    .venv/bin/python -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from manager.config import (
    PORT_OFFSETS,
    PRESETS,
    Settings,
    derived_ports,
    preset_for_tag,
    reset_settings,
)
from manager.ops import _parse_app_specs, _resolve_app_target, verify_app
from manager.registry import BenchRecord, Registry, RegistryError, slugify_key
from manager.runner import Redactor, SECRET_ARG_RE
from manager.secrets import Secrets, SecretsError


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
            with self.assertRaises(RegistryError):
                verify_app("missing-app")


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
