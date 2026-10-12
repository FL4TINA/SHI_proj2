"""4단계: A(BGE + LightGBM 설정1), B(BGE+E5 + 0.5 LightGBM 설정2 + 0.5 CatBoost 설정0)를 보고서 잠금 설정으로 재학습.
fit으로 학습, stop으로 조기 종료. 모든 역할의 점수를 저장한다."""
from common import *
import joblib, lightgbm as lgb
from catboost import CatBoostClassifier
from sklearn.metrics import average_precision_score
BASE = dict(learning_rate=0.05, subsample=0.8, subsample_freq=1, colsample_bytree=0.8, n_jobs=2, random_state=42, verbose=-1, n_estimators=2000)
def lgbm(F, params):
    fit, stop = F[F.role == "fit"], F[F.role == "stop"]
    m = lgb.LGBMClassifier(**BASE, **params, metric="average_precision")
    m.fit(fit[FEATURES], fit.y, eval_set=[(stop[FEATURES], stop.y)], callbacks=[lgb.early_stopping(100, verbose=False)])
    return m, m.predict_proba(F[FEATURES])[:, 1]
def catb(F, params):
    fit, stop = F[F.role == "fit"], F[F.role == "stop"]
    m = CatBoostClassifier(iterations=1500, learning_rate=0.05, grow_policy="Depthwise", bootstrap_type="Bernoulli", subsample=0.8, rsm=0.8,
                           thread_count=2, random_seed=42, loss_function="Logloss", od_type="Iter", od_wait=100, use_best_model=True, verbose=False, **params)
    m.fit(fit[FEATURES], fit.y, eval_set=(stop[FEATURES], stop.y))
    return m, m.predict_proba(F[FEATURES])[:, 1]
rows = []
Fb = pd.read_parquet(W / "feat_bge.parquet")
mA, pA = lgbm(Fb, dict(num_leaves=31, min_child_samples=100, reg_lambda=5.0, reg_alpha=0.0))
joblib.dump(mA, W / "model_A_lgbm.pkl"); rows.append(("A LightGBM 설정1", mA.best_iteration_))
Fe = pd.read_parquet(W / "feat_bge_e5.parquet")
mB1, pB1 = lgbm(Fe, dict(num_leaves=127, min_child_samples=20, reg_lambda=0.0, reg_alpha=0.0))
mB2, pB2 = catb(Fe, dict(depth=6, min_data_in_leaf=50, l2_leaf_reg=3.0))
joblib.dump(mB1, W / "model_B_lgbm.pkl"); mB2.save_model(str(W / "model_B_catboost.cbm"))
rows += [("B LightGBM 설정2", mB1.best_iteration_), ("B CatBoost 설정0", mB2.get_best_iteration())]
pd.DataFrame({"qa_id": Fb.qa_id, "role": Fb.role, "y": Fb.y, "A": pA}).to_parquet(W / "scores_A.parquet", index=False)
pd.DataFrame({"qa_id": Fe.qa_id, "role": Fe.role, "y": Fe.y, "B_lgbm": pB1, "B_cat": pB2, "B": 0.5 * pB1 + 0.5 * pB2}).to_parquet(W / "scores_B.parquet", index=False)
for n, it in rows: log(n, "best iteration", it)
for nm, F, p in [("A", Fb, pA), ("B", Fe, 0.5 * pB1 + 0.5 * pB2)]:
    for r in ["fit", "stop", "tune"]:
        m = (F.role == r).to_numpy(); log(nm, r, "AP", round(average_precision_score(F.y[m], p[m]), 4))
