"""Server-priced native voucher/orundum payments; a declaration is never a price."""

from terralocal.server.domain.errors import DomainError


def charge(ctx, count: int, mode: int, *, classic: bool, price: int,
           item_id: str | None = None, items: list | None = None, pool_id=None, pool=None) -> None:
    if type(mode) is not int or count not in {1, 10}:
        raise DomainError("INVALID_GACHA_PAYMENT", "寻访次数或支付类型无效")
    if item_id is not None:
        if mode != 4 or count != 1 or not item_id or items is not None or pool is None:
            raise DomainError("INVALID_GACHA_PAYMENT", "专用单抽券需要明确本期物品和支付类型")
        from terralocal.server.domain.timed_gacha_vouchers import payment

        payment(ctx, item_id, pool_id=pool_id, pool=pool, count=1)
        cost = [{"id": item_id, "count": 1}]
    elif mode == 9:
        if count != 10 or not items or len(items) > 5:
            raise DomainError("INVALID_GACHA_PAYMENT", "组合支付需要十连及有效明细")
        # The frozen client sends Combine even when the entire ten-pull is
        # paid with one ten-pull voucher. Its count is one item, worth ten draws.
        allowed = {"7003": (1, 1, "TKT_GACHA"), "4003": (price, 1, "DIAMOND_SHD"),
                   "7004": (1, 10, "TKT_GACHA_10")}
        if classic:
            allowed["classic_gacha"] = (1, 1, "CLASSIC_TKT_GACHA")
            allowed["classic_gacha_10"] = (1, 10, "CLASSIC_TKT_GACHA_10")
        cost, units = [], 0
        seen = set()
        for entry in items:
            item, quantity = entry.get("id"), entry.get("count")
            if item not in allowed and pool is not None:
                from terralocal.server.domain.timed_gacha_vouchers import payment

                allowed[item] = payment(ctx, item, pool_id=pool_id, pool=pool, count=count)
            if (item not in allowed or item in seen or type(quantity) is not int or quantity <= 0):
                raise DomainError("INVALID_GACHA_PAYMENT", "组合支付包含非法或重复项目")
            multiplier, draws, kind = allowed[item]
            if quantity % multiplier or ctx.data.item(item)["itemType"] != kind:
                raise DomainError("INVALID_GACHA_PAYMENT", "支付数量或币种与寻访价格不符")
            units += quantity // multiplier * draws
            cost.append({"id": item, "count": quantity})
            seen.add(item)
        if units != count:
            raise DomainError("INVALID_GACHA_PAYMENT", "组合支付不能覆盖本次十连")
    else:
        if items:
            raise DomainError("INVALID_GACHA_PAYMENT", "此支付方式不能包含组合明细")
        modes = {0: ("4003", price * count, "DIAMOND_SHD")}
        if count == 1:
            modes[1] = ("7003", 1, "TKT_GACHA")
            if classic:
                modes[6] = ("classic_gacha", 1, "CLASSIC_TKT_GACHA")
        else:
            modes[2] = ("7004", 1, "TKT_GACHA_10")
            modes[5] = ("7003", 10, "TKT_GACHA")
            if classic:
                modes[7] = ("classic_gacha_10", 1, "CLASSIC_TKT_GACHA_10")
                modes[8] = ("classic_gacha", 10, "CLASSIC_TKT_GACHA")
        if mode not in modes:
            raise DomainError("INVALID_GACHA_PAYMENT", "此卡池不能使用所选支付方式")
        item, quantity, kind = modes[mode]
        if ctx.data.item(item)["itemType"] != kind:
            raise DomainError("GAMEDATA_INVALID", "寻访支付物品类型不匹配", 503)
        cost = [{"id": item, "count": quantity}]
    ctx.consume(cost)
