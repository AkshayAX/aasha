"""SQL filter building (no database needed). The queries themselves run in the stack smoke test."""
import uuid

import pytest
from fastapi import HTTPException

from aasha_common.auth import CurrentUser
from app.main import Filters


def test_filters_bind_every_value_as_a_parameter():
    f = Filters(state="Karnataka'; DROP TABLE issues; --", district=None, city=None, area_id=None,
                category="garbage", days=30, mine=False, user=None)
    assert "DROP" not in f.where
    assert f.params["a_state"].startswith("Karnataka'")
    assert ":i_category_id" in f.where and "make_interval" in f.where


def test_reported_by_me_needs_login():
    with pytest.raises(HTTPException) as exc:
        Filters(mine=True, user=None, state=None, district=None, city=None, area_id=None, category=None, days=None)
    assert exc.value.status_code == 401
    me = CurrentUser(id=uuid.uuid4(), nickname="n", token="t")
    f = Filters(mine=True, user=me, state=None, district=None, city=None, area_id=None, category=None, days=None)
    assert f.params["uid"] == me.id


async def test_health_is_up_without_a_database(client):
    assert (await client.get("/health")).status_code == 200
    assert (await client.get("/ready")).status_code == 503  # no database in unit tests: not ready
