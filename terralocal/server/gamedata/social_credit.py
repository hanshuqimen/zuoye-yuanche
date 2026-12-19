"""Explicit ordinary-support daily credit constants, not storefront supply."""

POLICY = "cn-support-credit-clear-and-daily-claim-v1"
KEYS = {"useAssistSocialPt", "useAssistSocialPtMaxCount", "assistBeUsedSocialPt", "creditLimit"}


def rules(data):
    if data is None or not (KEYS - {"creditLimit"}) & data.constants.keys():
        return None
    constants = data.constants
    if not KEYS <= constants.keys():
        raise ValueError("助战信用常量缺失，不能使用默认值")
    own, maximum, provided, limit = (constants[k] for k in (
        "useAssistSocialPt", "useAssistSocialPtMaxCount", "assistBeUsedSocialPt", "creditLimit"))
    if (type(own) is not int or not 0 < own <= 10000 or type(maximum) is not int or maximum != 1
            or type(provided) is not dict or set(provided) != {"1"}
            or type(provided["1"]) is not int or not 0 < provided["1"] <= 10000
            or type(limit) is not int or not 0 < limit <= 2_000_000_000
            or data.item("SOCIAL_PT").get("itemType") != "SOCIAL_PT"):
        raise ValueError("助战信用常量或物品定义超出已验证合同")
    return {"policy": POLICY, "data_hash": data.manifest["hash"], "use": own,
            "use_max": maximum, "provided": provided["1"], "provided_max": 1, "limit": limit}
