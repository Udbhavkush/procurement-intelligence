"""Models that estimate how long a tender takes, as a low, typical and high number of days."""

from dataclasses import dataclass, field

import lightgbm as lgb
import numpy as np
import pandas as pd
from lifelines import LogNormalAFTFitter

from . import features

QUANTILES = (0.1, 0.5, 0.9)
TARGET_COVERAGE = QUANTILES[-1] - QUANTILES[0]
MIN_EXAMPLES = 20
GROUP = ["method", "procurement_group"]
AFT_CATEGORIES = ["method", "procurement_group", "region", "lending_instrument"]


def log_days(tenders: pd.DataFrame) -> np.ndarray:
    return np.log1p(tenders["duration_days"].to_numpy(dtype=float))


class Baseline:
    """Past durations for the same method and category: the bar any model has to clear."""

    def fit(self, x: pd.DataFrame, y: np.ndarray) -> "Baseline":
        frame = x[GROUP].assign(y=y)
        groups = frame.groupby(GROUP)["y"]
        table = groups.quantile(list(QUANTILES)).unstack()
        self.table = table[groups.size() >= MIN_EXAMPLES]
        self.overall = np.quantile(y, QUANTILES)
        return self

    def predict(self, x: pd.DataFrame) -> np.ndarray:
        found = self.table.reindex(pd.MultiIndex.from_frame(x[GROUP])).to_numpy()
        return np.where(np.isnan(found), self.overall, found)

    def contributions(self, x: pd.DataFrame) -> pd.DataFrame:
        return pd.DataFrame(index=x.index)


class BoostedTrees:
    PARAMS = {
        "n_estimators": 400,
        "learning_rate": 0.03,
        "num_leaves": 7,
        "min_child_samples": 30,
        "subsample": 0.8,
        "subsample_freq": 1,
        "colsample_bytree": 0.7,
        "reg_lambda": 5,
        "cat_smooth": 20,
        "random_state": 0,
        "num_threads": 4,
        "verbose": -1,
    }

    def _prepare(self, x: pd.DataFrame) -> pd.DataFrame:
        coded = {c: pd.Categorical(x[c], self.categories[c]) for c in features.CATEGORICAL}
        return x.assign(**coded)

    def fit(self, x: pd.DataFrame, y: np.ndarray) -> "BoostedTrees":
        self.categories = {c: sorted(x[c].unique()) for c in features.CATEGORICAL}
        ready = self._prepare(x)
        self.models = [
            lgb.LGBMRegressor(objective="quantile", alpha=q, **self.PARAMS).fit(ready, y)
            for q in QUANTILES
        ]
        return self

    def predict(self, x: pd.DataFrame) -> np.ndarray:
        ready = self._prepare(x)
        # The three quantiles are fitted separately and can cross.
        return np.sort(np.column_stack([m.predict(ready) for m in self.models]), axis=1)

    def contributions(self, x: pd.DataFrame) -> pd.DataFrame:
        values = self.models[1].predict(self._prepare(x), pred_contrib=True)
        return pd.DataFrame(values[:, :-1], columns=x.columns, index=x.index)


class Survival:
    """Log-normal accelerated failure time model."""

    def _numbers(self, x: pd.DataFrame) -> pd.DataFrame:
        return x.drop(columns=features.CATEGORICAL).astype(float)

    def _design(self, x: pd.DataFrame) -> pd.DataFrame:
        dummies = pd.get_dummies(x[AFT_CATEGORIES].astype(str), dtype=float)
        numbers = (self._numbers(x).fillna(self.median) - self.mean) / self.scale
        return pd.concat(
            [dummies.reindex(columns=self.columns, fill_value=0.0), numbers.clip(-4, 4)], axis=1
        )

    def fit(self, x: pd.DataFrame, y: np.ndarray) -> "Survival":
        numbers = self._numbers(x)
        self.median = numbers.median().fillna(0)
        self.mean = numbers.mean().fillna(0)
        self.scale = numbers.std().fillna(0) + 1e-9
        dummies = pd.get_dummies(x[AFT_CATEGORIES].astype(str), dtype=float)
        self.columns = dummies.columns[dummies.mean() > 0.02]
        design = self._design(x).assign(days=np.expm1(y))
        self.model = LogNormalAFTFitter(penalizer=0.05).fit(design, "days")
        return self

    def predict(self, x: pd.DataFrame) -> np.ndarray:
        design = self._design(x)
        # lifelines asks for the share still running, the reverse of a quantile.
        days = [self.model.predict_percentile(design, p=1 - q).to_numpy() for q in QUANTILES]
        return np.log1p(np.column_stack(days))

    def contributions(self, x: pd.DataFrame) -> pd.DataFrame:
        design = self._design(x)
        effects = design * self.model.params_["mu_"].reindex(design.columns)
        for category in AFT_CATEGORIES:
            columns = [c for c in effects if c.startswith(f"{category}_")]
            total = effects[columns].sum(axis=1)
            effects = effects.drop(columns=columns).assign(**{category: total})
        return effects


ESTIMATORS = {"baseline": Baseline, "boosted_trees": BoostedTrees, "survival": Survival}


@dataclass
class DurationModel:
    """An estimator with the history it needs and a range adjusted to be honest."""

    kind: str
    maturity_days: int
    governance: pd.DataFrame
    past: pd.DataFrame = field(default=None, repr=False)
    margin: float = 0.0

    def fit(self, tenders: pd.DataFrame, as_of: pd.Timestamp) -> "DurationModel":
        self.past = features.finished(tenders, as_of)
        # Among recent notices only the quick ones have finished, which would teach the model
        # that tenders are faster than they are.
        cutoff = as_of - pd.Timedelta(days=self.maturity_days)
        train = self.past[self.past["notice_date"] <= cutoff].sort_values("notice_date")
        x, y = features.build(train, self.past, self.governance), log_days(train)

        # Widen the range until it holds on the newest quarter, using a model that never saw it.
        split = int(len(train) * 0.75)
        trial = ESTIMATORS[self.kind]().fit(x.iloc[:split], y[:split]).predict(x.iloc[split:])
        misses = np.maximum(trial[:, 0] - y[split:], y[split:] - trial[:, 2])
        self.margin = float(np.quantile(misses, TARGET_COVERAGE))

        self.estimator = ESTIMATORS[self.kind]().fit(x, y)
        self.examples = train.groupby(GROUP).size().to_dict()
        self.regions = train.dropna(subset=["region"]).groupby("country_code")["region"].last()
        window = (train["deadline"] - train["notice_date"]).dt.days
        self.typical_window = window.groupby([train[c] for c in GROUP]).median().to_dict()
        return self

    def predict(self, tenders: pd.DataFrame, past: pd.DataFrame | None = None) -> pd.DataFrame:
        x = features.build(tenders, self.past if past is None else past, self.governance)
        low, middle, high = self.estimator.predict(x).T
        low, high = np.minimum(low - self.margin, middle), np.maximum(high + self.margin, middle)
        days = np.expm1(np.column_stack([low, middle, high])).clip(min=1)
        return pd.DataFrame(days, columns=["low", "typical", "high"], index=tenders.index)

    def factors(self, tenders: pd.DataFrame) -> pd.DataFrame:
        """How much each fact lengthens or shortens the estimate, on a log scale."""
        return self.estimator.contributions(features.build(tenders, self.past, self.governance))
