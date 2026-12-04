import pandas as pd
import pytest

from bpfe.data.simulate import market


@pytest.fixture(scope="session")
def frame() -> pd.DataFrame:
    """A simulated market (structure only; published numbers come from SMARD data)."""
    return market("2023-01-01", "2024-03-31", 15, seed=4)
