"""OneClick local credential regression tests."""
import pytest

from cptr.oneclick_bootstrap import load_or_create_token


def test_credential_recovery(tmp_path):
    path = tmp_path / "token.env"
    token = load_or_create_token(str(path))
    assert len(token) == 64
    assert path.stat().st_mode & 0o777 == 0o600
    assert load_or_create_token(str(path)) == token


def test_reject_unsafe_permissions(tmp_path):
    path = tmp_path / "token.env"
    load_or_create_token(str(path))
    path.chmod(0o644)
    with pytest.raises(ValueError, match="Unsafe"):
        load_or_create_token(str(path))


def test_reject_symlink(tmp_path):
    target = tmp_path / "target"
    target.write_text("unchanged")
    link = tmp_path / "link"
    link.symlink_to(target)
    with pytest.raises(OSError):
        load_or_create_token(str(link))
    assert target.read_text() == "unchanged"


def test_reject_corrupt_credential(tmp_path):
    path = tmp_path / "token.env"
    path.write_text("invalid")
    path.chmod(0o600)
    with pytest.raises(ValueError, match="Invalid"):
        load_or_create_token(str(path))
    assert path.read_text() == "invalid"
