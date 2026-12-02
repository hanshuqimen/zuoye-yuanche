"""Resource commands stay explicit and work without loading or migrating saves."""

import json
import sys

import httpx
import pytest
from test_bootstrap_auth import _freeze_age_text
from test_bootstrap_auth import bootstrap as bootstrap
from test_bootstrap_text_preparation import _download

from terralocal import cli


def invoke(monkeypatch, data_dir, *command):
    monkeypatch.setattr(sys, "argv", ["terralocal", "--data-dir", str(data_dir), "resources", *command])
    return cli.main()


def test_check_does_not_create_a_missing_data_directory(tmp_path, monkeypatch, capsys):
    data = tmp_path / "absent"
    assert invoke(monkeypatch, data, "check-texts") == 1
    output = capsys.readouterr()
    report = json.loads(output.out)
    assert not report["ready"] and not report["network_used"]
    assert report["texts"]["cadpa_age"]["error"] == "CLIENT_PROFILE_MISSING"
    assert not output.err and not data.exists()


def test_cli_dry_run_preserves_bootstrap_and_uses_no_network(runtime, bootstrap, monkeypatch, capsys):
    root, _ = bootstrap
    before = {p.name: p.read_bytes() for p in root.iterdir()}
    calls = _download(monkeypatch, b"synthetic")
    assert invoke(monkeypatch, runtime.settings.data_dir, "prepare-texts", "--dry-run") == 0
    report = json.loads(capsys.readouterr().out)
    assert report["dry_run"] and not report["network_used"] and not report["ready"]
    assert report["texts"]["cadpa_age"]["status"] == "would-download"
    assert not calls and before == {p.name: p.read_bytes() for p in root.iterdir()}


def test_cli_prepares_checks_and_reuses_text_without_touching_database(runtime, bootstrap, monkeypatch, capsys):
    original_db = runtime.settings.database_path.read_bytes()
    calls = _download(monkeypatch, "自有合成提示\n".encode())
    assert invoke(monkeypatch, runtime.settings.data_dir, "prepare-texts") == 0
    report = json.loads(capsys.readouterr().out)
    assert report["ready"] and report["network_used"] and report["scope"] == "bootstrap_texts"
    assert invoke(monkeypatch, runtime.settings.data_dir, "check-texts") == 0
    assert json.loads(capsys.readouterr().out)["ready"]
    assert invoke(monkeypatch, runtime.settings.data_dir, "prepare-texts") == 0
    assert not json.loads(capsys.readouterr().out)["network_used"]
    assert len(calls) == 2
    assert runtime.settings.database_path.read_bytes() == original_db


def test_cli_preserves_bad_text_and_returns_structured_error(runtime, bootstrap, monkeypatch, capsys):
    root, _ = bootstrap
    _freeze_age_text(root, b"synthetic")
    (root / "cadpa-age.txt").write_bytes(b"tampered")
    calls = _download(monkeypatch, b"replacement")
    assert invoke(monkeypatch, runtime.settings.data_dir, "prepare-texts") == 2
    output = capsys.readouterr()
    assert not output.out and json.loads(output.err)["error"]["code"] == "BOOTSTRAP_TEXT_INVALID"
    assert not calls and (root / "cadpa-age.txt").read_bytes() == b"tampered"


def test_cli_download_error_does_not_echo_transport_details(runtime, bootstrap, monkeypatch, capsys):
    def fail(*args, **kwargs):
        raise httpx.ConnectError("DO-NOT-PRINT-TRANSPORT-DETAILS")

    monkeypatch.setattr("terralocal.server.services.bootstrap_texts.prepare_bootstrap_texts", fail)
    assert invoke(monkeypatch, runtime.settings.data_dir, "prepare-texts") == 2
    output = capsys.readouterr()
    assert not output.out and "DO-NOT-PRINT" not in output.err
    assert json.loads(output.err)["error"]["code"] == "RESOURCE_DOWNLOAD_FAILED"


def test_resource_help_describes_explicit_read_and_prepare_actions(monkeypatch, capsys, tmp_path):
    with pytest.raises(SystemExit) as result:
        invoke(monkeypatch, tmp_path, "--help")
    assert result.value.code == 0
    text = capsys.readouterr().out
    assert "check-texts" in text and "prepare-texts" in text
