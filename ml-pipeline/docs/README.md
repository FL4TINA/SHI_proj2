# 문서 지도

현재 코드: **ML Pipeline 0.9.9 · semcache_core 0.3.3 · Python 3.13**. 2026-10-12 기준으로 실행 코드·문서 경로를 검토했습니다.

처음이면 [작업실 사용법](guides/workbench.md), 파일을 고치려면 [코드 구조](reference/code-layout.md), 백엔드에 전달하려면 [전달 규격](contracts/handoff.md)을 읽습니다. 명령의 기준 폴더는 `ml-pipeline/`입니다.

| 폴더 | 담긴 내용 |
| --- | --- |
| `guides/` | 화면에서 사용하는 방법 |
| `models/` | BGE·ML·결합 구조·비교 실험 |
| `operations/` | Docker·MLflow·시작·배포 명령 |
| `reference/` | 코드 수정 위치·노드·전처리 규격·코어 |
| `contracts/` | 백엔드 전달 규격·합의 반영 상태 |
| `history/` | 날짜별 변경 근거·과거 검수 기록 |
| `templates/` | 담당자가 확정할 전달 설정·공식 검증 입력/기대값 양식 |
| `audits/` | 원문을 제외한 입력 검수 기록 |

## 화면 사용

[작업실 5단계](guides/workbench.md) · [전처리 편집기](guides/editor.md) · [사용자 전처리 규칙](guides/preprocessing-rules.md) · [완성 QA 업로드와 A/B 비교](guides/prepared-data.md) · [EDA](guides/eda.md) · [Kedro Viz](guides/viz.md) · [다른 PC 실패 진단](guides/debugging.md)

## 모델과 실험

[BGE 폴더·다운로드](models/embedding-models.md) · [모델 파이프라인](models/model.md) · [여러 모델·앙상블·캐스케이드](models/model-comparison.md) · [모델별 기본값과 직접 설정](models/model-settings.md) · [파라미터 변화 비교](models/parameter-sweep.md) · [연구 보고서](models/research.md)

## 실행과 운영

[실행 명령](operations/commands.md) · [이미지별 역할](operations/docker-images.md) · [CUDA/설치 환경 재사용](operations/runtime-images.md) · [Docker 배포](operations/deployment.md) · [MLflow·승인·복구](operations/mlops.md)

## 코드와 규격

[전체 아키텍처](../ARCHITECTURE.md) · [폴더와 수정 위치](reference/code-layout.md) · [노드 설명](reference/nodes.md) · [전처리 입력/출력](reference/preprocessing.md) · [전처리 방법 추가](reference/methods.md) · [백엔드 공유 코어](reference/core.md) · [전달·교체 규격](contracts/handoff.md) · [검토의견 반영표](contracts/contract-review.md)

공식 검증 양식: [설정 예시](templates/parameters_handoff.example.yml) · [10건 입력](templates/sample_10.template.csv) · [기대값](templates/expected.template.json). 빈 값은 담당자와 확정합니다. 학습 완료가 실제 백엔드 연결·운영 승인 완료를 뜻하지 않습니다.

## 작업 이력

[제품 아키텍처 검토](history/architecture-review.md) · [ML 답변 반영 이력](history/ml-reply-changes.md) · [2026-10-08 전처리 규격 변경](history/preprocessing-20261008.md) · [입력 검수 기록](audits/preprocessing-input-audit.json)

이력의 예전 버전·점수·검증 건수는 당시 기록입니다. 새 실험의 수치로 복사하지 않습니다. 과거 규격의 미확정 항목도 현재 담당자의 확정이 있어야 완료로 표시합니다.
