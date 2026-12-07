import pytest

from inventory_agent.stage3_notebook_controls import advance_scenario_clock


@pytest.mark.parametrize("seed", [-1, 2147483648, True, 1.5, "abc"])
def test_clock_seed_rejects_invalid_values_before_database_access(seed):
    with pytest.raises(ValueError, match="message_seed"):
        advance_scenario_clock(1, object(), idempotency_key="not-a-dsn-or-key", message_seed=seed)
