"""Shared test fixtures for trading bot tests."""
import pytest

from tests.helpers import make_trending_df, make_ranging_df


@pytest.fixture
def trending_up_df():
    from data.indicators import add_all_indicators
    df = make_trending_df(250, "up")
    return add_all_indicators(df)

@pytest.fixture
def trending_down_df():
    from data.indicators import add_all_indicators
    df = make_trending_df(250, "down")
    return add_all_indicators(df)

@pytest.fixture
def ranging_df():
    from data.indicators import add_all_indicators
    df = make_ranging_df(250)
    return add_all_indicators(df)
