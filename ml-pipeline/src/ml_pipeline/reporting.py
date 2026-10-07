"""CSV·PNG·Markdown 보고서를 묶는 공통 도구. 그림은 화면 없이 서버에서 만든다."""
import io
import os
from pathlib import Path


def plotting():
    """그림 도구를 준비한다. Docker의 Noto 또는 Windows의 맑은 고딕으로 한글을 표시한다.
    환경변수 ML_PIPELINE_FONT로 다른 한글 폰트 파일도 지정할 수 있다."""
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import font_manager
    import matplotlib.pyplot as plt
    paths = [os.environ.get("ML_PIPELINE_FONT", ""),
             "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "C:/Windows/Fonts/malgun.ttf"]
    for value in paths:
        if value and Path(value).is_file():
            font_manager.fontManager.addfont(value)
            plt.rcParams["font.family"] = font_manager.FontProperties(fname=value).get_name()
            break
    plt.rcParams["axes.unicode_minus"] = False
    return plt


def image_bytes(fig):
    """그림을 PNG 바이트로 돌려주고 닫는다. 저장 위치는 노드가 아니라 Catalog가 결정한다."""
    import matplotlib.pyplot as plt
    buffer = io.BytesIO()
    fig.tight_layout()
    fig.savefig(buffer, format="png", dpi=140)
    plt.close(fig)
    return buffer.getvalue()


def bar_picture(frame, label, value, title, limit=20):
    """표의 상위 항목을 가로 막대로 그린다. 빈 표라도 빈 결과임을 표시하는 그림을 만든다."""
    plt = plotting()
    fig, ax = plt.subplots(figsize=(9, max(4, min(12, .3 * min(limit, len(frame)) + 1.5))))
    rows = frame.head(limit).iloc[::-1]
    import pandas as pd
    values = pd.to_numeric(rows[value], errors="coerce")
    ax.barh(rows[label].astype(str), values.fillna(0), color="#417cd8")
    # 값이 계산되지 않은 항목은 0%로 오해하지 않도록 N/A를 표시한다.
    for index, missing in enumerate(values.isna()):
        if missing:
            ax.text(0, index, "N/A", va="center")
    ax.set_title(title)
    ax.set_xlabel(value)
    ax.grid(axis="x", alpha=.2)
    return image_bytes(fig)
