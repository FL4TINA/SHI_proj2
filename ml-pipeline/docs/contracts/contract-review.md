# 백엔드 검토의견 반영표

사용자 확정: 전체 문의 정책 1개로 시작. 아래는 **파이프라인 구현 결과**이며 상대 서버의 합의/통합 완료 표시가 아니다.

| 의견 | 반영 |
| --- | --- |
| 2-1 캐시 데이터/군집 특징 | cache.parquet 추가, 답장 틀 2개·대표 문의·의도·특징, 벡터 행 순서/지문 검사 |
| 2-2 판정 패키지 | semcache_core 독립 wheel, 학습/서비스 공유, core 버전+코드 지문 불일치 차단 |
| 2-3 분류기/정책 | 사용자 선택: all 1개 LightGBM. CatBoost·known_texts는 이번 묶음에 불필요 |
| 3-1 기준값 중복 | thresholds.json만 사용. meta/환경변수의 운영 기준값 제거 |
| 3-2 실제 기준값 | 신규 기본 필터 null. Export는 실제 학습 조건/validation 값을 보존. 예시값을 성능으로 쓰지 않음 |
| 3-3 서비스 지표 | precision·coverage·AP와 evaluated_on=validation, AP 집단 기록. test는 별도 기록 |
| 3-4 버전 | Python 3.13, 실제 라이브러리 전체 설치 목록, transformers/tokenizers/pyarrow 추가 확인 |
| 4-1 reload 대상 | version을 명시한 요청과 실제 Registry 번호 확인 |
| 4-2 다운로드 주체 | 서비스가 지정 버전의 handoff artifact 다운로드. local도 같은 규격 |
| 4-3 응답 | 동기 완료 응답·180초·동시 요청 409·POST 자동 반복 없음 |
| 4-4 readyz | 교체 중 기존 모델/DB가 준비되면 200. 최초 준비/DB 실패 503 |
| 4-5 검증 위치 | Export 완료 전 학습 환경, 실제 교체 전 서비스 환경의 동일 10건 검사 |
| 4-6 기대값 | id별 hit·cluster_id 정확 일치, probability 절대 오차 0.01 |
| 4-7 품질 | validation 최소 정밀도/추천량·동일 자료의 Champion 대비 처리 비율 검사. 숫자는 담당자 확정 대기 |
| 4-8 메모리 | 같은 BGE 설정 객체 재사용, 다른 revision은 두 모델 상주. Kubernetes 자원 한도는 배포 담당 확정 필요 |
| 4-9 별칭 | candidate/champion/previous 사용, stage 사용 없음 |
| 4-10 재시작 | 기본 champion. candidate reload 확인 직후 별도 promote |
| 5 관리자 API | Bearer MODEL_ADMIN_TOKEN, 200/422/409/401, Registry 버전·core/revision·loaded_at 표시 |
| 6 실제 서버 작업 | 이 저장소 시험 API에 구현/테스트. 별도 채팅 서버에 wheel·규격을 전달하고 통합 검증 필요 |

준비/실행 명령은 [전달 가이드](handoff.md), 공유 패키지는 [core.md](../reference/core.md).
실제 모델 파일·공식 10건·기대값·백엔드 주소는 담당자 자료가 필요하다.

파이프라인 교체 도구는 `/api/model`의 Registry `model_version`과 `bundle_version`을 모두 확인한다. 다른 파일을 검증한 뒤 다른 등록 모델을 교체했다고 성공 처리하지 않는다.
