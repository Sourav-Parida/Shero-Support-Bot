"""Intent validation at the agent and chat boundaries."""

import pytest

from shero_backend.agents import supervisor
from shero_backend.services import chat_service


@pytest.mark.parametrize("validate", [supervisor._valid_intent, chat_service._valid_intent])
@pytest.mark.parametrize(("value", "expected"), [("faq", "faq"), ("invented", "unknown"), (None, "unknown")])
def test_validate_intent(validate, value, expected):
    assert validate(value) == expected
