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


def test_fresh_identity_transaction(tmp_path, monkeypatch):
    import asyncio
    from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
    from sqlalchemy import select
    from cptr.models import User, ControlApiKey
    from cptr.models.users import Auth
    from cptr.models.base import Base
    from cptr import oneclick_bootstrap as bootstrap

    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///" + str(tmp_path / "fresh.sqlite"))
        sessions = async_sessionmaker(engine, expire_on_commit=False)

        async def get_db():
            return sessions()

        monkeypatch.setattr(bootstrap, "get_db", get_db)
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            async with sessions() as db:
                db.add(User(id="existing", role="admin", created_at=1))
                await db.commit()
            with pytest.raises(ValueError, match="empty user database"):
                await bootstrap.fresh_user("a" * 64)
            async with sessions() as db:
                assert (await db.get(User, "existing")).role == "admin"
                await db.delete(await db.get(User, "existing"))
                await db.commit()
            with monkeypatch.context() as patch:
                def fail_hash(*args, **kwargs):
                    raise RuntimeError("injected failure after user flush")
                patch.setattr(bootstrap.bcrypt, "hashpw", fail_hash)
                with pytest.raises(RuntimeError, match="injected failure"):
                    await bootstrap.fresh_user("a" * 64)
            async with sessions() as db:
                assert not (await db.scalars(select(User))).all()
                assert not (await db.scalars(select(Auth))).all()
                assert not (await db.scalars(select(ControlApiKey))).all()
            token = "a" * 64
            user_id = await bootstrap.fresh_user(token)
            assert await bootstrap.fresh_user(token) == user_id
            with pytest.raises(ValueError, match="recovered"):
                await bootstrap.fresh_user("b" * 64)
            async with sessions() as db:
                users = (await db.scalars(select(User))).all()
                keys = (await db.scalars(select(ControlApiKey))).all()
                auth = (await db.scalars(select(Auth))).all()
                assert len(users) == len(keys) == len(auth) == 1
                assert users[0].role == "user"
                assert set(keys[0].scopes) == set(bootstrap.BOOTSTRAP_SCOPES)
                assert auth[0].password != token
        finally:
            await engine.dispose()

    asyncio.run(scenario())
