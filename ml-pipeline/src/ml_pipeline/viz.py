"""Kedro Viz에 영역 색상 상자와 프로젝트의 웹 작업실을 붙이는 실행기.
흐름도를 불러올 뿐, 앱을 켠다고 전처리나 모델 학습을 실행하지는 않는다."""

import argparse
import os
from ml_pipeline.web.assets import resource
from pathlib import Path


def create_app():
    """현재 프로젝트의 Kedro 노드 정보를 불러와 FastAPI 앱을 만든다.
    편집기 사용 여부를 환경 변수에서 읽고 웹 기능·영역 표시 파일을 등록한다.
    출력: 웹 서버가 실행할 앱."""
    from fastapi.responses import HTMLResponse, Response
    from kedro_viz.api.apps import create_api_app_from_project
    from kedro_viz.server import load_and_populate_data

    project = Path.cwd()
    load_and_populate_data(project)
    app = create_api_app_from_project(project, autoreload=True)
    from ml_pipeline.web.editor import register_editor
    register_editor(app, project, enabled=os.environ.get("ML_PIPELINE_EDITOR") == "1")

    @app.get("/shi-viz/regions.js", include_in_schema=False)
    async def regions_js():
        """확대·축소에 따라 영역 상자를 그리는 JavaScript 파일을 반환한다."""
        return Response(resource("viz-regions.js").read_text(), media_type="application/javascript", headers={"Cache-Control": "no-store"})

    @app.get("/shi-viz/regions.css", include_in_schema=False)
    async def regions_css():
        """영역 상자·제목·범례의 색과 배치를 정하는 CSS를 반환한다."""
        return Response(resource("viz-regions.css").read_text(), media_type="text/css", headers={"Cache-Control": "no-store"})

    @app.middleware("http")
    async def add_regions(request, call_next):
        """Viz의 기본 HTML 응답에 프로젝트 CSS·JS 링크를 붙인다.
        /API 같은 데이터 응답은 그대로 통과시키고, 내용이 달라진 HTML의 길이 정보는 다시 계산하게 한다."""
        response = await call_next(request)
        if request.url.path not in ("/", "/workflow") or response.status_code != 200:
            return response
        content = b"".join([chunk async for chunk in response.body_iterator])
        extension = (
            '<link rel="stylesheet" href="/shi-viz/regions.css">'
            '<script defer src="/shi-viz/regions.js"></script></head>'
        )
        headers = {key: value for key, value in response.headers.items() if key.lower() != "content-length"}
        headers["Cache-Control"] = "no-store"
        return HTMLResponse(content.decode().replace("</head>", extension), headers=headers)

    return app


def main():
    """명령줄의 host·port·autoreload 옵션을 읽고 Uvicorn 웹 서버를 실행한다.
    autoreload는 코드·설정을 수정했을 때 다시 읽는 개발용 기능이다."""
    import uvicorn

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=4141)
    parser.add_argument("--autoreload", action="store_true")
    args = parser.parse_args()
    options = {}
    if args.autoreload:
        options.update(reload=True, reload_dirs=["src", "conf"], reload_includes=["*.py", "*.yml", "*.yaml", "*.js", "*.css"])
    uvicorn.run("ml_pipeline.viz:create_app", factory=True, host=args.host, port=args.port, **options)


if __name__ == "__main__":
    main()
