"""Current definition and archive ownership before stage progress is consulted.

M33982 checks the selected source and its owning retro block before asking
whether the player has a stage entry. This object lives for one snapshot or
action; its ownership cache must never survive writes or a transaction.
"""

from functools import cached_property

from terralocal.server.domain.errors import DomainError


class StageAccess:
    def __init__(self, ctx, *, at=None):
        self.ctx = ctx
        self.at = ctx.now if at is None else at

    @cached_property
    def _retro_blocks(self):
        from terralocal.server.domain.retro import unlocked_blocks

        return unlocked_blocks(self.ctx, at=self.at)

    def select(self, stage_id, *, required=False):
        if required:
            self.ctx.data.stage(stage_id)  # Retain the explicit unknown-ID error.
        try:
            selected = self.ctx.data.select_stage(stage_id, self.at)
        except DomainError as error:
            if not required and error.code == "RETRO_DATA_MISSING":
                return None  # Omit an unavailable view; requests still fail explicitly.
            raise
        if selected is None:
            if required:
                raise DomainError("STAGE_NOT_OPEN", "此关卡当前不在开放时间内", 409)
            return None
        if selected.source == "retro_table" and selected.retro_id not in self._retro_blocks:
            if required:
                raise DomainError("RETRO_STAGE_LOCKED", "此常驻归档尚未开放或未解锁", 409)
            return None
        return selected


def battle_definition(ctx, stage_id, *, allow_retro=False):
    selected = StageAccess(ctx).select(stage_id, required=True)
    if selected.source == "retro_table" and not allow_retro:
        # Legacy entry points have no selected-source/fee binding. The matched
        # modern native pipeline opts in after checking the archive flag.
        raise DomainError("RETRO_BATTLE_UNSUPPORTED", "归档战斗结算尚未完成适配，未扣除理智", 501)
    return selected.data
