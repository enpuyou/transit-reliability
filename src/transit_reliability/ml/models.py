"""The model families the arrival-time training can use, behind one function.

All three predict the same thing from the same table (lateness in seconds at the target
stop) and are asked to minimise the absolute error, so a difference in the score is a
difference in the model and not in the setup:

- `xgboost`: gradient-boosted trees (the main model).
- `lightgbm`: another implementation of the same idea, grown leaf by leaf, not level by level.
- `mlp`: a small neural network of the kind the Dublin bus paper and Google's BusTr used:
  an embedding (a learned short list of numbers) for each category such as the route,
  then a few layers.
"""

from dataclasses import dataclass
from typing import Any

MODEL_KINDS = ("xgboost", "lightgbm", "mlp")


@dataclass
class Fit:
    """What a fit hands back: test predictions, the number of rounds (trees or epochs) kept and each
    feature's share of importance (empty for the neural network, which has no such thing)."""

    pred: Any
    rounds: int
    importance: list[float]


def fit_predict(
    kind: str, x_train: Any, y_train: Any, x_valid: Any, y_valid: Any, x_test: Any, seed: int
) -> Fit:
    if kind == "xgboost":
        return _xgboost(x_train, y_train, x_valid, y_valid, x_test, seed)
    if kind == "lightgbm":
        return _lightgbm(x_train, y_train, x_valid, y_valid, x_test, seed)
    if kind == "mlp":
        return _mlp(x_train, y_train, x_valid, y_valid, x_test, seed)
    raise ValueError(f"unknown model kind {kind!r}; choose from {MODEL_KINDS}")


def _xgboost(x_train: Any, y_train: Any, x_valid: Any, y_valid: Any, x_test: Any, seed: int) -> Fit:
    import xgboost as xgb

    model = xgb.XGBRegressor(
        objective="reg:absoluteerror",  # median-style: a few very late buses do not dominate
        n_estimators=1500,
        learning_rate=0.05,
        max_depth=8,
        min_child_weight=50,
        subsample=0.8,
        colsample_bytree=0.8,
        tree_method="hist",
        enable_categorical=True,
        early_stopping_rounds=30,
        n_jobs=-1,
        random_state=seed,
    )
    model.fit(x_train, y_train, eval_set=[(x_valid, y_valid)], verbose=50)
    rounds = int(model.best_iteration) + 1
    print(f"stopped at {rounds} trees")
    return Fit(model.predict(x_test), rounds, [float(v) for v in model.feature_importances_])


def _lightgbm(
    x_train: Any, y_train: Any, x_valid: Any, y_valid: Any, x_test: Any, seed: int
) -> Fit:
    import lightgbm as lgb

    model = lgb.LGBMRegressor(
        objective="l1",  # the same absolute-error goal as the XGBoost run
        n_estimators=1500,
        learning_rate=0.05,
        num_leaves=255,  # about what depth 8 allows in XGBoost
        max_depth=8,
        min_child_samples=50,
        subsample=0.8,
        subsample_freq=1,
        colsample_bytree=0.8,
        importance_type="gain",
        n_jobs=-1,
        random_state=seed,
        verbose=-1,
    )
    model.fit(
        x_train,
        y_train,
        eval_set=[(x_valid, y_valid)],
        eval_metric="l1",
        callbacks=[lgb.early_stopping(30, verbose=False), lgb.log_evaluation(50)],
    )
    rounds = int(model.best_iteration_)
    print(f"stopped at {rounds} trees")
    gain = [float(v) for v in model.feature_importances_]
    total = sum(gain) or 1.0
    return Fit(model.predict(x_test, num_iteration=rounds), rounds, [g / total for g in gain])


