"""Tests for safety guards."""

from __future__ import annotations

from pathlib import Path

import pytest

from rollup.safety import (
    SafetyError,
    assert_safe_write_paths,
    is_inside,
    validate_read_root,
    validate_writable_run_paths,
)


def test_is_inside_child_in_parent(tmp_path: Path) -> None:
    parent = tmp_path / "mail"
    child = parent / "subdir"
    parent.mkdir()
    child.mkdir()
    assert is_inside(child, parent)


def test_is_inside_equal_paths(tmp_path: Path) -> None:
    p = tmp_path / "mail"
    p.mkdir()
    assert is_inside(p, p)


def test_is_inside_outside(tmp_path: Path) -> None:
    mail = tmp_path / "mail"
    other = tmp_path / "other"
    mail.mkdir()
    other.mkdir()
    assert not is_inside(other, mail)


def test_assert_safe_write_paths_rejects_inside_mail_root(tmp_path: Path) -> None:
    mail_root = tmp_path / "gmail"
    mail_root.mkdir()
    bad_output = mail_root / "output"
    with pytest.raises(SafetyError, match="inside mail root"):
        assert_safe_write_paths(mail_root, bad_output)


def test_assert_safe_write_paths_allows_outside(tmp_path: Path) -> None:
    mail_root = tmp_path / "gmail"
    mail_root.mkdir()
    output = tmp_path / "output"
    assert_safe_write_paths(mail_root, output)


def test_symlink_resolved_into_mail_root(tmp_path: Path) -> None:
    mail_root = tmp_path / "gmail"
    mail_root.mkdir()
    inside = mail_root / "output"
    inside.mkdir()
    link_outside = tmp_path / "evil_link"
    try:
        link_outside.symlink_to(inside)
    except OSError:
        pytest.skip("symlinks not supported")
    with pytest.raises(SafetyError):
        assert_safe_write_paths(mail_root, link_outside)


def test_validate_read_root_missing(tmp_path: Path) -> None:
    with pytest.raises(SafetyError, match="does not exist"):
        validate_read_root(
            tmp_path / "nope",
            tmp_path / "mail",
            tmp_path / "out",
            tmp_path / "state",
            tmp_path / "logs",
        )


def test_validate_read_root_not_directory(tmp_path: Path) -> None:
    f = tmp_path / "file"
    f.write_text("x")
    with pytest.raises(SafetyError, match="not a directory"):
        validate_read_root(f, tmp_path, tmp_path, tmp_path, tmp_path)


def test_validate_read_root_equals_output_dir(tmp_path: Path) -> None:
    root = tmp_path / "Newsletters.sbd"
    root.mkdir()
    with pytest.raises(SafetyError, match="must not equal output_dir"):
        validate_read_root(root, tmp_path, root, tmp_path / "state", tmp_path / "logs")


def test_validate_read_root_equals_state_dir(tmp_path: Path) -> None:
    root = tmp_path / "state"
    root.mkdir()
    with pytest.raises(SafetyError, match="must not equal state_dir"):
        validate_read_root(
            root,
            tmp_path,
            tmp_path / "out",
            root,
            tmp_path / "logs",
        )


@pytest.mark.parametrize(
    "bad_path_name",
    [
        "output",
        "state",
        "rollup.db",
        "digest.md",
        "digest.html",
        "tmp.md",
        "inventory.json",
    ],
)
def test_assert_safe_write_paths_rejects_various_inside_paths(
    tmp_path: Path, bad_path_name: str
) -> None:
    mail_root = tmp_path / "gmail"
    mail_root.mkdir()
    mapping = {
        "output": mail_root / "output",
        "state": mail_root / "state",
        "rollup.db": mail_root / "rollup.db",
        "digest.md": mail_root / "2026-07-01-newsletter-digest.md",
        "digest.html": mail_root / "2026-07-01-newsletter-digest.html",
        "tmp.md": mail_root / ".tmp-2026-07-01-newsletter-digest.md",
        "inventory.json": mail_root / "inventory.json",
    }
    bad = mapping[bad_path_name]
    bad.parent.mkdir(parents=True, exist_ok=True)
    if bad_path_name.endswith(".db") or bad_path_name.endswith(".json"):
        bad.touch()
    with pytest.raises(SafetyError, match="inside mail root"):
        assert_safe_write_paths(mail_root, bad)


def test_symlink_state_dir_into_mail_root(tmp_path: Path) -> None:
    mail_root = tmp_path / "gmail"
    mail_root.mkdir()
    inside = mail_root / "state"
    inside.mkdir()
    link = tmp_path / "state_link"
    try:
        link.symlink_to(inside)
    except OSError:
        pytest.skip("symlinks not supported")
    with pytest.raises(SafetyError):
        assert_safe_write_paths(mail_root, link / "rollup.db")


def test_symlink_json_out_into_mail_root(tmp_path: Path) -> None:
    mail_root = tmp_path / "gmail"
    mail_root.mkdir()
    inside = mail_root / "inventory.json"
    inside.write_text("[]")
    link = tmp_path / "json_link"
    try:
        link.symlink_to(inside)
    except OSError:
        pytest.skip("symlinks not supported")
    with pytest.raises(SafetyError):
        assert_safe_write_paths(mail_root, link)


