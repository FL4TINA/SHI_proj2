"""
This is a boilerplate pipeline 'causal_analysis'
generated using Kedro 0.19.15
"""

import logging

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
from statsmodels.stats.multitest import multipletests

logger = logging.getLogger(__name__)

plt.rcParams["font.family"] = "NanumGothic"
plt.rcParams["axes.unicode_minus"] = False

INK, MUTED, GRID, SURFACE = "#2b2b29", "#6b6b66", "#e4e3df", "#fcfcfb"
ARM_COLORS = {"GPTBase": "#2a78d6", "GPTTutor": "#eb6834"}


def _regression_sample(df: pd.DataFrame) -> pd.DataFrame:
    # 저자 주 회귀와 같이 이전 성적·채점자 결측 행을 뺀다.
    return df.dropna(subset=["gpa_prev", "Grader"]).copy()


def _fit(formula: str, df: pd.DataFrame, cluster_column: str):
    clusters = df[cluster_column].astype("category").cat.codes
    return smf.ols(formula, df).fit(cov_type="cluster", cov_kwds={"groups": clusters})


def estimate_treatment_effects(df: pd.DataFrame, params: dict) -> pd.DataFrame:
    data = _regression_sample(df)
    treatments = params["treatments"]
    rows = []
    for outcome, outcome_name in params["outcomes"].items():
        result = _fit(f"{outcome} ~ {' + '.join(treatments)} + {params['controls']}", data, params["cluster_column"])
        control_mean = data.loc[data["Treatment arm"] == "control", outcome].mean()
        ci = result.conf_int()
        for treatment, treatment_name in treatments.items():
            rows.append({
                "outcome": outcome,
                "결과": outcome_name,
                "집단": treatment_name,
                "효과": result.params[treatment],
                "CI_하한": ci.loc[treatment, 0],
                "CI_상한": ci.loc[treatment, 1],
                "p값": result.pvalues[treatment],
                "대조군_평균": control_mean,
                "효과_퍼센트": 100 * result.params[treatment] / control_mean,
                "CI_하한_퍼센트": 100 * ci.loc[treatment, 0] / control_mean,
                "CI_상한_퍼센트": 100 * ci.loc[treatment, 1] / control_mean,
                "관측수": int(result.nobs),
                "클러스터수": int(data[params["cluster_column"]].nunique()),
            })
    effects = pd.DataFrame(rows)
    logger.info("실험 효과:\n%s", effects[["결과", "집단", "효과_퍼센트", "p값"]].round(3).to_string(index=False))
    return effects.round(4)


def plot_treatment_effects(effects: pd.DataFrame, params: dict) -> plt.Figure:
    outcomes = list(params["outcomes"].values())
    treatments = list(params["treatments"].items())
    fig, ax = plt.subplots(figsize=(8, 4.2))
    fig.patch.set_facecolor(SURFACE)
    ax.set_facecolor(SURFACE)

    height = 0.34
    for i, (treatment, name) in enumerate(treatments):
        part = effects.set_index("결과").loc[outcomes]
        part = part[part["집단"] == name]
        y = np.arange(len(outcomes)) + (i - 0.5) * (height + 0.04)
        ax.barh(y, part["효과_퍼센트"], height=height, color=ARM_COLORS[treatment], label=name, zorder=2)
        ax.errorbar(
            part["효과_퍼센트"], y,
            xerr=[part["효과_퍼센트"] - part["CI_하한_퍼센트"], part["CI_상한_퍼센트"] - part["효과_퍼센트"]],
            fmt="none", ecolor=INK, elinewidth=1.2, capsize=3, zorder=3,
        )
        # 값 라벨은 신뢰구간 끝 바깥에 둔다.
        for yy, v, lo, hi, p in zip(y, part["효과_퍼센트"], part["CI_하한_퍼센트"], part["CI_상한_퍼센트"], part["p값"]):
            label = f"{v:+.0f}%" + ("" if p < 0.05 else " (유의하지 않음)")
            ax.text(hi + 3, yy, label, va="center", ha="left", fontsize=9, color=INK)

    ax.axvline(0, color=MUTED, linewidth=1, zorder=1)
    ax.set_yticks(np.arange(len(outcomes)))
    ax.set_yticklabels(outcomes, color=INK)
    ax.invert_yaxis()
    ax.set_xlabel("대조군(AI 없음) 대비 변화 (%) · 막대 끝 선 = 95% 신뢰구간", color=MUTED)
    ax.grid(axis="x", color=GRID, zorder=0)
    ax.tick_params(colors=MUTED, length=0)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    lo = min(effects["CI_하한_퍼센트"].min(), 0)
    ax.set_xlim(lo - 25, effects["CI_상한_퍼센트"].max() + 35)
    ax.legend(frameon=False, loc="lower right", labelcolor=INK)
    ax.set_title("AI 사용이 연습·시험 점수에 미친 효과 (무작위 실험)", loc="left", color=INK, fontsize=12)
    fig.tight_layout()
    return fig


def estimate_heterogeneous_effects(df: pd.DataFrame, params: dict) -> pd.DataFrame:
    """실험 효과가 학생 특성에 따라 달라지는지 (시험 점수 기준, 상호작용 항)."""
    data = _regression_sample(df)
    treatments = params["treatments"]
    rows = []
    for moderator, moderator_name in params["moderators"].items():
        sample = data.dropna(subset=[moderator])
        formula = f"Part3Tot ~ ({' + '.join(treatments)}) * {moderator} + {params['controls']}"
        result = _fit(formula, sample, params["cluster_column"])
        for treatment, treatment_name in treatments.items():
            term = f"{treatment}:{moderator}"
            rows.append({
                "특성": moderator_name,
                "집단": treatment_name,
                "상호작용_계수": result.params[term],
                "p값": result.pvalues[term],
            })
    table = pd.DataFrame(rows)
    # 10개를 한꺼번에 검정하므로 Holm 보정 p값을 같이 둔다.
    table["p값_Holm보정"] = multipletests(table["p값"], method="holm")[1]
    logger.info("이질적 효과:\n%s", table.round(3).to_string(index=False))
    return table.round(4)


def summarize_group_means(df: pd.DataFrame) -> pd.DataFrame:
    data = _regression_sample(df)
    data["이전성적"] = np.where(data["gpa_prev"] >= data["gpa_prev"].median(), "상위 50%", "하위 50%")
    frames = []
    for by, name in [("Session", "회차"), ("이전성적", "이전성적")]:
        table = data.groupby([by, "Treatment arm"])[["Part2Tot", "Part3Tot"]].mean().reset_index()
        table.insert(0, "구분", name)
        frames.append(table.rename(columns={by: "값"}).astype({"값": str}))
    return pd.concat(frames).round(4)
