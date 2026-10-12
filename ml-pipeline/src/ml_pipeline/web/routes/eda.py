"""eda 화면과 API 주소 등록. 서비스 계산 코드와 분리한다."""
from ml_pipeline.web.eda import EDA
from ml_pipeline.web.assets import resource


def register_eda(app, editor, checked):
    """EDA 화면과 데이터 목록·통계·모델 보고서 조회 API를 앱에 연결한다.
    주소가 /editor 아래에 있으므로 편집기의 접근 검사도 함께 적용된다."""
    from fastapi.responses import HTMLResponse

    service = EDA(editor)

    @app.get("/editor/eda", response_class=HTMLResponse)
    def page():
        """EDA 화면의 HTML 파일을 반환한다. 실제 그래프 값은 별도 조회 API에서 읽는다."""
        return resource("eda.html").read_text()

    @app.get("/editor/api/eda/datasets")
    def datasets():
        """화면 선택 목록에 필요한 자료 ID·이름·형식·행 단위를 반환한다."""
        return [{key: item[key] for key in ("id", "label", "kind", "unit")} for item in checked(service.datasets)]

    @app.get("/editor/api/eda/profile")
    def analyze(dataset: str, limit: int = 10000):
        """화면에서 선택한 자료와 행 수 제한을 확인하고 표본 통계를 반환한다."""
        return checked(service.analyze, dataset, limit)

    @app.get("/editor/api/eda/reports")
    def reports():
        """저장된 모델 평가 보고서를 조회해 EDA 화면에 보낸다."""
        return checked(service.reports)

    @app.get("/editor/api/eda/files/{group}/{name}")
    def report_file(group: str, name: str):
        """완성된 보고서의 그림은 화면에 표시하고 표·문서는 다운로드한다."""
        from fastapi.responses import FileResponse
        target = checked(service.report_file, group, name)
        return FileResponse(target, media_type="image/png" if target.suffix == ".png" else None,
                            filename=None if target.suffix == ".png" else target.name)
