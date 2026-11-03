from pathlib import Path

import pytest

from app.config import PROJECT_ROOT
from app.repo import RepoError, resolve_inside_repo, validate_repo
from tests.conftest import make_settings


def _error_code(settings) -> str:
    with pytest.raises(RepoError) as exc:
        validate_repo(settings)
    return exc.value.code


def test_empty_path_is_not_configured():
    assert _error_code(make_settings(ios_project_path="")) == "not_configured"


def test_relative_path_rejected():
    assert _error_code(make_settings(ios_project_path="relative/SampleApp")) == "not_absolute"


def test_missing_path_rejected(tmp_path):
    assert _error_code(make_settings(ios_project_path=str(tmp_path / "nope"))) == "not_found"


def test_file_instead_of_directory_rejected(tmp_path):
    f = tmp_path / "file.txt"
    f.write_text("x")
    assert _error_code(make_settings(ios_project_path=str(f))) == "not_directory"


def test_root_and_home_rejected():
    assert _error_code(make_settings(ios_project_path="/")) == "too_broad"
    assert _error_code(make_settings(ios_project_path=str(Path.home()))) == "too_broad"


def test_folder_without_ios_markers_rejected(tmp_path):
    (tmp_path / "notes.txt").write_text("hello")
    assert _error_code(make_settings(ios_project_path=str(tmp_path))) == "not_ios_project"


def test_repo_containing_agent_folder_rejected():
    parent = PROJECT_ROOT.parent
    assert _error_code(make_settings(ios_project_path=str(parent))) in ("overlap", "too_broad")


def test_symlink_into_agent_folder_is_not_readable(tmp_path):
    # A link inside the repo that points at the agent must not expose agent files.
    repo = tmp_path / "Big"
    (repo / "Sources").mkdir(parents=True)
    (repo / "Sources" / "A.swift").write_text("let a = 1")
    (repo / "agent-link").symlink_to(PROJECT_ROOT, target_is_directory=True)
    info = validate_repo(make_settings(ios_project_path=str(repo)))
    assert resolve_inside_repo(info, "agent-link/backend/app/config.py", make_settings(ios_project_path=str(repo))) is None


def test_expected_project_name_mismatch(fixture_repo):
    assert _error_code(make_settings(ios_project_path=str(fixture_repo), ios_project_name="OtherApp")) == "wrong_project"


def test_expected_project_name_match(fixture_repo):
    info = validate_repo(make_settings(ios_project_path=str(fixture_repo), ios_project_name="SampleApp"))
    assert info.name == "SampleApp"
    assert "SampleApp.xcodeproj" in info.markers


def test_path_traversal_rejected(settings, fixture_repo):
    assert resolve_inside_repo(validate_repo(settings), "../../etc/passwd", settings) is None
    assert resolve_inside_repo(validate_repo(settings), "/etc/passwd", settings) is None


def test_symlink_escaping_repo_rejected(settings, fixture_repo, tmp_path):
    secret = tmp_path / "outside.txt"
    secret.write_text("outside")
    link = fixture_repo / "Sources" / "escape.txt"
    link.symlink_to(secret)
    try:
        assert resolve_inside_repo(validate_repo(settings), "Sources/escape.txt", settings) is None
    finally:
        link.unlink()


def test_excluded_and_secret_files_not_resolved(settings):
    info = validate_repo(settings)
    assert resolve_inside_repo(info, "Pods/Alamofire/Decoy.swift", settings) is None
    assert resolve_inside_repo(info, "DerivedData/Decoy.swift", settings) is None
    assert resolve_inside_repo(info, ".env", settings) is None
    assert resolve_inside_repo(info, "Sources/Config/ApiSecrets.swift", settings) is None
    assert resolve_inside_repo(info, "Sources/Auth/LoginService.swift", settings) is not None
