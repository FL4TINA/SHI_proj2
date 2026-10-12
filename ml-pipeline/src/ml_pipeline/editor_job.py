"""기존 실행 명령·import 연결. 실제 작업 코드는 jobs/preprocessing.py에 있다."""
if __name__ == "__main__":
    from ml_pipeline.jobs.preprocessing import main
    main()
else:
    import sys
    from .jobs import preprocessing as _implementation
    sys.modules[__name__] = _implementation
