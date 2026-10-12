# 전처리 방법 끼워 넣기

전처리 규칙은 `src/ml_pipeline/preprocessing/methods/`에 있습니다.
`nodes.py`는 입력·배치 처리·실행 연결을 맡고, 설정에서 선택한 방법을 호출합니다.

| 파일 | 역할 |
| --- | --- |
| `methods/mldata.py` | 현재 사용한 MLData 규칙. 기본값이며 기존 결과 유지 |
| `methods/minimal.py` | 비교용: 문장 공백 정리, 답변 원문과 원래 의도 라벨 유지 |
| `methods/custom_example.py` | 새 방법의 예제. 전각 문자·숫자를 일반 문자·숫자로 변환 |
| `conf/base/parameters_data_processing.yml` | 사용할 방법과 옵션 선택 |

설정만 바꿔 방법을 교체합니다:

```yaml
data_processing:
  method: mldata
  method_options: {}
  # raw_shop_dir, batch_size 등 기존 설정은 그대로 유지
```

`method: minimal` 또는 `method: custom_example`로 바꾸면 같은 파이프라인에서
다른 규칙을 사용합니다. `mldata`는 옵션으로 `lowercase`, `remove_reactions`를
받으며 둘 다 기본값은 `true`입니다.

새 방법은 `custom_example.py`를 `my_method.py`로 복사하고 함수만 수정하세요.
설정에 `method: my_method`를 넣으면 됩니다. 등록표나 `pipeline.py`를 수정할 필요가 없습니다.
메서드 파일은 아래 세 함수를 제공합니다. 필요 없는 변경은 기존 함수 import로 재사용할 수 있습니다.

```python
def normalize(text, options=None):
    # norm 열에 저장할 비교용 문장
    return text

def templatize(text, entities, options=None):
    # reply_tmpl 열에 저장할 답변 템플릿
    return text

def clean_intents(qa, intent_merge, options=None):
    # 기존 출력 열을 유지하고 intent_clean 열을 추가해 DataFrame 반환
    result = qa.loc[qa["intent"].notna() & qa["text"].ne("")].copy()
    result["intent_clean"] = result["intent"]
    return result.reset_index(drop=True)
```

`normalize`만 바꾸면 `norm` 열의 규칙이 바뀝니다. BGE에 들어가는 실제 문의는
`text` 열이므로, 임베딩할 문장도 바꾸려면 `clean_intents`에서 `text`와 `norm`을
함께 바꾸세요. `custom_example.py`에 그 예제가 있습니다.
출력 열 이름·자료형은 기존 전처리 결과와 같아야 합니다. 모델 입력 규격이나
문의·답변 짝짓기 방식 자체를 바꾸는 경우에는 해당 노드/카탈로그도 수정합니다.

설정 파일을 수정하지 않고 Windows PowerShell에서 기본 방법으로 전체 실행:

```powershell
docker compose run --rm --build ml-pipeline kedro run --params "embedding.device=cuda,data_processing.method=mldata"
```

원천 자료부터 전처리·모델·평가까지 실행합니다. 비교할 현재 모델·보고서·설정은
먼저 따로 보관하세요. 같은 출력 경로를 사용하므로 재실행 결과가 이전 결과를 덮어씁니다.
방법 파일을 추가/수정한 것만으로 기존 데이터가 다시 처리되지는 않습니다.

배포 구성은 이미지의 코드를 사용합니다. 새 방법 파일을 반영하려면 이미지를 다시 빌드합니다.
개발용 Compose에서는 호스트 파일을 바로 반영합니다. [배포 안내](../operations/deployment.md)를 참고하세요.
