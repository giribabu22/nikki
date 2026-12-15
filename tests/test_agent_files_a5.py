from __future__ import annotations

import pytest

from nikki.agent import files
from nikki.agent.browser_session import AgentError
from nikki.agent.policy import classify
from nikki.agent.policy_file import AgentPolicy
from nikki.agent.schemas import ActionClass, AgentAction


@pytest.fixture
def fs(tmp_path, monkeypatch):
    home = tmp_path / "home"
    for name in ("Downloads", "Documents", "Desktop", "Pictures"):
        (home / name).mkdir(parents=True)
    monkeypatch.setattr(files, "home", lambda: home)
    monkeypatch.setattr(files, "_undo_log_path", lambda: tmp_path / "file_undo.json")
    return home


def test_find_copy_move_rename_and_undo(fs):
    pdf = fs / "Downloads" / "report.pdf"
    pdf.write_bytes(b"%PDF-1.4")

    found = files.find_files("Downloads", "*.pdf")
    assert found["count"] == 1 and found["items"][0]["name"] == "report.pdf"

    copied = files.copy_file("Downloads/report.pdf", "Documents")
    assert copied["verified"] and (fs / "Documents" / "report.pdf").exists()

    renamed = files.rename_file("Documents/report.pdf", "2026-report.pdf")
    assert renamed["verified"] and (fs / "Documents" / "2026-report.pdf").exists()

    ok, msg = files.undo_last()
    assert ok and "Moved '2026-report.pdf' back" in msg
    assert (fs / "Documents" / "report.pdf").exists() and not (fs / "Documents" / "2026-report.pdf").exists()

    moved = files.move_any("Downloads/report.pdf", "Desktop")
    assert moved["verified"] and (fs / "Desktop" / "report.pdf").exists() and not pdf.exists()

    ok, _ = files.undo_last()
    assert ok and pdf.exists() and not (fs / "Desktop" / "report.pdf").exists()


def test_recycle_requires_approval_and_uses_recycle_bin(fs, monkeypatch):
    note = fs / "Documents" / "old.txt"
    note.write_text("hi", encoding="utf-8")

    decision = classify(AgentAction("windows", "recycle_file", {"path": "Documents/old.txt"}), policy=AgentPolicy())
    assert decision.allowed and decision.needs_approval and decision.action_class == ActionClass.DESTRUCTIVE

    recycled = []
    monkeypatch.setattr(files, "_send_to_recycle_bin", lambda p: (recycled.append(p), p.unlink()))
    out = files.recycle_file("Documents/old.txt")
    assert out["recycled"] and out["verified"] and recycled == [note] and not note.exists()

    ok, msg = files.undo_last()
    assert ok and "Recycle Bin" in msg


def test_outside_allowed_folders_is_refused(fs):
    (fs / "Pictures" / "pic.png").write_bytes(b"png")
    with pytest.raises(AgentError) as err:
        files.find_files("Pictures")
    assert err.value.code == "outside_allowed_folders"

    pol = AgentPolicy(allowed_folders=("Downloads", "Pictures"))
    dec = classify(AgentAction("windows", "find_files", {"folder": "Pictures"}), policy=pol)
    assert dec.allowed and not dec.needs_approval


def test_write_file_create_overwrite_and_undo(fs):
    created = files.write_file("Documents/sub/note.txt", "line1\nline2\n")
    target = fs / "Documents" / "sub" / "note.txt"
    assert created["created"] is True
    assert created["overwritten"] is False
    assert created["verified"] is True
    assert target.read_text(encoding="utf-8") == "line1\nline2\n"

    # Refuses overwrite by default
    with pytest.raises(AgentError) as err:
        files.write_file("Documents/sub/note.txt", "replaced")
    assert err.value.code == "file_exists"

    # Overwrite records prior content and restores it on undo
    overwritten = files.write_file("Documents/sub/note.txt", "v2\r\n", overwrite=True)
    assert overwritten["created"] is False
    assert overwritten["overwritten"] is True
    assert overwritten["verified"] is True

    ok, msg = files.undo_last()
    assert ok and "Restored" in msg
    assert target.read_text(encoding="utf-8") == "line1\nline2\n"

    # Second undo removes the originally created file
    ok, msg = files.undo_last()
    assert ok and "Removed created file" in msg
    assert not target.exists()


