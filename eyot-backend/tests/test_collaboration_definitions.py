"""Scheduling inputs reject ambiguous actions before any persistence."""

import pytest
from pydantic import ValidationError

from app.schemas.collaboration import ScheduleAction, validate_cron, validate_timezone


@pytest.mark.parametrize("value", ["not cron", "* * * * * *", "0 0 30 2 *"])
def test_invalid_or_unreachable_cron_is_rejected(value):
    with pytest.raises(ValueError):
        validate_cron(value)


def test_timezone_and_action_are_explicit():
    assert validate_timezone("Asia/Shanghai") == "Asia/Shanghai"
    with pytest.raises(ValueError):
        validate_timezone("not/a-timezone")
    for value in ({}, {"text": "work", "delivery_mode": "silent"},
                  {"text": "work", "command": "arbitrary"}):
        with pytest.raises(ValidationError):
            ScheduleAction.model_validate(value)
