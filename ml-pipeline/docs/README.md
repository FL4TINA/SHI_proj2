# 필요한 설명 찾기

처음이면 **작업실 사용법**, 코드를 바꿀 거면 **노드 설명**, 백엔드에 연결할 거면 **전달 규격**부터 읽습니다.
아래 실행 명령의 기준 위치는 프로젝트 루트 `ml-pipeline/`입니다.

| 목적 | 문서 |
| --- | --- |
| 전체 구조·영역별 역할·데이터 위치·백엔드 전달 흐름 | [파이프라인 아키텍처](../ARCHITECTURE.md) |
| 자료 선택 → 학습 → 결과 비교 | [작업실 사용법](workbench.md) |
| 여러 모델·앙상블·캐스케이드 비교 | [모델 비교](model-comparison.md) |
| 결측치·분포·통계 확인 | [EDA](eda.md) |
| 컬럼 연결·이름 변경·추가 | [전처리 편집기](editor.md) |
| 노드별 함수와 쉬운 용어 | [노드 설명](nodes.md) |
| 전처리 입력·출력 | [전처리 규격](preprocessing.md) |
| 전처리 방법 교체·추가 | [방법 추가](methods.md) |
| 임베딩·캐시·판단 모델·평가 | [모델 구성](model.md) |
| 전체 EDA·통계 분석·결과 보고서 | [연구 분석](research.md) |
| Kedro 흐름도와 영역 표시 | [Viz](viz.md) |
| MLflow·모델 승인·복구·모니터링 | [MLOps](mlops.md) |
| 제품 구조와 파이프라인 역할/수정 내역 | [아키텍처 검토](architecture-review.md) |
| 백엔드 전달 파일·규격 확정·교체 | [백엔드 연결](handoff.md) |
| 백엔드용 판정 패키지 설치 | [semcache_core](core.md) |
| 최신 ML 답변의 변경/대기 항목 | [ML 답변 반영](ml-reply-changes.md) |
| 백엔드 검토의견별 반영 상태 | [반영표](contract-review.md) |
| Docker 배포·이미지 공유 | [배포](deployment.md) |
| PowerShell·Docker 명령 전체 | [실행 명령](commands.md) |

백엔드 연결의 준비 양식: [설정 예시](parameters_handoff.example.yml), [공식 10건 입력 양식](sample_10.template.csv), [예상 결과 양식](expected.template.json).
양식의 빈 내용을 담당자와 확정해야 실제 연결을 실행할 수 있습니다.
