# Bastani et al. AI tutoring experiment dataset

프로젝트에서 검토한 생성형 AI와 학습 성과 실험의 원본 CSV입니다.
다운로드한 파일을 수정하지 않고 보관합니다.

- 연구: Bastani et al. (2025), *Generative AI without guardrails can harm learning: Evidence from high school mathematics*
- 논문: https://doi.org/10.1073/pnas.2422633122
- 저자 공개 저장소: https://github.com/obastani/GenAICanHarmLearning
- 고정 버전 원본: https://raw.githubusercontent.com/obastani/GenAICanHarmLearning/2f63dae1a01d51453826fe07ef5cf6678e339588/main_regressions/final_data.csv
- 확인 날짜: 2026-10-01
- SHA256: `430055b4633eaaf87879bb38eb4b1c9425b91e1d7f529029dc1883e33d91df0a`

## 데이터 구조

3,255행, 31컬럼, 고유 학생 943명, 50개 반, 4회차의 반복 관측입니다.
한 행은 학생 한 명의 특정 회차 관측이며 `Student ID`와 `Session` 조합은 중복되지 않습니다.

| 변수 | 의미 |
|---|---|
| `Part2Tot` | 연습 단계 점수 (0~1) |
| `Part3Tot` | AI 없이 응시한 시험 점수 (0~1) |
| `gpa_prev` | 이전 성적, 공개 파일에서는 0~1 범위 |
| `Treatment arm` | `control`: AI 미사용, `vanilla`: 일반 GPT, `augmented`: 학습 지원형 GPT 튜터 |
| `GPTBase`, `GPTTutor` | 실험 집단 지시자 |
| `Student ID`, `Class`, `Session` | 학생, 반, 실험 회차 식별자 |

`gpa_prev`에는 54행, `Grader`에는 1행, 설문 문항에는 일부 결측이 있습니다.
시험·연습 점수는 결측이 없고 완전히 동일한 행도 없습니다.

## 분석 시 유의사항

- 동일 학생의 여러 관측을 독립적인 학생으로 계산하지 않습니다.
- 예측 평가에서는 학생 또는 반 단위로 분리합니다. 실험 효과 추론에서는 반 단위 배정 구조를 고려합니다.
- 저자의 주 분석은 `Honors == 0`을 사용합니다. 해당 표본은 839명, 2,899행이며 이전 성적과 채점자 결측을 제외한 주 회귀 표본은 2,848행입니다.
- 연습과 시험은 다른 단계이므로 두 점수의 단순 차이를 학습 증가량으로 해석하지 않습니다.
- 튀르키예 한 고등학교의 단기 수학 실험이므로 대학생 전체나 장기 GPA 변화로 일반화하지 않습니다.
- 저자 저장소에서 명시적인 데이터 라이선스는 확인되지 않았습니다. 출처를 인용하고 추가 재배포·재사용 조건은 원 출처에서 확인합니다.

이 파일은 검토용 원자료입니다. 현재 Kedro 기본 파이프라인의 입력은 기존 `ai_student_impact_dataset.csv`입니다.
