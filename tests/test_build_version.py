import subprocess
import sys
from pathlib import Path

from nikki.core.version import APP_VERSION
from scripts import build_package

ROOT = Path(__file__).resolve().parent.parent


def test_build_reads_the_real_version_without_importing_nikki(tmp_path):
    probe = (
        "import sys\n"
        "class NoNikki:\n"
        "    def find_spec(self, name, *_a):\n"
        "        if name == 'nikki' or name.startswith('nikki.'):\n"
        "            raise ModuleNotFoundError(name)\n"
        "sys.meta_path.insert(0, NoNikki())\n"
        f"sys.path.insert(0, {str(ROOT / 'scripts')!r})\n"
        "import build_package\n"
        "print(build_package._get_version_str())\n"
    )
    out = subprocess.run([sys.executable, "-I", "-c", probe], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == APP_VERSION


def test_every_version_file_matches_the_app_version():
    assert build_package.version_errors(ROOT, env={}) == []


def test_a_tag_that_does_not_match_the_version_is_an_error():
    env = {"GITHUB_REF_TYPE": "tag", "GITHUB_REF_NAME": "v0.0.1"}
    errors = build_package.version_errors(ROOT, env=env)
    assert any("v0.0.1" in e for e in errors)
    ok = {"GITHUB_REF_TYPE": "tag", "GITHUB_REF_NAME": f"v{APP_VERSION}"}
    assert build_package.version_errors(ROOT, env=ok) == []


def test_a_forgotten_version_file_is_an_error(tmp_path):
    (tmp_path / "nikki" / "core").mkdir(parents=True)
    (tmp_path / "nikki" / "core" / "version.py").write_text('APP_VERSION = "9.9.9"\n', encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "9.9.8"\n', encoding="utf-8")
    errors = build_package.version_errors(tmp_path, env={})
    assert errors == ["pyproject.toml says 9.9.8, nikki/core/version.py says 9.9.9"]
