"""Matched fixed cost terms and incomplete rules retain atomic player behavior."""

import pytest
from natural_building_fixture import command, qualify
from test_building_workshop import balance, process
from test_friend_relations import full
from test_social_shop import rows
from workshop_player_fixture import UNIT, make_room, tables
from workshop_processing_fixture import add_buff

from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_workshop as workshop
from terralocal.server.domain import building_workshop_processing as processing


def test_fixed_cost_reduction_and_gold_waiver_reach_real_wallet_and_ap_transaction(tmp_path, monkeypatch):
    values = tables()
    add_buff(values, "workshop-fixed", "副产品的产出概率提升80%，同时心情消耗为2的配方全部-1心情消耗")
    add_buff(values, "gold-free", "减免龙门币消耗")
    values["building_data"]["chars"]["char_staff_third"]["buffChar"].append(
        {"buffData": [{"buffId": "gold-free", "cond": {"phase": 0, "level": 1}}]}
    )
    for person in make_room(tmp_path, values=values):
        command(person.runtime, lambda ctx: ctx.change_item("4001", -ctx.balance("4001")))
        monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
        old = command(person.runtime, manufacture._point)[2]["workers"]["3"]["ap"]
        assert process(person).status_code == 200
        assert balance(person, "4001") == 0
        assert command(person.runtime, manufacture._point)[2]["workers"]["3"]["ap"] == old - UNIT
        record = command(person.runtime, workshop.history)[0]
        assert record.definition["processing"]["unit_ap_cost"] == {"numerator": UNIT, "denominator": 1}
        assert all(entry["id"] != "4001" for entry in record.definition["debits"])


@pytest.mark.parametrize("case", ["insufficient-ap", "tired", "zero-cost", "low-star", "low-room"])
def test_unqualified_or_unverified_requests_leave_every_table_and_randomness_untouched(
    tmp_path, monkeypatch, case
):
    values = tables()
    if case == "zero-cost":
        add_buff(values, "workshop-fixed", "心情消耗为2的配方全部-2心情消耗")
    for person in make_room(
        tmp_path,
        values=values,
        ap=UNIT if case == "insufficient-ap" else 0 if case == "tired" else 24 * UNIT,
        level=1 if case == "low-room" else 3,
    ):
        if case == "low-star":
            qualify(person.runtime, stage="main_00-11", stars=1)
        full(person)
        frozen, draws = rows(person.runtime), []
        monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: draws.append(upper) or 0)
        response = process(person, "high" if case in {"low-star", "low-room"} else "build")
        assert response.status_code == (409 if case in {"low-star", "low-room"} else 501)
        assert rows(person.runtime) == frozen and not draws
