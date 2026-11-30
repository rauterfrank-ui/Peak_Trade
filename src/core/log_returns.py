"""Log returns for an ordered price series."""

import numpy as np
import pandas as pd


def compute_log_returns(prices: pd.Series) -> pd.Series:
    """Berechnet Log-Returns aus einer Preisreihe."""
    return np.log(prices / prices.shift(1))
