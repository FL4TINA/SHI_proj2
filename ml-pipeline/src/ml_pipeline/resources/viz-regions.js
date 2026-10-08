// Kedro Viz의 실제 SVG 노드 위치를 따라 다섯 단계의 큰 색상 상자를 표시한다.
/* Project-owned overlay: follow the actual Kedro SVG layout, including zoom/pan. */
(() => {
  "use strict";
  const url = new URL(window.location.href);
  if (url.pathname === "/" && !url.searchParams.has("expandAllPipelines")) {
    url.searchParams.set("expandAllPipelines", "true");
    window.location.replace(url);
    return;
  }
  // 노드가 속한 영역 이름과 다섯 가지 색상이다. 파이프라인에 등록한 한글 영역 이름과 맞춘다.
  const stages = [
    { id: "01_전처리", label: "01 전처리", color: "#47c9ff" },
    { id: "02_임베딩과캐시", label: "02 임베딩 · 캐시", color: "#b69cff" },
    { id: "03_재사용판단학습", label: "03 재사용 판단 학습", color: "#ffbf69" },
    { id: "04_성능평가", label: "04 성능 평가", color: "#62dca5" },
    { id: "05_EDA와비교실험", label: "05 EDA · 비교 실험 · 보고서", color: "#f38dd0" },
  ];
  const membership = new Map();
  let enabled = true, pending = false, previous = "";
  const svgNS = "http://www.w3.org/2000/svg";
  // 영역 표시용 SVG 도형 또는 글자 요소를 만든다.
  function element(name, attrs, text) {
    const node = document.createElementNS(svgNS, name);
    Object.entries(attrs).forEach(([key, value]) => node.setAttribute(key, value));
    if (text) node.textContent = text;
    return node;
  }
  // 다섯 단계의 색상 범례·상자 숨김 버튼을 만든다. 편집 서비스가 켜졌으면 편집기·EDA 링크도 붙인다.
  function legend() {
    if (document.querySelector(".shi-viz-legend")) return;
    const panel = document.createElement("div");
    panel.className = "shi-viz-legend";
    panel.setAttribute("aria-label", "파이프라인 영역 색상");
    for (const stage of stages) {
      const label = document.createElement("span"), swatch = document.createElement("i");
      swatch.style.setProperty("--stage-color", stage.color);
      label.append(swatch, document.createTextNode(stage.label)); panel.append(label);
    }
    const button = document.createElement("button");
    button.textContent = "영역 숨기기";
    button.setAttribute("aria-pressed", "true");
    button.onclick = () => {
      enabled = !enabled;
      button.textContent = enabled ? "영역 숨기기" : "영역 보이기";
      button.setAttribute("aria-pressed", String(enabled));
      previous = ""; schedule();
    };
    panel.append(button); document.body.append(panel);
    fetch("/shi-viz/editor-status").then(response => response.json()).then(status => {
      if (status.enabled) {
        const link = document.createElement("a");
        link.href = "/editor"; link.textContent = "전처리 편집 ↗";
        link.style.color = "inherit"; panel.append(link);
        const eda = document.createElement("a");
        eda.href = "/editor/eda"; eda.textContent = "데이터 탐색 · EDA ↗";
        eda.style.color = "inherit"; panel.append(eda);
      }
    }).catch(() => {});
  }
  // 현재 노드 위치에서 단계별 외곽 범위를 구해 큰 색상 상자를 그린다. 확대·축소 상태에서도 제목이 읽히도록 크기를 조절한다.
  function draw() {
    pending = false;
    const nodes = document.querySelector("svg #nodes");
    const parent = nodes?.parentNode;
    const panel = document.querySelector(".shi-viz-legend");
    if (panel) panel.hidden = !nodes || window.location.pathname !== "/";
    if (!parent || window.location.pathname !== "/") return;
    legend();
    const groups = new Map(stages.map(stage => [stage.id, []]));
    // 노드별 좌표를 상자를 그릴 부모 좌표로 바꾼다. 화면 이동·확대 배율도 함께 고려한다.
    const inverse = parent.getCTM()?.inverse();
    if (!inverse) return;
    const screen = parent.getScreenCTM();
    const zoom = Math.hypot(screen.a, screen.b);
    const titleSize = Math.max(23, 13 / zoom);
    for (const node of nodes.querySelectorAll(".pipeline-node")) {
      const id = node.getAttribute("data-id");
      const fullName = node.getAttribute("data-node-fullname") || "";
      const stage = stages.find(item => id === item.id || fullName.startsWith(item.id + "."))?.id || membership.get(id);
      if (!groups.has(stage) || !node.getCTM() || getComputedStyle(node).display === "none") continue;
      const box = node.getBBox(), matrix = inverse.multiply(node.getCTM());
      for (const [x, y] of [[box.x, box.y], [box.x + box.width, box.y], [box.x, box.y + box.height], [box.x + box.width, box.y + box.height]]) {
        groups.get(stage).push(new DOMPoint(x, y).matrixTransform(matrix));
      }
    }
    const boxes = stages.flatMap(stage => {
      const points = groups.get(stage.id);
      if (!points.length) return [];
      const left = Math.min(...points.map(p => p.x)) - 28;
      const top = Math.min(...points.map(p => p.y)) - Math.max(54, titleSize + 24);
      const right = Math.max(...points.map(p => p.x)) + 28;
      const bottom = Math.max(...points.map(p => p.y)) + 28;
      return [{ ...stage, x: left, y: top, width: right - left, height: bottom - top }];
    });
    // 외곽 범위가 그대로면 다시 그리지 않아 불필요한 화면 작업을 줄인다.
    const signature = JSON.stringify([enabled, Math.round(titleSize), boxes.map(b => [b.id, ...[b.x, b.y, b.width, b.height].map(Math.round)])]);
    let overlay = parent.querySelector(":scope > .shi-viz-regions");
    if (signature === previous && overlay) return;
    previous = signature;
    if (!overlay) {
      overlay = element("g", { class: "shi-viz-regions", "aria-hidden": "true" });
      parent.insertBefore(overlay, parent.firstChild);
    }
    overlay.replaceChildren();
    overlay.style.display = enabled ? "" : "none";
    for (const box of boxes) {
      const region = element("g", { "data-stage": box.id });
      region.append(element("rect", {
        x: box.x, y: box.y, width: box.width, height: box.height, rx: 16,
        fill: box.color, "fill-opacity": .11, stroke: box.color,
        "stroke-opacity": .85, "stroke-width": 2.5, "vector-effect": "non-scaling-stroke",
      }), element("text", { x: box.x + 18, y: box.y + titleSize + 8, fill: box.color,
        style: `font-size:${titleSize}px;stroke-width:${5 / zoom}px` }, box.label));
      overlay.append(region);
    }
  }
  // 여러 화면 변경이 있어도 다음 화면 프레임에서 한 번만 상자를 다시 그리도록 예약한다.
  function schedule() {
    if (!pending) { pending = true; window.requestAnimationFrame(draw); }
  }
  // Viz가 노드를 펼치거나 위치를 바꾸면 상자를 다시 그린다. 상자 자신의 변경은 무시한다.
  const observer = new MutationObserver(changes => {
    if (changes.some(change => !change.target.closest?.(".shi-viz-regions, .shi-viz-legend"))) schedule();
  });
  observer.observe(document.body, { subtree: true, childList: true, attributes: true,
    attributeFilter: ["transform", "class", "data-id", "data-node-fullname"] });
  window.addEventListener("resize", schedule);
  // Kedro 그래프 정보를 읽어 각 노드가 어느 단계에 속하는지 알아 둔다.
  fetch("/api/main").then(response => {
    if (!response.ok) throw new Error("Cannot read Kedro Viz graph");
    return response.json();
  }).then(data => {
    for (const node of data.nodes) {
      const owners = (node.modular_pipelines || []).filter(id => stages.some(stage => stage.id === id));
      if (owners.length === 1) membership.set(node.id, owners[0]);
    }
    schedule();
  }).catch(error => console.warn("Stage boundaries:", error));
  schedule();
})();
