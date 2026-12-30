"""Component HTTP harness using real storage/auth, without file hashing."""

import hashlib
import secrets
import time
from threading import RLock

from autochess_training_fixture import setup
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.sessions import authenticate_session, receipt_key
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.persistence import models as m
from terralocal.server.protocol.autochess_training import router


class ComponentRuntime:
    """Only request dispatch is isolated; V077 full Runtime is checked separately."""

    protocol_profile = "cn-android-2.7.71"

    def __init__(self, path):
        self.database, self.data = setup(path)
        self.maintenance = RLock()
        self.tokens = {index: secrets.token_hex(24) for index in (1, 2)}
        with self.database.transaction() as session:
            clock = session.get(m.ServerClockState, 1)
            clock.mode, clock.fixed_at = "fixed", 110
            for index, token in self.tokens.items():
                session.add(
                    m.PlayerProfile(
                        account_id=index,
                        nickname="Authored" + str(index),
                        secretary="char_npc",
                        secretary_skin="char_npc#1",
                        registered_at=100,
                        last_online_at=100,
                        flags={"loginTime": 100},
                    )
                )
                session.add(
                    m.LocalSession(
                        account_id=index,
                        kind="game",
                        expires_at=int(time.time()) + 3600,
                        token_hash=hashlib.sha256(token.encode()).hexdigest(),
                    )
                )

    def require_data(self):
        return self.data

    def mutate(self, token, uid, key, operation, payload, action):
        if not key or len(key) > 120:
            raise DomainError("IDEMPOTENCY_REQUIRED", "有效幂等键是必需的", 400)
        with self.maintenance, self.database.transaction() as session:
            account, origin = authenticate_session(session, token, uid)
            ident = receipt_key(origin, operation, key)
            digest = fingerprint({"operation": operation, "payload": payload})
            previous = session.get(m.Receipt, (account.id, ident))
            if previous:
                if previous.request_hash != digest:
                    raise DomainError("IDEMPOTENCY_CONFLICT", "请求冲突", 409)
                return previous.result
            ctx = Context(session, self.data, account.id, local_session=origin)
            result = {**action(ctx), "ts": ctx.now, "playerDataDelta": {"modified": {}, "deleted": {}}}
            session.add(
                m.Receipt(
                    account_id=account.id, key=ident, request_hash=digest, created_at=ctx.now, result=result
                )
            )
            return result

    def client(self):
        app = FastAPI()
        app.include_router(router(self))

        @app.exception_handler(DomainError)
        async def error(_request, failure):
            return JSONResponse({"result": 1, "error": {"code": failure.code}}, status_code=failure.status)

        return TestClient(app)


def headers(runtime, key="start", account=1):
    return {"secret": runtime.tokens[account], "seqnum": key}