def test_edit_file_and_undo(fs):
    target = fs / "Documents" / "service.ts"
    target.write_text("export class App {\n  greet() { return 'old'; }\n}\n", encoding="utf-8")

    with pytest.raises(AgentError) as missing_err:
        files.edit_file("Documents/service.ts", "nonexistent", "new")
    assert missing_err.value.code == "text_not_found"

    with pytest.raises(AgentError) as empty_err:
        files.edit_file("Documents/service.ts", "", "new")
    assert empty_err.value.code == "invalid_edit"

    edited = files.edit_file("Documents/service.ts", "return 'old';", "return 'new';")
    assert edited["verified"] is True
    assert edited["replacements"] == 1
    assert "return 'new';" in target.read_text(encoding="utf-8")

    # Ambiguous edit rejected
    files.write_file("Documents/dup.txt", "foo\nfoo\n")
    with pytest.raises(AgentError) as amb_err:
        files.edit_file("Documents/dup.txt", "foo", "bar")
    assert amb_err.value.code == "ambiguous_edit"
    files.undo_last()  # remove dup.txt

    ok, _ = files.undo_last()
    assert ok
    assert "return 'old';" in target.read_text(encoding="utf-8")


def test_write_and_edit_scoped_to_nikki_projects_dir(fs, tmp_path, monkeypatch):
    proj = tmp_path / "projects" / "nest-app"
    (proj / "src").mkdir(parents=True)
    monkeypatch.setenv("NIKKI_PROJECTS_DIR", str(tmp_path / "projects"))

    ts_file = proj / "src" / "app.service.ts"
    res = files.write_file(str(ts_file), "export const v = 1;\n")
    assert res["verified"] is True
    assert ts_file.exists()

    edit_res = files.edit_file(str(ts_file), "v = 1", "v = 2")
    assert edit_res["verified"] is True
    assert "v = 2" in ts_file.read_text(encoding="utf-8")

    # .gitignore is allowed inside project root
    gi = files.write_file(str(proj / ".gitignore"), "dist/\nnode_modules/\n")
    assert gi["verified"] is True


def test_write_and_edit_block_executables_env_git_and_outside(fs, tmp_path, monkeypatch):
    proj = tmp_path / "projects" / "app"
    proj.mkdir(parents=True)
    monkeypatch.setenv("NIKKI_PROJECTS_DIR", str(tmp_path / "projects"))

    # Executable extensions blocked
    for ext in (".exe", ".ps1", ".bat", ".cmd", ".js"):
        with pytest.raises(AgentError) as err:
            files.write_file(f"Documents/payload{ext}", "echo hi")
        assert err.value.code == "blocked_file_type"

    # .env* blocked
    for env_name in (".env", ".env.local", ".env.production"):
        with pytest.raises(AgentError) as err:
            files.write_file(str(proj / env_name), "SECRET=123")
        assert err.value.code == "secret_file"

    # .git paths blocked
    for git_rel in (".git/config", ".git/HEAD", ".git/hooks/pre-commit"):
        with pytest.raises(AgentError) as err:
            files.write_file(str(proj / git_rel), "bad")
        assert err.value.code == "protected_path"

    # Outside allowed folders & project roots blocked
    outside = tmp_path / "outside" / "escape.txt"
    outside.parent.mkdir(parents=True)
    outside.write_text("before", encoding="utf-8")
    with pytest.raises(AgentError) as out_err:
        files.write_file(str(outside), "after", overwrite=True)
    assert out_err.value.code == "outside_allowed_folders"
    with pytest.raises(AgentError) as out_edit_err:
        files.edit_file(str(outside), "before", "after")
    assert out_edit_err.value.code == "outside_allowed_folders"


def test_symlink_escape_blocked(fs, tmp_path, monkeypatch):
    outside = tmp_path / "outside_secret.txt"
    outside.write_text("secret", encoding="utf-8")
    link = fs / "Documents" / "escape.txt"

    try:
        link.symlink_to(outside)
    except OSError:
        # Windows without Developer Mode / SeCreateSymbolicLinkPrivilege
        from pathlib import Path

        orig_is_symlink = Path.is_symlink
        orig_readlink = Path.readlink
        monkeypatch.setattr(Path, "is_symlink", lambda self: True if self == link else orig_is_symlink(self))
        monkeypatch.setattr(Path, "readlink", lambda self: outside if self == link else orig_readlink(self))

    with pytest.raises(AgentError) as err:
        files.write_file(str(link), "pwned", overwrite=True)
    assert err.value.code == "outside_allowed_folders"

    with pytest.raises(AgentError) as edit_err:
        files.edit_file(str(link), "secret", "pwned")
    assert edit_err.value.code == "outside_allowed_folders"
