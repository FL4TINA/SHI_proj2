"""workbench 화면과 API 주소 등록. 서비스 계산 코드와 분리한다."""
from ml_pipeline.web.workbench import Workbench
import shutil
from ml_pipeline.web.assets import resource


def register_workbench(app, editor, checked):
    """기존 편집기 접근 검사 아래 작업실 화면·학습·업로드 API를 등록한다."""
    from fastapi import Body, HTTPException, Request
    from fastapi.responses import HTMLResponse
    workbench = Workbench(editor.project)

    @app.get("/editor/workbench", response_class=HTMLResponse)
    def page():
        """받는 사람이 처음 여는 단계별 작업실이다."""
        return resource("workbench.html").read_text(encoding="utf-8")

    @app.get("/editor/api/workbench/source")
    def source_info(identifier: str):
        """②에서 선택한 전처리 파일의 실제 저장 위치와 행 수를 보여 준다."""
        return checked(workbench.source_info, identifier)

    @app.get("/editor/api/workbench/source/download")
    def source_download(identifier: str):
        """서버가 등록한 전처리 파일만 내려받는다. 원천 데이터의 존재는 요구하지 않는다."""
        from fastapi.responses import FileResponse
        info = checked(workbench.source_info, identifier)
        if info["kind"] != "processed":
            raise HTTPException(400, "전처리된 Parquet만 내려받을 수 있습니다.")
        _kind, path, _config = checked(workbench.source, identifier)
        return FileResponse(path, filename="shop_qa_clean.parquet", media_type="application/octet-stream")

    @app.get("/editor/api/workbench/status")
    def status():
        """자료·학습 실행기·기본 학습 설정을 조회한다."""
        return checked(workbench.status)

    @app.get("/editor/api/workbench/jobs")
    def history():
        """실험 결과를 비교할 목록이다."""
        return checked(workbench.history)

    @app.post("/editor/api/workbench/jobs")
    def enqueue(payload: dict = Body(...)):
        """화면에서 확정한 조건을 실제 학습 큐에 예약한다."""
        return checked(workbench.enqueue, payload)

    @app.get("/editor/api/workbench/jobs/{identifier}")
    def job(identifier: str):
        """학습 진행 상황과 최종 정밀도·재사용 비율을 조회한다."""
        return checked(workbench.job, identifier)

    @app.post("/editor/api/workbench/jobs/{identifier}/cancel")
    def cancel(identifier: str):
        """선택한 학습만 중지한다."""
        return checked(workbench.cancel, identifier)

    @app.get("/editor/api/workbench/jobs/{identifier}/sweep.csv")
    def sweep_download(identifier: str):
        from fastapi.responses import FileResponse
        from fastapi import HTTPException
        folder = checked(workbench.job_path, identifier)
        path = folder / "08_reporting/sweep/results.csv"
        if checked(workbench.job, identifier)["status"] != "completed" or not path.is_file():
            raise HTTPException(400, "완료된 변화 비교 결과만 내려받을 수 있습니다.")
        return FileResponse(path, filename="parameter-sweep-" + identifier + ".csv", media_type="text/csv")

    @app.post("/editor/api/workbench/datasets")
    def dataset(payload: dict = Body(...)):
        """업로드 파일을 담을 독립된 자료함을 만든다."""
        return checked(workbench.create_dataset, payload.get("name", "내 자료"), False, payload.get("kind", "raw"))

    @app.post("/editor/api/workbench/demo")
    def demo():
        """버튼 한 번으로 형식 연습용 가상 상담 자료를 준비한다."""
        return checked(workbench.demo)

    @app.post("/editor/api/workbench/datasets/{identifier}/files")
    async def upload(identifier: str, request: Request, filename: str, split: str):
        """브라우저 파일을 조각씩 저장한다. 업로드 중 끊기면 임시 파일만 삭제한다."""
        folder, target = checked(workbench.upload_target, identifier, filename, split)
        temporary = target.with_suffix(target.suffix + ".part")
        count = 0
        registered = False
        # 대형 데이터는 브라우저 업로드 외에 data/01_raw/shop에 직접 넣는 방식도 제공한다.
        limit = 5 * 1024 ** 3
        if shutil.disk_usage(folder).free < 100 * 1024 ** 2:
            raise HTTPException(400, "자료 드라이브의 여유 공간이 부족합니다.")
        try:
            with temporary.open("xb") as stream:
                async for chunk in request.stream():
                    count += len(chunk)
                    if count > limit:
                        raise HTTPException(413, "파일 하나는 최대 5GB입니다. 큰 원천은 data/01_raw/shop, 완성 QA는 data/01_raw/prepared/shop_qa.parquet에 넣으세요.")
                    stream.write(chunk)
            if not count:
                raise HTTPException(400, "파일이 비어 있습니다.")
            # ZIP 중앙 목록과 CSV 존재 여부를 확인한다. 내용을 임의 경로로 풀지 않는다.
            if target.suffix == ".zip":
                import zipfile
                if not zipfile.is_zipfile(temporary):
                    raise HTTPException(400, "올바른 ZIP 파일이 아닙니다.")
                with zipfile.ZipFile(temporary) as archive:
                    if not any(name.lower().endswith(".csv") for name in archive.namelist()):
                        raise HTTPException(400, "ZIP 안에 CSV가 없습니다.")
            audit = None
            if target.suffix == ".parquet":
                from starlette.concurrency import run_in_threadpool
                from ml_pipeline.web.prepared_data import validate_uploaded_qa
                # CPU/디스크 검수를 별도 스레드에서 하여 웹 상태 조회를 막지 않는다.
                audit = await run_in_threadpool(checked, validate_uploaded_qa, temporary)
            temporary.replace(target)
            result = checked(workbench.finish_upload, folder, target, filename, split, count, audit)
            registered = True
            return result
        finally:
            temporary.unlink(missing_ok=True)
            if not registered:
                target.unlink(missing_ok=True)
