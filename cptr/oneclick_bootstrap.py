"""Offline initialization and least-privilege key provisioning for an existing user."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import os
import secrets
import stat
import re
import time
import uuid

from sqlalchemy import select

from cptr.models import ControlApiKey, User
from cptr.models.users import Auth
import bcrypt
from cptr.services.api_keys import clear_api_key_cache
from cptr.services.control_scopes import normalize_control_scopes
from cptr.utils.db import get_db, init_db

BOOTSTRAP_SCOPES = ("workspace:read", "task:read", "coding:read", "git:read")


async def provision(user_id: str, token: str) -> None:
    scopes = normalize_control_scopes(BOOTSTRAP_SCOPES)
    digest = hashlib.sha256(token.encode()).hexdigest()
    async with await get_db() as db:
        user = await db.get(User, user_id)
        if user is None or user.role != "user":
            raise ValueError("An existing non-admin active user is required")
        existing = await db.scalar(
            select(ControlApiKey).where(ControlApiKey.user_id == user_id,
                                        ControlApiKey.name == "oneclick-readonly")
        )
        if existing is not None:
            if existing.key_hash != digest or set(existing.scopes) != set(scopes):
                raise ValueError("Existing bootstrap key differs; refusing rotation")
            return
        db.add(ControlApiKey(id=str(uuid.uuid4()), user_id=user_id,
                             name="oneclick-readonly", key_hash=digest,
                             scopes=scopes, created_at=int(time.time())))
        await db.commit()
    clear_api_key_cache()


async def fresh_user(token: str) -> str:
    """Create a dedicated identity only on an empty database; recover by key proof."""
    digest = hashlib.sha256(token.encode()).hexdigest()
    async with await get_db() as db:
        existing = await db.scalar(select(Auth).where(Auth.username == "cptr-oneclick"))
        if existing is not None:
            user = await db.get(User, existing.user_id)
            key = await db.scalar(select(ControlApiKey).where(
                ControlApiKey.user_id == existing.user_id,
                ControlApiKey.name == "oneclick-readonly"))
            if user is None or user.role != "user" or key is None or key.key_hash != digest:
                raise ValueError("Existing identity cannot be recovered with staged credential")
            if set(key.scopes) != set(normalize_control_scopes(BOOTSTRAP_SCOPES)):
                raise ValueError("Existing identity scopes differ")
            return str(user.id)
        if await db.scalar(select(User.id).limit(1)) is not None:
            raise ValueError("Fresh initialization requires an empty user database")
        user = User(id=str(uuid.uuid4()), role="user", display_name="CPTR service",
                    created_at=int(time.time()))
        db.add(user)
        await db.flush()
        password = bcrypt.hashpw(secrets.token_urlsafe(32).encode(), bcrypt.gensalt()).decode()
        db.add(Auth(user_id=user.id, username="cptr-oneclick", password=password))
        db.add(ControlApiKey(id=str(uuid.uuid4()), user_id=user.id,
                             name="oneclick-readonly", key_hash=digest,
                             scopes=normalize_control_scopes(BOOTSTRAP_SCOPES),
                             created_at=int(time.time())))
        await db.commit()
        clear_api_key_cache()
        return str(user.id)


async def run(user_id: str | None, output: str) -> None:
    if os.geteuid() == 0:
        raise ValueError("Run as the backend service account, not root")
    await init_db()
    token = load_or_create_token(output)
    if user_id is None:
        await fresh_user(token)
    else:
        await provision(user_id, token)


def load_or_create_token(output: str) -> str:
    """Recover a previously staged credential without rotating it."""
    try:
        fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        fd = os.open(output, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "r") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
                raise ValueError("Unsafe credential file")
            value = stream.read(256)
        match = re.fullmatch(r"CPTR_API_TOKEN=([A-Za-z0-9_-]{64})\n", value)
        if match is None:
            raise ValueError("Invalid staged credential; manual recovery required")
        return match.group(1)
    token = secrets.token_urlsafe(48)
    with os.fdopen(fd, "w") as stream:
        stream.write("CPTR_API_TOKEN=" + token + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    return token


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--user-id")
    mode.add_argument("--fresh", action="store_true")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    asyncio.run(run(args.user_id, args.output))


if __name__ == "__main__":
    main()
