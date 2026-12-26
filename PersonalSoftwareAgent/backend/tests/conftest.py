import atexit
import shutil
import tempfile
from pathlib import Path

import pytest

from app import access, main
from app.config import Settings

# TestClient acts as this Mac unless a test passes client=(ip, port).
access.LOCAL_CLIENTS.add("testclient")
access.LOCAL_HOSTS.add("testserver")

# The fixture template lives in the agent project, so tests run against a copy
# outside it. The agent refuses to read a repo that overlaps its own folder.
REPO_TEMPLATE = Path(__file__).parent / "fixtures" / "SampleApp"
_TMP_ROOT = Path(tempfile.mkdtemp(prefix="agent-tests-"))
atexit.register(shutil.rmtree, _TMP_ROOT, ignore_errors=True)
SESSION_REPO = _TMP_ROOT / "SampleApp"
shutil.copytree(REPO_TEMPLATE, SESSION_REPO)
ANDROID_TEMPLATE = Path(__file__).parent / "fixtures" / "SampleAndroid"
SESSION_ANDROID = _TMP_ROOT / "SampleAndroid"
shutil.copytree(ANDROID_TEMPLATE, SESSION_ANDROID)


def make_settings(**overrides) -> Settings:
    values = {"ios_project_path": str(SESSION_REPO)}
    values.update(overrides)
    return Settings(_env_file=None, **values)


@pytest.fixture
def settings() -> Settings:
    return make_settings()


@pytest.fixture
def android_repo() -> Path:
    return SESSION_ANDROID


@pytest.fixture
def fixture_repo() -> Path:
    return SESSION_REPO


@pytest.fixture
def client(monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(main, "settings", make_settings())
    return TestClient(main.app)
WEB_TEMPLATE = Path(__file__).parent / "fixtures" / "SampleWeb"
SESSION_WEB = _TMP_ROOT / "SampleWeb"
shutil.copytree(WEB_TEMPLATE, SESSION_WEB)
