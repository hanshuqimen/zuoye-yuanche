"""Frozen common/V002 mailbox requests and separately typed metadata response."""

from typing import Annotated

from fastapi import APIRouter, Request
from pydantic import Field

from terralocal.server.api.schemas import Command, Identifier
from terralocal.server.domain import mail
from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import NotImplementedFeature
from terralocal.server.domain.sessions import authenticate_session
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.protocol.delta import diff
from terralocal.server.protocol.sync import SyncDataAssembler

MailId = Annotated[int, Field(ge=1, le=2**63 - 1)]
Ids = Annotated[list[MailId], Field(max_length=1000)]


class Meta(Command):
    from_: int = Field(alias="from", ge=0, le=MAX_TIMESTAMP)


class Mailbox(Command):
    mailIdList: Ids | None = None
    sysMailIdList: Ids | None = None
    surveyMailIdList: list[Identifier] | None = Field(default=None, max_length=1000)


class Receive(Command):
    mailId: MailId
    type: int = Field(default=0, ge=0, le=2)


class ReceiveAll(Command):
    mailIdList: Ids | None = None
    sysMailIdList: Ids | None = None


def groups(payload):
    if getattr(payload, "surveyMailIdList", None):
        raise NotImplementedFeature("问卷邮件与外部问卷链接")
    return {mail.PERSON: sorted(set(payload.mailIdList or [])),
            mail.SYSTEM: sorted(set(payload.sysMailIdList or []))}


def router(runtime):
    api = APIRouter()

    def read(request, action, *, delta=False):
        from terralocal.server.main import credentials

        with runtime.maintenance, runtime.database.transaction() as session:
            account, local_session = authenticate_session(session, *credentials(request))
            ctx = Context(session, runtime.require_data(), account.id, local_session=local_session)
            before = SyncDataAssembler(ctx).assemble() if delta else None
            if mail.reconcile(ctx):
                ctx.profile.revision += 1
            result = action(ctx)
            if not delta:
                return result
            after = SyncDataAssembler(ctx).assemble()
            return {"result": 0, **result, "ts": ctx.now, "revision": ctx.profile.revision,
                    "playerDataDelta": diff(before, after)}

    @api.post("/mail/getMetaInfoList")
    def meta(payload: Meta, request: Request):
        # The frozen client supplies its current timestamp. Server time governs
        # delivery/expiry; this client hint is not a creation-time lower bound.
        return read(request, mail.meta)

    @api.post("/mail/listMailBox")
    def mailbox(payload: Mailbox, request: Request):
        selected = groups(payload)
        return read(request, lambda ctx: mail.mailbox(ctx, selected), delta=True)

    def mutate(request, selected, operation, action):
        from terralocal.server.main import credentials

        key = request.headers.get("idempotency-key") or request.headers.get("seqnum", "")
        canonical = {str(kind): ids for kind, ids in selected.items()}
        # A new login may reuse a client sequence for another set of messages.
        scope = operation + ":" + fingerprint(canonical)
        return runtime.mutate(*credentials(request), key, scope, canonical, action, account_scoped=True)

    @api.post("/mail/receiveMail")
    def receive(payload: Receive, request: Request):
        if payload.type == mail.SURVEY:
            raise NotImplementedFeature("问卷邮件领取")
        selected = {payload.type: [payload.mailId]}
        return mutate(request, selected, "mail-native-receive",
                      lambda ctx: {"items": mail.receive(ctx, selected)["items"]})

    @api.post("/mail/receiveAllMail")
    def receive_all(payload: ReceiveAll, request: Request):
        selected = groups(payload)
        return mutate(request, selected, "mail-native-receive-all",
                      lambda ctx: {"items": mail.receive(ctx, selected)["items"]})

    @api.post("/mail/removeAllReceivedMail")
    def remove(payload: Mailbox, request: Request):
        selected = groups(payload)
        return mutate(request, selected, "mail-native-remove", lambda ctx: mail.remove(ctx, selected))

    @api.post("/mailCollection/getList")
    def collection(_payload: Command, request: Request):
        # Collection ownership and unlock sources are separate from received
        # local mail. An empty response would hide the missing implementation.
        raise NotImplementedFeature("收藏邮件的独立解锁与来源")

    return api
