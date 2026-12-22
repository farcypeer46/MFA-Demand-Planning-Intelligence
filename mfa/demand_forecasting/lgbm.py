"""LightGBM global direct multi-horizon models (ADR-005; eval plan v2.4 14.4 and 14.8).

The point model's objective is a registered property of the model: Tweedie (conditional mean, the `lgbm` reference)
or L1 (conditional median, the `lgbm_median` challenger). Quantile models (q = 0.1, 0.9) give raw interval bounds;
after conformal calibration they are calibrated interval endpoints, not exact conditional quantiles.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import lightgbm as lgb
import numpy as np

from mfa.config import LgbmCfg
from mfa.feature_engineering.build import CATEGORICAL, FEATURES

OBJECTIVES = {"tweedie": "tweedie", "l1": "l1"}


@dataclass
class LgbmModels:
    """Point and (optional) quantile boosters trained at one retrain origin, with their feature list."""

    point: lgb.Booster
    quantiles: dict[float, lgb.Booster]
    origin: int
    features: list[str] = field(default_factory=lambda: list(FEATURES))
    objective: str = "tweedie"
    train_rows: int = 0

    def predict(self, X: np.ndarray) -> tuple[np.ndarray, dict[float, np.ndarray]]:
        """Return (point, {q: raw quantile}) predictions, clipped at zero. No ordering is forced between them."""
        if X.shape[1] != len(self.features):
            raise ValueError(f"feature matrix has {X.shape[1]} columns, model expects {len(self.features)}")
        point = np.maximum(self.point.predict(X), 0.0)
        qs = {q: np.maximum(b.predict(X), 0.0) for q, b in self.quantiles.items()}
        return point, qs


def _params(cfg: LgbmCfg, seed: int, objective: str, alpha: float | None = None) -> dict[str, object]:
    p: dict[str, object] = {
        "objective": objective,
        "num_leaves": cfg.num_leaves,
        "learning_rate": cfg.learning_rate,
        "min_data_in_leaf": cfg.min_data_in_leaf,
        "feature_fraction": cfg.feature_fraction,
        "bagging_fraction": cfg.bagging_fraction,
        "bagging_freq": cfg.bagging_freq,
        "seed": seed,
        "deterministic": True,
        "force_row_wise": True,
        "num_threads": 0,
        "verbosity": -1,
    }
    if objective == "tweedie":
        p["tweedie_variance_power"] = cfg.tweedie_variance_power
    if alpha is not None:
        p["alpha"] = alpha
    return p


def train(
    X: np.ndarray,
    y: np.ndarray,
    cfg: LgbmCfg,
    quantiles: list[float],
    seed: int,
    origin: int,
    features: list[str] | None = None,
    objective: str = "tweedie",
) -> LgbmModels:
    """Train the point model (registered objective) and the quantile models (none if `quantiles` is empty)."""
    names = list(FEATURES if features is None else features)
    if objective not in OBJECTIVES:
        raise ValueError(f"unregistered objective {objective!r}")
    if X.shape[1] != len(names):
        raise ValueError(f"feature matrix has {X.shape[1]} columns, feature list has {len(names)}")
    if not np.isfinite(y).all():
        raise ValueError("training labels must be finite")
    cat_idx = [names.index(c) for c in CATEGORICAL if c in names]

    def fit(params: dict[str, object], rounds: int) -> lgb.Booster:
        ds = lgb.Dataset(X, label=y, feature_name=names, categorical_feature=cat_idx, free_raw_data=False)
        return lgb.train(params, ds, num_boost_round=rounds)

    point = fit(_params(cfg, seed, OBJECTIVES[objective]), cfg.n_estimators)
    qmodels = {q: fit(_params(cfg, seed, "quantile", q), max(100, cfg.n_estimators // 2)) for q in quantiles}
    return LgbmModels(
        point=point, quantiles=qmodels, origin=origin, features=names, objective=objective, train_rows=len(y)
    )
