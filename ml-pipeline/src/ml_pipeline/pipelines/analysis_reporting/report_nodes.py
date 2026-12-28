"""보고서 4~6절: 개선 비교·검토용 표·비용 시나리오·최종 설명서를 만든다.
사람의 판정은 자동 생성하지 않는다. 추천 답장은 사장님이 확인하고 빈칸을 채운 뒤 사용한다."""
import hashlib

import numpy as np
import pandas as pd

from ml_pipeline.reporting import bar_picture, image_bytes, plotting


def create_research_report(eda, comparison, ablation, importance, test, build, cache, thresholds, metrics, category_rates, config):
    """[보고서 노드] 실제 산출물로 최종 Markdown·그림·검토표를 만든다.
    입력: 전체 EDA, 모델 비교/특징 실험, 서비스 LGB 테스트 결과, 비용 가정.
    출력: research 보고서 묶음. 기존 보고서의 95%·86% 같은 수치를 복사하지 않는다.
    검토표는 임의 추출한 채택 표본과 정답/오답 진단 표본을 구별한다.
    정밀도는 의도 일치 기준이며, 사람이 답변을 검토한 정확도는 아직 미평가다."""
    threshold = thresholds["methods"]["lightgbm"]["threshold"]
    accepted = test["keep"].to_numpy(dtype=bool) & (test["p"].to_numpy() >= threshold) if threshold is not None else np.zeros(len(test), bool)
    selected = test.loc[accepted].copy()
    selected["cache_intent"] = cache["intent"].to_numpy()[selected["cache_row"].to_numpy(dtype=int)]
    selected["review_id"] = [hashlib.sha256(f"{row.consult_id}|{row.seq}|{row.text}|{row.reply1}".encode()).hexdigest()[:24] for row in selected.itertuples()]
    selected["judgment"], selected["reviewer"], selected["comment"] = "", "", ""
    columns = ["review_id", "consult_id", "seq", "category", "text", "intent", "cache_intent", "rep_text", "reply1", "reply", "sim", "p", "y", "judgment", "reviewer", "comment"]
    review = selected.sample(n=min(len(selected), config["review_sample_size"]), random_state=config["seed"])[columns].assign(review_group="random_accepted")
    diagnostics = []
    for label, group in selected.groupby("y"):
        diagnostics.append(group.sample(n=min(len(group), config["diagnostic_sample_per_label"]), random_state=config["seed"])[columns].assign(review_group=f"label_{int(label)}_diagnostic"))
    diagnostic = pd.concat(diagnostics, ignore_index=True) if diagnostics else pd.DataFrame(columns=[*columns, "review_group"])
    # 0.65 원문 기준은 현재 캐시 위에서 다시 잰 참고값이다. 0.8 후보 필터를 적용하지 않는다.
    baseline = []
    for value in config["similarity_baselines"]:
        hit = test["sim"].to_numpy() >= value
        baseline.append({"method": "similarity_diagnostic", "threshold": value, "hits": int(hit.sum()), "hit_rate": float(hit.mean()),
                         "precision": float(test.loc[hit, "y"].mean()) if hit.any() else None})
    # 정확 일치 비교도 T의 캐시 구성 표만 사용한다. test의 정답을 조회표에 넣지 않는다.
    majority = (build.groupby(["norm", "intent"]).size().rename("count").reset_index()
                .sort_values(["count", "intent"], ascending=[False, True]).drop_duplicates("norm").set_index("norm")["intent"])
    exact = test["norm"].map(majority)
    hit = exact.notna()
    baseline.append({"method": "exact_build_lookup", "threshold": None, "hits": int(hit.sum()), "hit_rate": float(hit.mean()),
                     "precision": float(exact[hit].eq(test.loc[hit, "intent"]).mean()) if hit.any() else None})
    baselines = pd.DataFrame(baseline)
    # 토큰/단가를 정하지 않았으면 금액을 추측하지 않고 호출 절감 시나리오만 계산한다.
    hit_rate = metrics["lightgbm"]["hit_rate"]
    saved = config["daily_queries"] * hit_rate * config["days_per_month"]
    amount = None
    pricing_fields = [config[key] for key in ("input_tokens", "output_tokens", "input_price_per_million", "output_price_per_million")]
    if all(value is not None for value in pricing_fields):
        amount = saved * (pricing_fields[0] * pricing_fields[2] + pricing_fields[1] * pricing_fields[3]) / 1_000_000
    cost = {"scenario": "all_cache_hits_replace_one_llm_call", "daily_queries": config["daily_queries"], "days_per_month": config["days_per_month"],
            "hit_rate": hit_rate, "monthly_saved_calls": saved, "pricing": {key: config[key] for key in ("input_tokens", "output_tokens", "input_price_per_million", "output_price_per_million")}, "monthly_gross_saving": amount, "currency": config["currency"],
            "includes_embedding_infrastructure_cost": False, "human_review_status": "pending"}
    files = {"model_compare.csv": comparison, "model_compare_ablation.csv": ablation, "feature_importance.csv": importance,
             "8_category_hit.csv": category_rates, "baselines.csv": baselines, "review_random_accepted.csv": review,
             "review_diagnostics.csv": diagnostic, "cost_scenario.json": cost,
             "model_compare_ablation.png": bar_picture(ablation, "model", "hit_rate_change_pp", "특징 묶음 제거: test 적중률 변화 (%p)"),
             "logistic_coefficients.png": bar_picture(importance.dropna(subset=["logistic_standardized_coefficient"]).sort_values("logistic_standardized_coefficient", key=lambda values: values.abs(), ascending=False), "feature", "logistic_standardized_coefficient", "표준화 LR 계수 (미실행이면 빈 그림)", 33),
             "model_compare.png": bar_picture(comparison, "model", "hit_rate", "val에서 고른 기준의 test 적중률"),
             "feature_importance.png": bar_picture(importance, "feature", "lightgbm_gain_share", "LightGBM 특징 중요도 (모델명은 CSV 참고)", 33),
             "8_category_hit.png": bar_picture(category_rates.sort_values("hit_rate", ascending=False), "category", "hit_rate", "서비스 LGB 업종별 test 적중률")}
    plt = plotting()
    fig, ax = plt.subplots(figsize=(9, 4))
    for y, group in test.groupby("y"):
        ax.hist(group["sim"], bins=np.linspace(0, 1, 51), density=True, alpha=.5, label="same intent" if y else "different intent")
    if thresholds["candidate_similarity"] is not None:
        ax.axvline(thresholds["candidate_similarity"], color="#222222", linestyle="--", label="candidate gate")
    ax.set(title="전체 test 문의의 유사도 분포", xlabel="similarity", ylabel="density")
    ax.legend()
    files["7_similarity.png"] = image_bytes(fig)
    answered_fact = "—" if eda["answered_fact_rate"] is None else f"{eda['answered_fact_rate']:.2%}"
    lines = ["# 파이프라인 실행 결과", "", "MLData/reports/결과정리.md의 방법을 현재 자료에 적용한 실제 산출물이다. 기존 보고서의 숫자를 목표값으로 복사하지 않았다.", "",
             "## 전체 데이터 EDA", "", f"문의 {eda['rows']:,}건 · 상담 {eda['consultations']:,}건 · 업종 {eda['categories']}종.",
             f"의도 {eda['raw_intents']}종 → {eda['clean_intents']}종. 다음 가게 답장 연결 비율 {eda['reply_rate']:.2%}, 사실 포함 비율 {answered_fact}(연결된 답장 기준), {eda['fact_rate']:.2%}(전체 문의 행 기준).",
             f"상위 10개 의도 {eda['top10_intent_share']:.2%}, 상위 50개 {eda['top50_intent_share']:.2%}, 반복 표현 발화 비율 {eda['repeated_utterance_rate']:.2%}.", "",
             "## 모델 비교", "", "모든 단일 모델 학습은 같은 T 내부 상담 해시 90%, 조기 종료는 나머지 10%를 사용한다. 결합 비율·단계 경계·통과선 선택은 val, 최종 평가는 test. AP/AUC는 후보에 한정한다.", "",
             "| 모델 | 기준(val) | 적중률(val) | 적중률(test) | 정밀도(test) | 학습 초 | AP(val) | AP(test) | AUC(test) |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for row in comparison.itertuples():
        values = [row.threshold, row.val_hit_rate, row.hit_rate, row.precision, row.fit_seconds, row.val_candidate_ap, row.candidate_ap, row.candidate_roc_auc]
        formatted = ["—" if pd.isna(value) else f"{value:.4f}" for value in values]
        lines.append(f"| {row.model} | " + " | ".join(formatted) + " |")
    lines += ["", "### 후보 분류 상세", "", "| 모델 | Accuracy | Precision | Recall | F1 | TP | FP | FN | TN |", "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for row in comparison.itertuples():
        values = [row.candidate_accuracy, row.candidate_precision, row.candidate_recall, row.candidate_f1]
        formatted = ["—" if pd.isna(value) else f"{value:.4f}" for value in values]
        lines.append(f"| {row.model} | " + " | ".join(formatted) + f" | {row.tp} | {row.fp} | {row.fn} | {row.tn} |")
    lines += ["", "판단 시간·2차 호출 비율·각 모델 저장 크기는 model_compare.csv에 기록된다. 시간은 특징 준비 후 1회 배치 예측이며 실제 서비스 전체 지연이 아니다.", "", "## 특징 제거 실험", "", "| 제거 | 특징 수 | test 적중률 | 변화 (%p) |", "|---|---:|---:|---:|"]
    for row in ablation.itertuples():
        lines.append(f"| {row.model} | {row.feature_count} | {row.hit_rate:.2%} | {row.hit_rate_change_pp:+.2f} |")
    lines += ["", "## 서비스 모델과 사람 검토", "", f"서비스는 기존 LightGBM을 유지한다. 현재 val 기준: {threshold}. test 적중률 {hit_rate:.2%}.",
              "의도 일치율은 답변의 사실 정확도와 다르다. 사람 검토: 아직 미평가. 과거 Claude의 86%를 사람 검토 점수로 기록하지 않는다.",
              "review_random_accepted.csv의 judgment(O/X), reviewer, comment를 팀원이 채운다. y는 의도 일치 정답이며 사람 판단과 구별한다.",
              "review_diagnostics.csv는 정답/오답을 따로 추출한 진단용이다. 이 표의 O/X 비율로 전체 정확도를 추정하면 안 된다.",
              "업종별 수치는 8_category_hit.csv를 확인한다. 이 test 결과로 대상 업종이나 통과선을 자동 변경하지 않는다.",
              "추천 답장의 {가격}/{날짜}/{숫자}는 사장님이 실제 값으로 채우고 확인한다. 자동 발송하지 않는다.", "",
              "## 비용 시나리오", "", f"하루 {config['daily_queries']:,}건 × 적중률 {hit_rate:.2%} × {config['days_per_month']}일 = 월 {saved:,.1f}회 절감 가능(모든 채택이 LLM 호출 1회를 대체한다는 가정).",
              f"월 총 절감액: {amount if amount is not None else '단가·토큰 수 미입력'} {config['currency']}. 임베딩·운영 비용을 빼기 전 금액이다.", "",
              "## 비교 해석과 한계", "", "유사도 0.65/0.90은 현재 캐시의 참고 실험이며 과거 원문 서비스 재현 수치가 아니다. 정확 일치 표는 T 캐시 구성 표본의 정규화 문장 조회다.",
              "원래 라벨로 만든 별도 캐시를 다시 학습하지 않았으므로 과거 '7% → 16.1%' 개선량을 현재 실험 결과라고 주장하지 않는다.",
              "맥락 의존 문의, 잘못 연결된 화자, 답변 틀의 손상은 별도 검토가 필요하다. val에서 95%라도 test/운영에서 보장되지 않는다."]
    files["결과정리.md"] = "\n".join(lines) + "\n"
    return files