def test_validate_writable_rejects_inside_newsletter_root(tmp_path: Path) -> None:
    mail = tmp_path / "mail"
    root = mail / "Newsletters.sbd"
    root.mkdir(parents=True)
    with pytest.raises(SafetyError, match="protected root"):
        validate_writable_run_paths(
            newsletter_root=root,
            mail_root=mail,
            output_dir=root / "out",
            state_dir=tmp_path / "state",
            log_dir=tmp_path / "logs",
        )


def test_validate_writable_allows_outside(tmp_path: Path) -> None:
    mail = tmp_path / "mail"
    root = mail / "Newsletters.sbd"
    root.mkdir(parents=True)
    validate_writable_run_paths(
        newsletter_root=root,
        mail_root=mail,
        output_dir=tmp_path / "out",
        state_dir=tmp_path / "state",
        log_dir=tmp_path / "logs",
    )


def test_validate_read_root_allow_missing_gmail_only(tmp_path: Path) -> None:
    mail = tmp_path / "mail"
    mail.mkdir()
    # Missing root must still be under mail_root for the containment check.
    missing = mail / "Newsletters.sbd"
    warnings = validate_read_root(
        missing,
        mail,
        tmp_path / "out",
        tmp_path / "state",
        tmp_path / "logs",
        allow_missing_root=True,
    )
    assert any("Gmail-only" in w for w in warnings)


def test_validate_read_root_warns_on_live_newsletters(tmp_path: Path) -> None:
    mail = tmp_path / "mail"
    live = mail / "Newsletters.sbd"
    live.mkdir(parents=True)
    warnings = validate_read_root(
        live,
        mail,
        tmp_path / "out",
        tmp_path / "state",
        tmp_path / "logs",
    )
    assert any("live Thunderbird" in w for w in warnings)


def test_validate_read_root_case_insensitive_newsletters_discovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mail = tmp_path / "mail"
    live = mail / "newsletters.sbd"
    live.mkdir(parents=True)
    original_is_dir = Path.is_dir

    def selective_is_dir(self: Path) -> bool:
        # Force the canonical Newsletters.sbd probe to miss so discovery walks
        # children (covers case-sensitive hosts; macOS APFS is usually CI-folded).
        if self.name == "Newsletters.sbd":
            return False
        return original_is_dir(self)

    monkeypatch.setattr(Path, "is_dir", selective_is_dir)
    warnings = validate_read_root(
        live,
        mail,
        tmp_path / "out",
        tmp_path / "state",
        tmp_path / "logs",
    )
    assert any("live Thunderbird" in w for w in warnings)


def test_nearest_existing_parent_walks_missing(tmp_path: Path) -> None:
    from rollup.safety import nearest_existing_parent

    base = tmp_path / "exists"
    base.mkdir()
    missing = base / "a" / "b" / "c.txt"
    assert nearest_existing_parent(missing) == base.resolve()
    assert nearest_existing_parent(base) == base.resolve()


def test_validate_mail_root_relationship_requires_containment(tmp_path: Path) -> None:
    from rollup.safety import validate_mail_root_relationship

    mail = tmp_path / "mail"
    mail.mkdir()
    nested = mail / "Newsletters.sbd"
    nested.mkdir()
    validate_mail_root_relationship(nested, mail)
    validate_mail_root_relationship(mail, mail)
    other = tmp_path / "other"
    other.mkdir()
    with pytest.raises(SafetyError, match="must be inside mail root"):
        validate_mail_root_relationship(other, mail)


def test_assert_safe_write_paths_dual_rejects_outside_newsletter(
    tmp_path: Path,
) -> None:
    from rollup.safety import assert_safe_write_paths_dual

    mail = tmp_path / "mail"
    root = mail / "Newsletters.sbd"
    root.mkdir(parents=True)
    with pytest.raises(SafetyError, match="not inside mail root"):
        assert_safe_write_paths_dual(tmp_path / "elsewhere", mail, tmp_path / "out")

    with pytest.raises(SafetyError, match="protected root"):
        assert_safe_write_paths_dual(root, mail, root / "digest.md")

    assert_safe_write_paths_dual(
        root,
        mail,
        tmp_path / "out" / "digest.md",
        tmp_path / "state" / "rollup.db",
    )


def test_collect_writable_run_paths_includes_sqlite_sidecars(tmp_path: Path) -> None:
    from rollup.safety import collect_writable_run_paths

    out = tmp_path / "out"
    state = tmp_path / "state"
    logs = tmp_path / "logs"
    paths = collect_writable_run_paths(
        output_dir=out,
        state_dir=state,
        log_dir=logs,
        extra=(tmp_path / "extra.json",),
    )
    as_str = {str(p) for p in paths}
    assert str(out) in as_str
    assert str(state / "rollup.db") in as_str
    assert str(state / "rollup.db-wal") in as_str
    assert str(state / "rollup.db-shm") in as_str
    assert str(state / "rollup.lock") in as_str
    assert str(out / "latest.md") in as_str
    assert str(tmp_path / "extra.json") in as_str
