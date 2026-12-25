"""Offline initialization and least-privilege key provisioning for an existing user."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import os
import secrets
import time
import uuid

from sqlalchemy import select

from cptr.models import ControlApiKey, User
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


async def run(user_id: str, output: str) -> None:
    if os.geteuid() == 0:
        raise ValueError("Run as the backend service account, not root")
    await init_db()
    # Exclusive creation prevents replacing any existing credential.
    fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    token = secrets.token_urlsafe(48)
    with os.fdopen(fd, "w") as stream:
        stream.write("CPTR_API_TOKEN=" + token + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    # Retain the private credential on failure for explicit operator recovery.
    await provision(user_id, token)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user-id", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    asyncio.run(run(args.user_id, args.output))


if __name__ == "__main__":
    main()
