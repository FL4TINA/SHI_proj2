"""Additional diagnostics and report content computed from completed experiments."""
from __future__ import annotations
import json
import time
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits
from run_preprocessed_ensembles import OUT,BASE,ROOT,ROUTES,FAMILIES,FEATURES,PARAMS,EXTRA_PARAMS,ENCODERS,specs,predict,combine,csv,save,sha

def pct(x): return '—' if x is None or pd.isna(x) else f'{100*float(x):.2f}%'
def num(x): return f'{int(x):,}'
def dec(x): return '—' if x is None or pd.isna(x) else f'{float(x):.4f}'
def fine(x): return '—' if x is None or pd.isna(x) else f'{float(x):.6f}'

def main():
    assert (OUT/'completed.json').exists()
    lock=json.loads((OUT/'locks/final_selection.json').read_text(encoding='utf-8')); winner=lock['selected']; route=winner['route']
    trials=pd.read_csv(OUT/'classifier_trials.csv'); allcases=pd.read_csv(OUT/'ensemble_trials.csv')
    final=pd.read_csv(OUT/'final_metrics.csv'); sub=pd.read_csv(OUT/'subgroup_metrics.csv'); retrieval=pd.read_csv(OUT/'retrieval_metrics.csv')
    assert len(trials)==144 and len(allcases)==1098
    q=pd.read_parquet(BASE/'data/val_queries.parquet'); audit=np.load(OUT/'validation_audit_mask.npy')
    leakage=dict(tune_audit_consultation_overlap=len(set(q.loc[audit,'consult_id'])&set(q.loc[~audit,'consult_id'])),
        tune_audit_unique_literal_overlap=len(set(q.loc[audit,'text'])&set(q.loc[~audit,'text'])),
        audit_rows_with_tune_literal=int(q.loc[audit,'text'].isin(set(q.loc[~audit,'text'])).sum()),
        interpretation='consultations disjoint; literal expression overlap retained and quantified. Audit is internal historical validation, not independent new expressions.')
    save(OUT/'additional_leakage_audit.json',leakage)
    assessments=[]
    for _,r in trials.iterrows():
        b=json.loads((OUT/'models'/f'{r["name"]}.json').read_text(encoding='utf-8'))
        tf=b['fit_last_metrics']['log_loss']<b['fit_metrics']['log_loss']
        sl=b['stop_last_metrics']['log_loss']>b['stop_metrics']['log_loss']
        sa=b['stop_last_metrics']['AP']<b['stop_metrics']['AP']
        vl=r.tune_last_log_loss>r.tune_log_loss
        va=r.tune_last_AP<r.tune_AP
        if b['family']=='LogisticRegression': status='판단 유보'; reason='epoch/checkpoint 경로 없음; fit–stop·tune 차이는 별도로 기록'
        elif tf and sl and (sa or (vl and va)):
            status='징후 있음'; reason='추가 학습에서 fit loss 개선과 stop loss 악화가 동반되며 AP 또는 외부 tune도 악화; best의 심한 과적합 확정은 아님'
        elif tf and vl and va:
            status='징후 있음'; reason='fit loss 개선과 tune loss/AP 악화 동반; 데이터 분포 차이도 가능'
        else:
            status='뚜렷한 징후 없음'; reason='best→last에서 학습 개선·검증 악화가 여러 지표에 일관되게 확인되지 않음; 일반화 보장은 아님'
        assessments.append(dict(name=b['name'],route=b['route'],family=b['family'],config=b['config'],status=status,reason=reason,
            best=b['best_iteration'],last=b['last_iteration'],fit_minus_stop_AP=b['fit_metrics']['AP']-b['stop_metrics']['AP'],
            fit_best_loss=b['fit_metrics']['log_loss'],fit_last_loss=b['fit_last_metrics']['log_loss'],
            stop_best_loss=b['stop_metrics']['log_loss'],stop_last_loss=b['stop_last_metrics']['log_loss'],
            tune_best_AP=r.tune_AP,tune_last_AP=r.tune_last_AP,tune_best_loss=r.tune_log_loss,tune_last_loss=r.tune_last_log_loss))
    csv(OUT/'overfit_assessments.csv',assessments)
    models=[joblib.load(OUT/'models'/f'{nm}.joblib') for nm in winner['family_models']]
    d=pd.read_parquet(OUT/'features'/route/'test.parquet').iloc[:30]
    # Only this classifier stage is timed; no claimed HTTP/embedding latency.
    active=winner['ensemble'].get('indices',[i for i,w in enumerate(winner['ensemble'].get('weights',[])) if w>0])
    times=[]
    for i in range(30):
        x=d.iloc[i:i+1]
        before=time.perf_counter()
        matrix=np.zeros((1,4))
        for j in active: matrix[:,j]=predict(models[j],x)
        result=combine(matrix,winner['ensemble'])
        times.append((time.perf_counter()-before)*1000)
    timings=dict(samples=30,threads=2,stage='CPU classifier(s) + probability combination only; excludes embedding, cosine search, HTTP and model loading',
        local_FP16_embedding_weights_bytes={t:(__import__('run_preprocessed_ensembles').OLD/'fp16_models'/t/'model.safetensors').stat().st_size for t in ROUTES[route]},
        active_classifier_indices=active,classifier_bundle_bytes=sum((OUT/'models'/f'{winner["family_models"][j]}.joblib').stat().st_size for j in active),
        p50_ms=float(np.median(times[1:])),p95_ms=float(np.quantile(times[1:],.95)),first_call_ms=times[0],raw_ms=times)
    save(OUT/'classifier_latency.json',timings)
    save(OUT/'experiment_code_hashes.json',{p.name:sha(p) for p in [ROOT/'run_preprocessed_ensembles.py',Path(__file__)]})
    blocks=[]
    def p(text,style='Normal',newpage=False):
        # Keep the narrative flowing; reserve forced page starts for appendices.
        blocks.append(dict(type='paragraph',text=text,style=style,newpage=newpage and text.startswith('부록')))
    def table(headers,rows,widths): blocks.append(dict(type='table',headers=headers,rows=rows,widths=widths))
    def image(file,caption): blocks.append(dict(type='image',file=str(file),caption=caption))
    def rowget(rt,model,part): return final[(final.route==rt)&(final.model==model)&(final.partition==part)].iloc[0]
    best=rowget(route,'ensemble','test'); baseline=rowget('BGE','original_BGE_LightGBM','test')
    tune=rowget(route,'ensemble','tune'); aud=rowget(route,'ensemble','audit')
    covdelta=100*(best.coverage-baseline.coverage); predelta=100*(best.precision-baseline.precision)
    method=winner['ensemble']['method']
    if method=='soft':
        description=' + '.join(FAMILIES[i]+' '+pct(w) for i,w in enumerate(winner['ensemble']['weights']) if w>0)
    else:
        description=' + '.join(FAMILIES[i] for i in winner['ensemble']['indices'])+' ('+{'minimum':'최소 점수 결합','logit_mean':'logit 평균 결합'}[method]+')'
    p('답장도우미 앙상블·튜닝 실험','Title')
    p('임베딩 4종 × 분류기 4종 | 실제 재학습·평가 결과','Subtitle')
    p('2026-10-08 시작 | 최신 전처리 2,391,400쌍 | 595개 동일 캐시 | Python 3.13','Metadata')
    p('1. 결과와 판단','Heading1')
    p(f'선택용 validation(tune)에서 고정한 최종 후보는 {route} 검색 + {description} 판정이다. historical test 정밀도 {pct(best.precision)}, 처리 비율 {pct(best.coverage)}, 추천 {num(best.recommendations)}건이다. 기존 BGE+LightGBM 대비 처리 비율 변화 {covdelta:+.2f}%p, 정밀도 변화 {predelta:+.2f}%p다. test 결과로 후보나 기준값을 바꾸지 않았다.','Callout')
    if best.precision<.95: p('최종 후보는 test에서 정밀도 95% 목표에 도달하지 못했다. 처리 비율이 늘었더라도 목표 품질을 유지한 개선으로 결론 내리지 않는다. 이번 후보의 운영 교체는 권장하지 않으며 기존 BGE+LightGBM을 비교 기준으로 유지한다. 기존 모델 역시 독립적인 실제 답장 품질 검증을 완료한 것은 아니다.')
    else: p('최종 후보는 test의 관측 정밀도 95% 목표를 만족했다. 다만 과거에 노출된 test이므로 새 실제 문의에서의 독립 검증을 통과했다는 뜻은 아니다.')
    table(['구성 / 자료','기준값','추천 수','정밀도','처리 비율'],[
        ['기존 BGE+LightGBM / test','.84',num(baseline.recommendations),pct(baseline.precision),pct(baseline.coverage)],
        ['선정 후보 / tune',str(tune.threshold),num(tune.recommendations),pct(tune.precision),pct(tune.coverage)],
        ['선정 후보 / audit',str(aud.threshold),num(aud.recommendations),pct(aud.precision),pct(aud.coverage)],
        ['선정 후보 / test',str(best.threshold),num(best.recommendations),pct(best.precision),pct(best.coverage)]],[3120,1080,1680,1740,1740])
    p('정밀도는 “추천한 캐시의 다수 인텐트와 문의의 정답 인텐트가 일치한 비율”이다. 답장 내용의 사실 정확도·배송 날짜·제품 사양·사람이 판정한 적절성 점수가 아니다. 처리 비율은 전체 문의 중 자동 추천한 비율이다.')
    ci=json.loads((OUT/'paired_bootstrap.json').read_text(encoding='utf-8'))
    p(f'상담 단위 paired Poisson bootstrap 500회에서 처리 비율 차이 95% 구간은 {100*ci["coverage_difference_95CI"][0]:+.2f}~{100*ci["coverage_difference_95CI"][1]:+.2f}%p, 정밀도 차이는 {100*ci["precision_difference_95CI"][0]:+.2f}~{100*ci["precision_difference_95CI"][1]:+.2f}%p였다. 이는 고정한 후보에 조건부인 불확실성이며 1,098개 결합 탐색과 과거 자료 노출에 따른 편향을 보정하지 않는다.')
    p('2. 실험 범위와 진행 과정','Heading1',True)
    p('임베딩 4종의 비어 있지 않은 모든 부분집합 15개를 비교했다. 각 부분집합에서는 정규화된 개별 임베딩의 코사인 유사도를 같은 가중치로 평균하여 595개 캐시 중 공통 후보를 검색한다. 차원이 다른 벡터 자체나 서로 다른 후보의 정답 확률을 직접 평균하지 않는다.')
    p('처리 흐름: 새 문의 → 선택된 임베딩 모델로 벡터화 → 캐시별 코사인 유사도 평균 → 검색 1위 후보 → 11개 특징 → 선정된 분류기들의 판정 점수 → 고정한 결합·기준값 → 캐시 추천 또는 추천 보류. 문의의 정답 인텐트는 이 흐름에 입력하지 않고 평가할 때만 대조한다.')
    p('각 검색 구성에서 LightGBM·CatBoost·XGBoost·로지스틱 회귀를 2개 설정씩 학습하여 총 120개 단독 모델을 비교했다. 각 계열 설정은 tune에서 선정했다. 그 뒤 같은 후보에 대한 4개 확률의 가중 평균 39종, 최소 확률 11종, logit 평균 11종을 모두 평가했다. 검색 15종 × 판정 61종 = 915개 앙상블 후보이며 각 후보에서 기준값 101개(0~1, 0.01 간격)를 확인했다. 중복인 단독/평균 구성은 39종 가중치 목록에서 제거했다.')
    refinement=json.loads((OUT/'refinement_protocol.json').read_text(encoding='utf-8'))
    p('1차 튜닝 중 확인한 결과를 토대로 audit·test 확인 전에 추가 튜닝 범위를 확장해 기록했다. tune 처리 비율 상위 3개 검색 구성('+', '.join(refinement['routes'])+')에서 각 계열의 더 복잡한 설정과 더 강한 정규화 설정 2종을 추가했다. 모델 24개를 더 학습하고 계열 설정을 다시 고른 뒤 결합 183개를 다시 비교했다. 총 모델 144개 / 결합 평가 1,098개다. 이는 validation을 이용한 단계적 탐색이며 최초 120개만 사전에 고정한 범위였다는 점을 구분한다.')
    p('각 계열의 단독 tune 우수 설정을 먼저 고르고 그 설정끼리 결합했다. 계열별 모든 하이퍼파라미터 선택과 가중치를 동시에 교차한 전체 joint grid는 탐색하지 않았다. 주어진 후보 목록 전체를 평가했지만 모든 가능한 앙상블 중 전역 최적임을 주장하지 않는다.')
    p('가중 평균은 0.25 단위 비음수 가중치 합 1의 모든 35개 조합과 3개 계열 동일 가중치 4개다. 임베딩의 연속 가중치, 재랭커, 스태킹, 모든 가능한 무한 하이퍼파라미터를 탐색했다는 뜻은 아니다. 이번 실험은 사전에 기록한 유한 범위의 전수 비교다.')
    p('가중치가 한 계열에만 1인 경우는 분류기 단독 구성이다. 표의 “선정 결합/ensemble”에는 이 단독 후보도 포함한다. 다중 모델 앙상블을 반드시 채택하지 않고 목표 정밀도에서 처리 비율이 높은 구성을 선택했다.')
    p('LightGBM·CatBoost·XGBoost 자체도 여러 트리를 결합하는 부스팅 모델이다. 이번 실험은 그 위에서 서로 다른 분류기의 판정 점수를 추가 결합하고, 별도로 검색 임베딩을 결합하는 두 단계의 앙상블 비교다. 로지스틱 회귀는 선형 비교 모델이다.')
    p('진행 순서: 입력 해시·조합·선정 기준 기록 → MiniLM/KR-SBERT/E5 최신 문의·캐시 재벡터화(BGE는 같은 입력의 검증 벡터 사용) → 15개 검색 피처 → 120개 분류기 학습·early stopping → tune에서 915개 결합 → 상위 3개 구성의 추가 모델 24개·결합 183개 → 모든 선택 잠금 → audit·test 확인 → 동일 설정 seed 반복 → 재로딩·정답 입력 분리 확인 → 보고서 작성.')
    events=[json.loads(line) for line in (OUT/'events.jsonl').read_text(encoding='utf-8').splitlines()]
    started=pd.Timestamp(events[0]['time']); completed=pd.Timestamp(json.loads((OUT/'completed.json').read_text(encoding='utf-8'))['completed_at'])
    primary_seconds=float(trials.seconds.sum())
    p(f'실험 기록 시작 {started} / 학습·평가 완료 {completed}; 전체 경과 {(completed-started).total_seconds()/60:.1f}분. 144개 주 실험의 fit·내부 평가·저장 시간 합계 {primary_seconds/60:.1f}분이다. 경과 시간에는 벡터화·피처 계산·후보 선택·최종 평가·seed 반복과 로그 저장 최적화·추가 튜닝 반영에 따른 재개가 포함된다. 문서 생성·페이지 검증 시간은 별도다.')
    p('BGE/KR-SBERT/MiniLM/E5는 공개 사전학습 가중치를 고정했다. 가중치 업데이트 0회이므로 임베딩의 epoch별 학습 loss나 early stopping을 만들어내지 않는다. 임베딩 조합 선택에 따른 과적합은 audit·표현·업종 차이로 제한적으로 진단한다.')
    p('모든 임베딩의 명목상 최대 길이는 128토큰이지만 토크나이저가 달라 실제 한국어 문장 절단 위치는 다를 수 있다. E5 접두사도 토큰을 사용한다. 이번 추가 임베딩에서 전체 토큰 절단 비율을 새로 실측하지 않았으며 길이별 성능 차이를 과적합만의 영향으로 해석하지 않는다.')
    table(['ID','검색 임베딩 조합'],[[str(i+1),r] for i,r in enumerate(ROUTES)],[840,8520])
    p('3. 데이터·정답·입력과 분리','Heading1',True)
    p('최신 전처리 shop_qa.parquet 2,391,400쌍 중 원천 T 2,111,037쌍에서 캐시 구축용 200,000건과 판정 학습용 200,000건을 추출했다. 양쪽은 상담과 동일 문의를 제외하여 분리했다. 기존 595개 캐시를 모든 임베딩에서 유지했다. 새로운 군집·PCA·대표 답장을 만들지 않아 결과는 이 BGE 기반 캐시에 조건부다.')
    pop=json.loads((OUT/'population.json').read_text(encoding='utf-8'))
    table(['구분','문의 수','상담 수','동일 문의 중복','기존 표현 비율'],[[r['partition'],num(r['rows']),num(r['consultations']),pct(r['duplicate_text_fraction']),pct(r['existing_fraction'])] for r in pop],[1440,1800,1800,2160,2160])
    p('학습 200,000건을 상담 해시 기존 bucket 기준으로 fit 179,995건 / stop 20,005건으로 구분했다. validation 139,464건은 새 고정 상담 해시로 tune 97,154건 / audit 42,310건으로 구분했다. test는 기존 140,899건 그대로다. tune은 설정·조합·기준값 선택에 사용하고 audit는 선택 후 확인했다.')
    test_categories=pd.read_parquet(BASE/'data/test_queries.parquet',columns=['category']).category.value_counts().to_dict()
    cats=sorted(set().union(*(set(r['categories']) for r in pop),set(test_categories)))
    table(['업종','fit','stop','tune','audit','test'],[[c]+[num(r['categories'].get(c,0)) for r in pop]+[num(test_categories.get(c,0))] for c in cats],[2280,1440,1200,1440,1440,1560])
    p(f'tune–audit 상담 ID 중복은 {leakage["tune_audit_consultation_overlap"]}개지만 같은 원문 표현은 {leakage["tune_audit_unique_literal_overlap"]:,}종 겹친다. audit {leakage["audit_rows_with_tune_literal"]:,}건은 tune에도 있는 표현이다. 따라서 audit는 새로 수집한 완전 독립 문의가 아니며 신규 표현 결과를 함께 확인한다. 원천 상담 ID의 T/V 접두사로 인해 실제 원상담 동일성은 추가 출처 없이는 완전히 검증하지 못한다.')
    p('기존 표현은 캐시 구축+분류기 학습 400,000건에 같은 원문이 있는 경우, 신규 표현은 없는 경우다. 모든 fit/stop 문의는 정의상 기존 표현이므로 fit의 기존 표현 100%를 일반화의 증거로 쓰지 않는다. 길이는 공백으로 나눈 어절 수 1~3 / 4~7 / 8 이상을 모든 구성에 동일하게 적용했다.')
    table(['입력 피처','의미'],[
        ['sim / sim_gap','검색 1위 유사도 / 1위와 2위 유사도 차이'],['purity / log_size','후보 군집 다수 인텐트 비율 / log(1+군집 크기)'],['consistency / fact_rate','캐시에 저장된 군집 일관성 / 사실 슬롯 비율'],['len_q / len_r','문의 문자 수 / 대표 문의 문자 수(답장 길이가 아님)'],['배송동작_jacc','배송 동작 어휘의 문의–대표 문의 Jaccard'],['처리_only_q','대표 문의에는 없고 문의에만 있는 처리 어휘 수'],['제품_jacc','제품 어휘 Jaccard']],[2520,6840])
    p('정답 y는 검색 후보가 정해진 뒤 문의 인텐트와 캐시 인텐트의 일치로 만든다. 정답 y, 문의 정답 인텐트·답장, 상담 ID·source_id는 11개 모델 입력에 포함하지 않는다. sim과 군집 품질은 캐시/문의에서 계산한다. 군집 다수 인텐트 기반 purity 자체는 학습 캐시의 라벨로 만든 특징이므로, 캐시의 독립 구축과 품질 확인이 필요하다.')
    p('4. 설정·early stopping·재현 조건','Heading1',True)
    p('부스팅 학습률 0.05, 행·피처 샘플링 0.8, CPU 2 threads, seed 42다. LightGBM은 최대 2,000회·stop AP, CatBoost/XGBoost는 최대 1,500회·stop log loss를 기준으로 patience 100을 적용했다. 마지막 회차 모델과 best 회차 예측을 구분하여 보존했다. 계열별 early stop 지표 차이가 있으므로 best iteration 숫자 자체를 품질 순위로 쓰지 않는다.')
    table(['분류기','설정 0','설정 1'],[[f,json.dumps(PARAMS[f][0],ensure_ascii=False),json.dumps(PARAMS[f][1],ensure_ascii=False)] for f in FAMILIES],[1980,3690,3690])
    table(['추가 튜닝','설정 2','설정 3'],[[f,json.dumps(EXTRA_PARAMS[f][0],ensure_ascii=False),json.dumps(EXTRA_PARAMS[f][1],ensure_ascii=False)] for f in FAMILIES],[1980,3690,3690])
    p('CatBoost는 Depthwise 성장과 Bernoulli 부트스트랩을 사용했다. XGBoost는 CPU hist와 binary:logistic, LightGBM은 leaf-wise 트리, 로지스틱 회귀는 StandardScaler+L2 회귀 Pipeline을 사용했다. 로지스틱 회귀는 max_iter 2,000과 수렴 판정이며 epoch early stopping이 아니다.')
    for tag,c in ENCODERS.items(): p(f'{tag}: {c["repo"]}; revision {c["revision"]}; {c["dimension"]}차원, {c["pooling"]} pooling, prefix {repr(c["prefix"])}; 최대 128토큰. GPU FP16 추론 후 FP32 L2 정규화 벡터. E5는 대표 문의와 새 문의 모두 query 접두사로 문의–문의 검색한다.','Source')
    versions=json.loads((OUT/'versions.json').read_text(encoding='utf-8'))
    gpu=json.loads((OUT/'gpu_encoding_versions.json').read_text(encoding='utf-8'))
    p('실제 학습 환경: '+versions['python'].splitlines()[0]+'; '+', '.join(k+' '+v for k,v in versions['packages'].items())+'; GPU '+gpu['GPU']+'; '+', '.join(k+' '+v for k,v in gpu['packages'].items())+'. Word 페이지 렌더링은 별도 Codex 관리 런타임으로 수행했다.','Source')
    p('선택 규칙은 tune에서 관측 정밀도 ≥95%, 추천 ≥200건 중 처리 비율 최대다. 95% 신뢰 하한을 95% 이상으로 강제한 규칙은 아니다. 조건을 만족하는 기준값이 없으면 1.01로 추천하지 않으며 이를 목표 달성으로 취급하지 않는다.')
    p('결합 점수는 통계적으로 보정된 실제 정답 확률로 확인한 값이 아니다. 평균·최소·logit 평균 결합마다 확률 보정 정도가 다를 수 있어 validation 기준값을 각각 선택하고 AP·log loss·Brier를 별도로 확인한다. 이번에는 추가 확률 보정 모델을 fit하지 않았다.')
    p('동률은 계열 설정 비교에서 AP, 앙상블/검색 구성에서는 정밀도로 판정했다. 앙상블 내 남은 동률은 낮은 기준값으로 구분했다. 이 상세 규칙과 학습 전 로그 저장 최적화는 protocol_clarifications.json에 기록했다.')
    p('5. 15개 검색 구성의 고정 결과','Heading1',True)
    p('각 검색 구성의 tune 최선 판정과 기준값을 그대로 audit/test에 적용한 결과다. test 순위로 최종 후보를 변경하지 않았다. 부록 A에 각 계열과 앙상블의 상세 지표를 함께 수록했다.')
    table(['ID','tune 정밀도/비율','audit 정밀도/비율','test 정밀도/비율','test 추천'],[
        [str(i+1),pct(rowget(r,'ensemble','tune').precision)+' / '+pct(rowget(r,'ensemble','tune').coverage),pct(rowget(r,'ensemble','audit').precision)+' / '+pct(rowget(r,'ensemble','audit').coverage),pct(rowget(r,'ensemble','test').precision)+' / '+pct(rowget(r,'ensemble','test').coverage),num(rowget(r,'ensemble','test').recommendations)] for i,r in enumerate(ROUTES)],[720,2280,2280,2280,1800])
    image(OUT/'graphs/ensemble_generalization.png','동일 기준값으로 tune·audit·test를 비교. ID는 검색 조합표와 대응한다.')
    gaps=pd.read_csv(OUT/'generalization_gaps.csv')
    table(['검색 ID','fit AP','stop AP','tune AP','audit AP','test AP','fit−tune'],[[str(list(ROUTES).index(r.route)+1),dec(r.fit_AP),dec(r.stop_AP),dec(r.tune_AP),dec(r.audit_AP),dec(r.test_AP),dec(r.fit_minus_tune_AP)] for _,r in gaps[gaps.model=='ensemble'].iterrows()],[840,1380,1380,1380,1380,1380,1620])
    p('fit은 모델 학습 자료, stop은 early stopping 자료, tune은 설정·조합 선택 자료다. 이 표의 차이는 모두 동일한 최종 체크포인트·캐시로 계산했다. fit의 기존 표현 비율 100%, 평가 자료의 업종·정답 비율 차이를 함께 고려해야 하며, AP 차이 하나만으로 과적합을 확정하지 않는다.')
    coarse_lock=json.loads((OUT/'locks/coarse_selection.json').read_text(encoding='utf-8'))
    coarse_by={r['route']:r for r in coarse_lock['routes']}
    final_by={r['route']:r for r in lock['routes']}
    p('추가 튜닝 전후: 동일 tune 기준','Heading2')
    table(['검색 조합','1차 정밀도/비율','추가 후보 정밀도/비율','채택 결과'],[[rt,pct(coarse_by[rt]['tuning']['precision'])+' / '+pct(coarse_by[rt]['tuning']['coverage']),pct(final_by[rt]['refinement_best']['precision'])+' / '+pct(final_by[rt]['refinement_best']['coverage']),'1차 후보 유지' if final_by[rt].get('phase')=='coarse_retained' else '추가 후보 채택'] for rt in refinement['routes']],[2520,2520,2520,1800])
    p('추가 단계에서도 1차 최선 후보를 비교 대상에 남겼다. 각 계열의 단독 최선 설정끼리 조합한 결과가 1차 결합보다 낮으면 1차 결합을 유지했다. 최종 잠금에는 실제 결합 모델과 별도의 단독 비교 모델을 구분해 기록했다.')
    p('6. 선정 후보의 결합과 표현·업종 성능','Heading1',True)
    p('선정 검색: '+route+'; 판정 결합: '+json.dumps(winner['ensemble'],ensure_ascii=False)+'; threshold '+str(winner['tuning']['threshold']))
    correlation=json.loads((OUT/'predictions'/f'{route}__tune_correlation.json').read_text(encoding='utf-8'))
    table(['계열 쌍','tune 점수 상관계수','0.5 판정 불일치율'],[[FAMILIES[i]+' / '+FAMILIES[j],dec(correlation['correlation'][i][j]),pct(correlation['different_binary_decision_fraction'][FAMILIES[i]+'_'+FAMILIES[j]])] for i in range(4) for j in range(i+1,4)],[5280,2040,2040])
    p('점수 상관계수는 같은 문의·같은 검색 후보에서 계산했다. 높은 상관관계는 앙상블의 추가 정보가 작을 가능성을 보여 주지만 오류가 동일하다는 증명은 아니다. 0.5 판정 불일치는 참고 진단이며 실제 추천은 각 구성의 tune 기준값으로 판정한다. 이 진단으로 test 확인 후 후보를 재선택하지 않았다.')
    table(['선정 후보 / 자료','AP','log loss','Brier'],[[part,dec(rowget(route,'ensemble',part).AP),dec(rowget(route,'ensemble',part).log_loss),dec(rowget(route,'ensemble',part).Brier)] for part in ['fit','stop','tune','audit','test']],[2880,2160,2160,2160])
    table(['계열','선정 설정','best/last','학습 시간(초)'],[[b['family'],str(b['config']),str(b['best_iteration'])+'/'+str(b['last_iteration']),f'{b["seconds"]:.1f}'] for b in models],[2580,1440,2400,2940])
    ss=sub[(sub.route==route)&(sub.model=='ensemble')&(sub.partition=='test')]
    groupnames={'all':'전체','existing':'기존 표현','new':'신규 표현','no_exact_cache_self':'동일 캐시 원문 제외','unique_text_no_cache_self':'동일 문의 중복·캐시 원문 제외'}
    def groupname(s): return groupnames.get(s,s.replace('|existing',' | 기존 표현').replace('|new',' | 신규 표현').replace('category:','업종: '))
    table(['표현·길이·업종','문의 수','추천 수','정밀도','처리 비율'],[[groupname(r.subgroup),num(r.queries),num(r.recommendations),pct(r.precision),pct(r.coverage)] for _,r in ss.iterrows()],[3240,1440,1440,1620,1620])
    p('추천 수가 적은 부분집단은 정밀도가 크게 흔들릴 수 있다. 기존 표현과 신규 표현의 분포 및 업종별 난이도가 달라 단일 전체 정밀도로 서비스 품질을 보장하지 않는다. 업종·길이에 따라 test를 보고 새 기준값을 정하지 않았다.')
    baseline_sub=sub[(sub.route=='BGE')&(sub.model=='original_BGE_LightGBM')&(sub.partition=='test')].set_index('subgroup')
    selected_sub=ss.set_index('subgroup')
    keys=['existing','new','1~3어절|new','4~7어절|new','8어절 이상|new']
    table(['대상','기존 정밀도/비율','선정 정밀도/비율'],[[groupname(k),pct(baseline_sub.loc[k,'precision'])+' / '+pct(baseline_sub.loc[k,'coverage']),pct(selected_sub.loc[k,'precision'])+' / '+pct(selected_sub.loc[k,'coverage'])] for k in keys],[3000,3180,3180])
    p('7. 과적합·누수·개선 전후','Heading1',True)
    p('누수는 평가 정답·자료가 학습/선택에 허용되지 않은 방식으로 들어가는 문제이고, 과적합은 허용한 자료에 모델·기준값이 지나치게 맞는 문제다. 상담 분리, 정답 입력 제외, 모델 잠금과 재로딩 검사를 했지만 모든 잠재적 누수가 없음을 증명한 것은 아니다.')
    p('판정은 단일 train–validation 차이나 임의의 고정 격차 기준으로 확정하지 않았다. best→last에서 fit loss 감소와 stop loss 증가가 동반되고 stop AP 또는 tune AP·loss도 악화하는 경우를 “징후 있음”으로 기록했다. 여러 지표에 일관된 악화가 확인되지 않으면 “뚜렷한 징후 없음”, 학습 경로·독립 평가가 부족한 경우 “판단 유보”다. 이 분류는 추가 학습 경로의 징후이며 best 모델이 심하게 과적합했다고 단정하지 않는다.')
    a=pd.DataFrame(assessments)
    table(['선정 계열','판단','fit–stop AP 차이','tune AP best→last'],[[b['family'],a[a.name==b['name']].iloc[0].status,dec(a[a.name==b['name']].iloc[0].fit_minus_stop_AP),fine(a[a.name==b['name']].iloc[0].tune_best_AP)+' → '+fine(a[a.name==b['name']].iloc[0].tune_last_AP)] for b in models],[1980,2400,2100,2880])
    for f in ['LightGBM','CatBoost','XGBoost']:
        path=OUT/'graphs'/f'{f}_learning.png'
        if path.exists(): image(path,f+'의 실제 train/stop log loss와 best checkpoint. 부록 B에 모든 후보의 best·last 수치를 수록했다.')
    p('복잡도·정규화 개선 전후는 같은 검색에서 설정 0과 1, 추가 검색에서는 설정 2와 3도 비교한다. 낮은 복잡도 설정이 모든 지표를 개선한다고 가정하지 않고 AP·loss·처리 비율 변화와 선택 여부를 모두 남겼다. 144개 설정과 1,098개 조합을 같은 tune에 반복 비교하므로 validation 선택 과적합 가능성은 남는다.')
    p('전체 파이프라인과 고정 임베딩의 일반화 판단은 “판단 유보”다. audit는 이번 선택에 쓰지 않았지만 과거 validation 자료이며 원문 중복이 있다. test도 과거 노출 자료다. tune–audit 하락, 신규 표현·업종 하락은 선택 과적합의 징후일 수 있으나 분포 차이와 레이블 오류도 원인이다. 신규 실제 문의와 점수를 가린 2인 답장 적절성 평가가 필요하다.')
    p('8. seed·실행 검증·처리 비용','Heading1',True)
    seeds=pd.read_csv(OUT/'seed_sensitivity.csv')
    p('선정 검색과 BGE 구성에서 seed 17·73으로 같은 계열 설정을 반복했다. 앙상블 가중치와 기준값은 seed 42에서 고정한 값을 유지했다. seed별 test가 좋아도 교체하지 않았다. 난수만 바뀐 반복이므로 완전히 새로운 평가 표본을 확보한 실험은 아니다.')
    trained_total=len(list((OUT/'models').glob('*.json')))
    p(f'주 실험 144개 외에 seed 민감도 확인 모델 {trained_total-144}개를 추가 학습하여 이번 실험에서 저장한 모델은 총 {trained_total}개다. 선정 검색이 BGE이면 같은 구성을 중복 반복하지 않았다.')
    table(['검색 ID / seed','자료','AP','정밀도','처리 비율'],[[str(list(ROUTES).index(r.route)+1)+' / '+str(r.seed),r.partition,dec(r.AP),pct(r.precision),pct(r.coverage)] for _,r in seeds.iterrows()],[2220,1440,1620,2040,2040])
    p(f'선정 후보의 활성 분류기 {len(active)}개에 대해 CPU 2 threads, 신규 측정 30건에서 첫 호출을 제외한 판정+확률 결합 p50 {timings["p50_ms"]:.3f}ms / p95 {timings["p95_ms"]:.3f}ms였다. 임베딩·코사인 검색·HTTP·모델 로딩을 제외한 시간이다. 활성 분류기 파일 합계 {timings["classifier_bundle_bytes"]/1024**2:.2f}MiB. 임베딩을 여러 개 쓰면 벡터화 비용과 메모리가 추가되므로 이 숫자를 전체 응답 시간으로 제시하지 않는다.')
    checks=json.loads((OUT/'functional_checks.json').read_text(encoding='utf-8'))
    p(f'15개 검색 구성의 선정 계열 총 {len(checks)}개에서 재로딩 후 예측이 정확히 일치했고, y만 뒤집어도 예측이 바뀌지 않았다. 문의 source_id·벡터/캐시 행 정렬과 finite 피처를 확인했다. 빠른 histogram 기준값 탐색은 난수+경계값 샘플에서 직접 기준값별 계산과 정확히 일치했다. 새 임베딩 조합의 CPU 원본 FP32/GPU FP16 전체 일치·동시 호출·HTTP 부하 검증은 이번 범위에서 수행하지 않았다.')
    p('9. 운영 적용과 재현 자료','Heading1',True)
    p('결과는 로컬 모델 비교이며 배포나 MLflow 승격이 아니다. 현행 ML_답변_요청.md만 적용했고 원문은 수정하지 않았다. 현재 서비스 semcache_core의 33개 피처와 이번 11개 입력은 다르므로 산출물을 그대로 덮어쓸 수 없다. schema·임베딩 revision·정규화·캐시 행 정렬·reload·품질 gate 및 CPU 검증을 맞춘 뒤 별도 연결해야 한다.')
    p('원천 전처리와의 직접 대조, 병합 라벨 사람 검토 및 날짜/제품/정책의 사실 정확성 검증이 아직 필요하다. 파이프라인이 목표 정밀도를 충족하더라도 이는 인텐트 proxy 기준이며 사실 답장 품질 검증이 완료됐다는 뜻은 아니다.')
    p('실험 실행: .venv313/Scripts/python.exe -u run_preprocessed_ensembles.py --stage all. PYTHONPATH는 D:/SHI_proj2_experiments/20261007_105014_encoder_classifier_matrix/runtime와 프로젝트 경로; GPU 자식 프로세스는 .download_info/cuda_runtime_2.6.0_pending도 사용한다. 이어서 summarize_preprocessed_ensembles.py를 실행해 진단과 문서 입력을 만든다. 이미 완료한 단계는 해시 검증 후 재사용한다.','Source')
    p('전체 모델·벡터·곡선: '+str(OUT)+'; 저장소 보고서: reports/experiments/20261008_preprocessed_ensemble_tuning. protocol.json은 최초 범위, refinement_precommit.json/refinement_protocol.json은 추가 범위, locks/final_selection.json은 최종 고정 선정, classifier_trials.csv는 144개 설정, ensemble_trials.csv는 1,098개 결합, final_metrics.csv는 고정 후보 재평가, subgroup_metrics.csv·retrieval_metrics.csv·curves/는 상세 근거다.','Source')
    p('방법 근거: scikit-learn Voting/Ensemble https://scikit-learn.org/stable/modules/ensemble.html#voting-classifier ; LightGBM https://lightgbm.readthedocs.io/en/stable/Parameters.html ; CatBoost https://catboost.ai/docs/en/concepts/overfitting-detector ; XGBoost https://xgboost.readthedocs.io/en/stable/python/python_api.html . 실제 설치 버전은 versions.json에 기록했으며 최신 문서 버전과 다를 수 있다.','Source')
    p('부록 A. 계열·앙상블 최종 지표 전체','Heading1',True)
    p('검색 ID는 본문 조합표. L=LightGBM, C=CatBoost, X=XGBoost, R=LogisticRegression, E=각 검색의 선정 결합. AP와 log loss는 해당 후보의 인텐트 정답 기준이므로 서로 다른 검색의 정답 집합이 달라 직접적인 난이도 비교에 한계가 있다. 각 행의 기준값은 tune에서 고정했다.')
    for i,rt in enumerate(ROUTES):
        p(f'A-{i+1}. {rt}','Heading2')
        table(['모델/자료','AP','log loss','정밀도','처리 비율'],[[r.model.replace('LogisticRegression','Logistic')+'/'+r.partition,dec(r.AP),dec(r.log_loss),pct(r.precision),pct(r.coverage)] for _,r in final[(final.route==rt)&(final.partition.isin(['fit','stop','tune','audit','test']))].iterrows()],[3000,1320,1440,1800,1800])
    p('부록 B. 튜닝 144건·best/last·과적합 진단 전체','Heading1',True)
    p('설정 0→1은 본문 하이퍼파라미터 표의 복잡도·정규화 변경이다. 마지막 모델은 early stop 이후 또는 최대 회차 모델이다. “없음”은 뚜렷한 징후 없음, “징후”는 징후 있음, “유보”는 판단 유보다.')
    for i,rt in enumerate(ROUTES):
        p(f'B-{i+1}. {rt}','Heading2')
        table(['계열/설정','best/last','fit AP / stop AP','tune AP / loss','정밀도/비율','판단'],[[r.family.replace('LogisticRegression','Logistic')+'/'+str(r.config),str(r.best_iteration)+'/'+str(r.last_iteration),dec(r.fit_AP)+' / '+dec(r.stop_AP),dec(r.tune_AP)+' / '+dec(r.tune_log_loss),pct(r.precision)+' / '+pct(r.coverage),a[a.name==r['name']].iloc[0].status.replace('뚜렷한 징후 없음','없음').replace('징후 있음','징후').replace('판단 유보','유보')] for _,r in trials[trials.route==rt].iterrows()],[1620,1380,1680,1680,1980,1020])
        table(['계열/설정','fit loss best→last','stop loss best→last','tune AP best→last','tune loss best→last'],[[r.family.replace('LogisticRegression','Logistic')+'/'+str(r.config),fine(r.fit_best_loss)+' → '+fine(r.fit_last_loss),fine(r.stop_best_loss)+' → '+fine(r.stop_last_loss),fine(r.tune_best_AP)+' → '+fine(r.tune_last_AP),fine(r.tune_best_loss)+' → '+fine(r.tune_last_loss)] for _,r in a[a.route==rt].iterrows()],[1920,1860,1860,1860,1860])
    p('부록 C. 결합 1,098건의 tune 결과 전체','Heading1',True)
    p('결합 번호는 아래 정의표와 연결한다. 가중치 순서는 LightGBM / CatBoost / XGBoost / LogisticRegression. 최소·logit 평균의 인덱스는 0=L, 1=C, 2=X, 3=R. 동일 기준값의 정밀도·처리 비율을 기록했다. 목표 조건 불충족의 기준값 1.01·추천 0건은 목표 달성이 아니다.')
    table(['번호','결합','가중치 또는 계열 인덱스'],[[str(i+1),s['method'],json.dumps(s.get('weights',s.get('indices')))] for i,s in enumerate(specs())],[840,2220,6300])
    specid={s['name']:i+1 for i,s in enumerate(specs())}
    for i,rt in enumerate(ROUTES):
        p(f'C-{i+1}. {rt}','Heading2')
        first=coarse_by[rt]['family_models']
        p('1차 결합의 계열 설정: '+', '.join(FAMILIES[j]+'='+first[j].split('__')[2] for j in range(4))+'.','Source')
        if rt in refinement['routes']:
            extra=[c['model'] for c in final_by[rt]['family_comparators']]
            p('추가 결합의 계열 설정: '+', '.join(FAMILIES[j]+'='+extra[j].split('__')[2] for j in range(4))+'.','Source')
        table(['단계','결합 번호','기준값','추천 수','정밀도','처리 비율'],[['추가' if r.get('phase')=='refined' else '1차',str(specid[r['name']]),str(r.threshold),num(r.recommendations),pct(r.precision),pct(r.coverage)] for _,r in allcases[allcases.route==rt].iterrows()],[1080,1200,1200,1800,2040,2040])
    p('부록 D. 검색 성능 전체','Heading1',True)
    p('정답 캐시는 문의 인텐트와 다수 인텐트가 같은 캐시 전체다. Hit@K는 상위 K에 정답이 하나라도 있는 비율, Recall@K는 전체 정답 캐시 중 상위 K에 포함된 비율이다. 관련 캐시가 없으면 0으로 평가했다. RR 평균은 MRR이다. Hit@1을 Recall@1로 바꾸어 쓰지 않는다.')
    p('이 실험의 분류 타겟 y는 검색 1위 인텐트 일치 여부이므로 positive 비율은 Hit@1과 같다. 검색 조합별·자료별 정답 비율을 아래 Hit@1 열로 함께 확인할 수 있다. 서로 다른 후보를 평가하는 AP·log loss 비교에는 이 정답 비율 차이를 고려해야 한다.')
    table(['검색 ID/자료','Hit@1','Hit@5','Recall@1','Recall@5','MRR'],[[str(list(ROUTES).index(r.route)+1)+'/'+r.partition,dec(r.Hit1),dec(r.Hit5),dec(r.Recall1),dec(r.Recall5),dec(r.RR)] for _,r in retrieval[retrieval.partition.isin(['tune','audit','test'])].iterrows()],[2220,1380,1380,1440,1440,1500])
    save(ROOT/'.download_info/ensemble_word_content.json',dict(title='답장도우미 앙상블·튜닝 실험 결과',blocks=blocks,summary=dict(winner=route,test_precision=best.precision,test_coverage=best.coverage,coverage_delta_pp=covdelta,precision_delta_pp=predelta),preset='standard_business_brief'))
    publication=ROOT/'reports/experiments/20261008_preprocessed_ensemble_tuning'
    for name in ['overfit_assessments.csv','additional_leakage_audit.json','classifier_latency.json','experiment_code_hashes.json']:
        __import__('shutil').copy2(OUT/name,publication/name)
    print(json.dumps(dict(document_blocks=len(blocks),winner=route,test_precision=best.precision,test_coverage=best.coverage,coverage_delta_pp=covdelta),ensure_ascii=True))

if __name__=='__main__':
    with threadpool_limits(limits=2): main()
