"""editor 화면과 API 주소 등록. 서비스 계산 코드와 분리한다."""
from ml_pipeline.web.editor import Editor, table
from ml_pipeline.preprocessing.columns import RAW_COLUMNS, OUTPUT_COLUMNS
from pathlib import Path
import re
from ml_pipeline.web.assets import resource, EDITOR_ASSETS


def register_editor(app, project, enabled=False):
    """입력: FastAPI 앱, 프로젝트 위치, 편집 서비스 사용 여부.
    처리: 웹 화면·설정·미리보기·실행·다운로드 주소를 앱에 등록한다.
    요청을 받는 함수는 아래 checked를 통해 실제 Editor 작업을 호출한다."""
    from fastapi import Body, HTTPException, Request
    from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse

    editor = Editor(project)

    @app.middleware("http")
    async def protect_editor(request: Request, call_next):
        """편집 주소에 오는 요청을 먼저 검사하는 문지기다.
        서비스가 꺼져 있으면 접근을 막고, 변경 요청은 같은 사이트의 JSON 요청인지 확인한다.
        검사를 통과하면 해당 API 함수로 넘긴다."""
        if request.url.path.startswith("/editor"):
            if not enabled:
                return Response("편집 서비스가 꺼져 있습니다. Docker editor 서비스를 실행하세요.", status_code=403)
            if request.method != "GET":
                origin = request.headers.get("origin")
                if (origin and origin.rstrip("/") != str(request.base_url).rstrip("/")) or request.headers.get("sec-fetch-site") == "cross-site":
                    return Response("다른 사이트에서 보낸 변경 요청은 허용하지 않습니다.", status_code=403)
                if request.headers.get("content-type", "").split(";")[0] not in (
                    {"application/octet-stream"} if re.fullmatch(r"/editor/api/workbench/datasets/[a-f0-9]{32}/files", request.url.path)
                    else {"application/json"}
                ):
                    return Response("JSON 요청을 사용하세요.", status_code=415)
        return await call_next(request)

    def checked(function, *args):
        """입력: 실행할 작업 함수와 그 인자.
        처리: 설정·파일·인코딩 오류를 잡아 HTTP 400으로 바꾼다.
        출력: 성공 결과 또는 브라우저가 표시할 설명 있는 오류."""
        try:
            return function(*args)
        except (ValueError, LookupError, FileNotFoundError, UnicodeError) as error:
            raise HTTPException(400, str(error)) from error

    from ml_pipeline.web.eda import register_eda
    register_eda(app, editor, checked)
    from ml_pipeline.web.workbench import register_workbench
    register_workbench(app, editor, checked)

    @app.get("/shi-viz/editor-status")
    def editor_status():
        """편집 서비스가 켜져 있는지 알려 준다.
        Viz는 이 값으로 편집기·EDA 바로가기 링크를 보여 줄지 결정한다."""
        return {"enabled": enabled}

    @app.get("/editor", response_class=HTMLResponse)
    def page():
        """전처리 편집기의 HTML 화면 파일을 반환한다.
        실제 설정 읽기와 작업 실행은 JavaScript가 호출하는 별도 API가 맡는다."""
        return resource("editor.html").read_text()

    @app.get("/editor/assets/{name}")
    def asset(name: str):
        """입력: JS 또는 CSS 파일 이름.
        처리: 정해 둔 웹 파일 이름만 허용해 패키지 안의 내용을 반환한다.
        출력: 브라우저가 사용할 스크립트·스타일. 임의 파일을 읽는 주소가 아니다."""
        if name not in EDITOR_ASSETS:
            raise HTTPException(404)
        return Response(resource(name).read_text(),
                        media_type="application/javascript" if name.endswith(".js") else "text/css")

    def selected_editor(dataset):
        """선택한 업로드 자료만 편집하게 한다. ID 검사 후 서버가 경로를 정한다."""
        if not dataset:
            return editor
        from ml_pipeline.web.workbench import Workbench
        kind, path, _ = checked(Workbench(editor.project).source, dataset)
        if kind != "raw":
            raise HTTPException(400, "컬럼 편집에는 원천 자료를 선택하세요.")
        return Editor(editor.project, path)

    @app.get("/editor/api/config")
    def config(dataset: str = ""):
        """현재 전처리 설정, 기본 컬럼, 방법 목록과 원천 파일 목록을 화면에 보낸다.
        편집기의 선택 상자와 컬럼 이름 입력칸을 처음 채울 때 쓴다."""
        chosen = selected_editor(dataset)
        return {"config": chosen.config(), "raw_columns": RAW_COLUMNS, "output_columns": OUTPUT_COLUMNS,
                "methods": ["mldata", "minimal", "custom_example"],
                "sources": [{"id": index, "name": Path(entry.get("archive", entry.get("path"))).name + " / " + entry["member"], "split": entry["split"]}
                            for index, entry in enumerate(chosen.sources())]}

    @app.get("/editor/api/presets")
    def presets(dataset: str = ""):
        return checked(selected_editor(dataset).presets)

    @app.get("/editor/api/presets/{identifier}")
    def preset(identifier: str, dataset: str = ""):
        return checked(selected_editor(dataset).preset, identifier)

    @app.post("/editor/api/presets")
    def save_preset(payload: dict = Body(...), dataset: str = ""):
        return checked(selected_editor(dataset).save_preset, payload)

    @app.post("/editor/api/inspect")
    def inspect(payload: dict = Body(...), dataset: str = ""):
        """입력: 화면의 CSV 설정과 선택 파일 번호.
        출력: 실제 원천 컬럼 이름과 앞 10행. 사용자가 필수 컬럼을 올바르게 연결할 수 있게 한다."""
        frame = checked(selected_editor(dataset).sample, payload.get("config", {}), payload.get("source", 0))
        return {"columns": list(frame.columns), "sample": table(frame)}

    @app.post("/editor/api/preview")
    def preview(payload: dict = Body(...), dataset: str = ""):
        """화면이 보낸 설정으로 앞 200행의 변경 미리보기를 실행해 반환한다.
        전체 전처리 작업을 시작하는 주소와는 별개다."""
        return checked(selected_editor(dataset).preview, payload.get("config", {}), payload.get("source", 0))

    @app.post("/editor/api/config")
    def save(payload: dict = Body(...), dataset: str = ""):
        """화면이 보낸 설정을 확인하고 로컬 YAML에 저장한 결과를 반환한다."""
        return checked(selected_editor(dataset).save, payload)

    @app.post("/editor/api/jobs")
    def start(payload: dict = Body(...), dataset: str = ""):
        """현재 화면 설정으로 별도 전처리 작업을 시작하고 실행 ID·상태를 반환한다."""
        return checked(selected_editor(dataset).start, payload)

    @app.get("/editor/api/jobs")
    def jobs():
        """최근 실행 기록 최대 20개를 최신순으로 반환한다.
        선택 목록에 필요한 정보만 보내고 긴 로그·결과 표·전체 설정은 제외한다."""
        records = sorted(editor.jobs.glob("*/job.json"), key=lambda path: path.stat().st_mtime, reverse=True)[:20]
        return [{key: value for key, value in checked(editor.job, path.parent.name).items() if key not in ("log", "result", "config")} for path in records]

    @app.get("/editor/api/jobs/{job_id}")
    def job(job_id: str):
        """입력: 실행 ID.
        출력: 그 실행의 상태·최근 로그·완료 결과. 브라우저가 주기적으로 확인한다."""
        return checked(editor.job, job_id)

    @app.post("/editor/api/jobs/{job_id}/cancel")
    def cancel(job_id: str):
        """지정한 실행을 중지하는 요청을 Editor.cancel에 전달한다."""
        return checked(editor.cancel, job_id)

    @app.get("/editor/api/jobs/{job_id}/download")
    def download(job_id: str, format: str = "parquet"):
        """입력: 완료된 실행 ID와 csv/parquet 형식.
        처리: 완료 여부를 확인해 결과 파일이나 CSV 변환 스트림을 반환한다.
        CSV는 작은 묶음씩 변환하여 큰 결과도 통째로 RAM에 올리지 않는다."""
        if checked(editor.job, job_id)["status"] != "completed":
            raise HTTPException(400, "완료된 결과만 내려받을 수 있습니다.")
        path = checked(editor.job_path, job_id) / "03_primary/shop_qa_clean.parquet"
        if format == "parquet":
            return FileResponse(path, filename=f"shop_qa_clean-{job_id}.parquet")
        if format != "csv":
            raise HTTPException(400, "CSV 또는 Parquet를 선택하세요.")

        def chunks():
            """CSV 다운로드 데이터를 조금씩 내놓는다.
            한글을 위한 UTF-8 BOM을 먼저 보내고, Parquet를 10,000행씩 CSV로 변환한다.
            컬럼 이름은 첫 묶음에만 쓰며 빈 파일도 헤더를 제공한다."""
            import pyarrow.parquet as pq

            yield b"\xef\xbb\xbf"
            with pq.ParquetFile(path) as parquet:
                first = True
                for batch in parquet.iter_batches(batch_size=10000):
                    yield batch.to_pandas().to_csv(index=False, header=first).encode("utf-8")
                    first = False
                if first:
                    yield pd.DataFrame(columns=parquet.schema_arrow.names).to_csv(index=False).encode("utf-8")

        return StreamingResponse(chunks(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="shop_qa_clean-{job_id}.csv"'})
