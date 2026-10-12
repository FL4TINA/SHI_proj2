"""웹 주소의 파일 이름을 화면별 패키지 파일로 연결한다. 임의 경로를 입력받지 않는다."""
from importlib.resources import files

RESOURCE_PATHS = {'editor.html': 'editor/editor.html',
 'editor.css': 'editor/editor.css',
 'editor.js': 'editor/editor.js',
 'preprocessing-rules.js': 'editor/preprocessing-rules.js',
 'workbench.html': 'workbench/workbench.html',
 'workbench.css': 'workbench/workbench.css',
 'workbench.js': 'workbench/workbench.js',
 'workbench-sweep.js': 'workbench/workbench-sweep.js',
 'eda.html': 'eda/eda.html',
 'eda.css': 'eda/eda.css',
 'eda.js': 'eda/eda.js',
 'viz-regions.css': 'viz/viz-regions.css',
 'viz-regions.js': 'viz/viz-regions.js'}
EDITOR_ASSETS = frozenset(name for name in RESOURCE_PATHS if name.endswith((".js", ".css")) and not name.startswith("viz-"))


def resource(name):
    """예: workbench.js → resources/workbench/workbench.js. 설치된 wheel에서도 읽는다."""
    return files("ml_pipeline.resources").joinpath(RESOURCE_PATHS[name])