def _mlp(x_train: Any, y_train: Any, x_valid: Any, y_valid: Any, x_test: Any, seed: int) -> Fit:
    import numpy as np
    import torch

    torch.manual_seed(seed)
    np.random.seed(seed)
    torch.set_num_threads(4)
    cat_cols = [c for c in x_train.columns if str(x_train[c].dtype) == "category"]
    num_cols = [c for c in x_train.columns if c not in cat_cols]

    train_num = x_train[num_cols].to_numpy(dtype="float32")
    median = np.nanmedian(train_num, axis=0)
    median = np.where(np.isnan(median), 0.0, median).astype("float32")
    has_gap = np.isnan(train_num).any(axis=0)  # these columns also get a "was missing" flag
    filled = np.where(np.isnan(train_num), median, train_num)
    mean, spread = filled.mean(axis=0), filled.std(axis=0)
    spread = np.where(spread < 1e-6, 1.0, spread).astype("float32")

    def numbers(x: Any) -> Any:
        raw = x[num_cols].to_numpy(dtype="float32")
        gap = np.isnan(raw)
        scaled = np.clip((np.where(gap, median, raw) - mean) / spread, -10.0, 10.0)
        return np.concatenate([scaled, gap[:, has_gap].astype("float32")], axis=1).astype("float32")

    def codes(x: Any) -> Any:  # 0 means missing or never seen in training
        return np.stack([x[c].cat.codes.to_numpy() + 1 for c in cat_cols], axis=1).astype("int64")

    sizes = [len(x_train[c].cat.categories) + 1 for c in cat_cols]
    dims = [min(16, (n + 1) // 2) for n in sizes]
    n_in = train_num.shape[1] + int(has_gap.sum()) + sum(dims)

    class Net(torch.nn.Module):  # type: ignore[misc]
        def __init__(self) -> None:
            super().__init__()
            self.emb = torch.nn.ModuleList(
                torch.nn.Embedding(n, d) for n, d in zip(sizes, dims, strict=True)
            )
            self.layers = torch.nn.Sequential(
                torch.nn.Linear(n_in, 256),
                torch.nn.ReLU(),
                torch.nn.Linear(256, 128),
                torch.nn.ReLU(),
                torch.nn.Linear(128, 64),
                torch.nn.ReLU(),
                torch.nn.Linear(64, 1),
            )

        def forward(self, num: Any, cat: Any) -> Any:
            parts = [num] + [e(cat[:, i]) for i, e in enumerate(self.emb)]
            return self.layers(torch.cat(parts, dim=1)).squeeze(1)

    scale = 100.0  # seconds per unit, so the target is near 1
    tensors = {
        k: (torch.from_numpy(numbers(x)), torch.from_numpy(codes(x)))
        for k, x in (("train", x_train), ("valid", x_valid), ("test", x_test))
    }
    y_tr = torch.from_numpy(np.asarray(y_train, dtype="float32") / scale)
    y_va = np.asarray(y_valid, dtype="float32")

    def predict(key: str) -> Any:
        net.eval()
        num, cat = tensors[key]
        with torch.no_grad():
            out = [net(num[i : i + 65536], cat[i : i + 65536]) for i in range(0, len(num), 65536)]
        net.train()
        return torch.cat(out).numpy() * scale

    net = Net()
    opt = torch.optim.Adam(net.parameters(), lr=2e-3)
    loss_fn = torch.nn.L1Loss()
    num_tr, cat_tr = tensors["train"]
    best, best_state, best_epoch, waited = float("inf"), None, 0, 0
    for epoch in range(1, 21):
        order = torch.randperm(len(num_tr))
        for i in range(0, len(order), 4096):
            idx = order[i : i + 4096]
            opt.zero_grad()
            loss_fn(net(num_tr[idx], cat_tr[idx]), y_tr[idx]).backward()
            opt.step()
        valid_mae = float(np.abs(predict("valid") - y_va).mean())
        print(f"epoch {epoch}: tuning-days average miss {valid_mae:.2f} s")
        if valid_mae < best - 0.01:
            best, best_epoch, waited = valid_mae, epoch, 0
            best_state = {k: v.clone() for k, v in net.state_dict().items()}
        else:
            waited += 1
            if waited >= 3:
                break
    net.load_state_dict(best_state)
    print(f"kept epoch {best_epoch}")
    return Fit(predict("test"), best_epoch, [])
