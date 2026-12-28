// 데이터 탐색 화면 제어. 표본 통계는 서버에서 계산하고, 이 파일은 선택·차트·비교·다운로드를 맡는다.
(() => {
  "use strict";
  const $ = id => document.getElementById(id), colors = ["#ac9aff", "#62dca5", "#47c9ff", "#ffbf69"];
  // primary는 분석 자료, comparison은 비교 자료다. generation은 오래된 요청 결과를 구분하는 번호다.
  let primary, comparison, reports, generation = 0;
  const fmt = value => value == null ? "—" : Number(value).toLocaleString("ko-KR", {maximumFractionDigits: 2});
  const pct = value => value == null ? "—" : `${fmt(value * 100)}%`;
  // 글자와 속성을 넣어 HTML 요소를 만든다. 값은 textContent로 넣어 자료가 HTML로 해석되지 않게 한다.
  function node(tag, text, attrs = {}) {
    const item = document.createElement(tag); if (text != null) item.textContent = text;
    Object.entries(attrs).forEach(([key, value]) => item.setAttribute(key, value)); return item;
  }
  // 차트에 쓸 SVG 도형·글자 요소를 만든다. SVG는 일반 HTML과 다른 네임스페이스를 사용한다.
  function svgNode(tag, attrs = {}, text) {
    const item = document.createElementNS("http://www.w3.org/2000/svg", tag);
    Object.entries(attrs).forEach(([key, value]) => item.setAttribute(key, value));
    if (text != null) item.textContent = text; return item;
  }
  // 지정한 화면 영역에 크기가 자동 조절되는 SVG 차트판을 만든다.
  function plot(target, width, height, label) {
    const svg = svgNode("svg", {viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": label});
    $(target).replaceChildren(svg); return svg;
  }
  // 분석 상태 또는 오류를 표시한다. 그래프 계산은 서버 API가 맡는다.
  function message(text, error = false) { $("message").textContent = text; $("message").className = error ? "error" : "success"; }
  // EDA 서버에서 JSON을 읽는다. HTTP 실패면 서버가 알려 준 오류 문구를 표시할 수 있게 예외를 낸다.
  async function api(path) {
    const response = await fetch(path); const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "데이터를 읽지 못했습니다."); return data;
  }
  // 컬럼 이름과 행 목록으로 표를 그린다. 긴 값은 마우스를 올려 전체 내용을 확인할 수 있다.
  function table(target, headers, rows) {
    const element = node("table"), head = node("tr"), body = node("tbody");
    headers.forEach(value => head.append(node("th", value))); element.append(node("thead")); element.firstChild.append(head);
    rows.forEach(row => {const tr = node("tr"); row.forEach(value => {const td = node("td", value == null ? "—" : String(value)); td.title = td.textContent; tr.append(td);}); body.append(tr);});
    element.append(body); $(target).replaceChildren(element);
  }
  // 컬럼 선택 목록을 바꾼다. 이전 선택이 남아 있으면 유지하고, 아니면 알맞은 기본 컬럼을 고른다.
  function select(id, names, preferred) {
    const value = $(id).value; $(id).replaceChildren(...names.map(name => node("option", name, {value: name})));
    $(id).value = names.includes(value) ? value : names.find(name => preferred.includes(name)) || names[0] || "";
  }
  // 분석 행 수·결측치 같은 핵심 숫자를 카드들로 표시한다.
  function cards(target, values) { $(target).replaceChildren(...values.map(([label, value]) => {const item = node("div", null, {class: "metric"}); item.append(node("span", label), node("strong", value)); return item;})); }
  // 각 그래프의 색상이 어떤 자료나 방법을 뜻하는지 범례를 붙인다.
  function key(target, labels) {
    const element = node("div", null, {class: "chart-key"});
    labels.forEach((label, index) => {const item = node("span"), swatch = node("i"); swatch.style.background = colors[index % colors.length]; item.append(swatch, document.createTextNode(label)); element.append(item);});
    $(target).append(element);
  }
  // 이름별 건수 또는 비율을 가로 막대로 그린다. 막대에 마우스를 올리면 정확한 값을 볼 수 있다.
  function bars(target, rows, labels, percent = false) {
    if (!rows.length) {$(target).textContent = "비어 있지 않은 값이 없습니다."; return;}
    const width = 600, left = 180, right = 75, rowHeight = 22 * labels.length + 13, height = rows.length * rowHeight + 10;
    const max = percent ? 1 : Math.max(1, ...rows.flatMap(row => row.values));
    const svg = plot(target, width, height, "컬럼 또는 값별 막대 그래프");
    rows.forEach((row, index) => {
      const label = svgNode("text", {x: left - 12, y: index * rowHeight + 17, "text-anchor": "end"}, row.label.length > 18 ? row.label.slice(0, 17) + "…" : row.label);
      label.append(svgNode("title", {}, row.label)); svg.append(label);
      row.values.forEach((value, group) => {
        const y = index * rowHeight + group * 22 + 3, bar = svgNode("rect", {x: left, y, width: Math.max(0, value / max * (width - left - right)), height: 16, rx: 3, fill: colors[group]});
        bar.append(svgNode("title", {}, `${labels[group]} · ${row.label}: ${percent ? pct(value) : fmt(value)}`));
        svg.append(bar, svgNode("text", {x: width - right + 8, y: y + 13}, percent ? pct(value) : fmt(value)));
      });
    });
    key(target, labels);
  }
  // 서버가 계산한 구간별 건수로 분포를 그린다. 분석·비교 자료는 각각의 그래프로 표시한다.
  function histogram(target, distributions, labels) {
    const available = distributions.map((data, index) => ({data, label: labels[index], color: colors[index]})).filter(item => item.data?.count);
    if (!available.length) {$(target).textContent = "이 컬럼에서 분석할 값이 없습니다."; return;}
    const width = 600, height = 240 * available.length, svg = plot(target, width, height, "분포 히스토그램");
    available.forEach((item, group) => {
      const top = 240 * group, bins = item.data.histogram, max = Math.max(1, ...bins.map(bin => bin.count));
      svg.append(svgNode("text", {x: 45, y: top + 20}, item.label), svgNode("line", {x1: 45, y1: top + 190, x2: 575, y2: top + 190, class: "axis"}));
      const step = 530 / bins.length;
      bins.forEach((bin, index) => {
        const h = 140 * bin.count / max, rect = svgNode("rect", {x: 45 + index * step + 1, y: top + 190 - h, width: Math.max(1, step - 2), height: h, fill: item.color, rx: 2});
        rect.append(svgNode("title", {}, `${fmt(bin.low)} ≤ 값 ${index === bins.length - 1 ? "≤" : "<"} ${fmt(bin.high)}: ${fmt(bin.count)}건`)); svg.append(rect);
      });
      svg.append(svgNode("text", {x: 45, y: top + 212}, fmt(bins[0].low)), svgNode("text", {x: 575, y: top + 212, "text-anchor": "end"}, fmt(bins.at(-1).high)), svgNode("text", {x: 45, y: top + 43}, `최대 구간 ${fmt(max)}건 · 유효값 ${fmt(item.data.count)}건`));
    });
  }
  // 현재 분석 결과에서 선택한 이름의 컬럼 통계를 찾는다.
  function find(data, name) {return data?.columns.find(column => column.name === name);}
  // 선택 컬럼의 상위 값 분포를 그린다. 비교 자료도 자기 상위값을 따로 그려 누락 값을 0건으로 오해하지 않게 한다.
  function drawCategory() {
    const first = find(primary, $("category-column").value), second = find(comparison, $("compare-category").value);
    const columns = second ? [first, second] : [first];
    $("category-chart").replaceChildren();
    columns.forEach((column, index) => {
      const id = `category-part-${index}`, part = node("div", null, {id}); $("category-chart").append(part);
      bars(id, (column?.top || []).map(item => ({label: item.label, values: [item.count]})), [`${index ? "비교" : "분석"} · ${column?.name || ""}`]);
    });
    $("category-note").textContent = columns.map((column, index) => `${index ? "비교" : "분석"}: 고유값 ${fmt(column?.unique)}개 · 상위 12개 밖 ${fmt(column?.other)}건`).join(" / ") + ". 각 컬럼의 상위 값만 표시합니다.";
  }
  // 선택한 컬럼의 글자 수 또는 숫자 분포와 평균·사분위·표준편차 표를 그린다.
  function drawValues() {
    const measure = $("measure").value, columns = [find(primary, $("value-column").value), find(comparison, $("compare-value").value)].filter(Boolean);
    const labels = columns.map((column, index) => `${index ? "비교" : "분석"} · ${column.name}`);
    histogram("value-chart", columns.map(column => column[measure]), labels);
    const stats = ["min", "q1", "median", "mean", "q3", "max", "std", "iqr_outliers"];
    table("value-stats", ["자료", "최솟값", "Q1", "중앙값", "평균", "Q3", "최댓값", "표준편차", "IQR 밖"], columns.map((column, index) => [labels[index], ...stats.map(key => fmt(column[measure]?.summary[key]))]));
  }
  // Pearson 상관계수를 색이 있는 표로 표시한다. 셀의 툴팁에는 함께 관측된 행 수를 넣는다.
  function drawCorrelation() {
    const {columns, values, pairs} = primary.correlation;
    if (!columns.length) {$("correlation").textContent = "숫자 또는 기본 문장 길이 컬럼이 없습니다."; return;}
    table("correlation", ["컬럼", ...columns], columns.map((name, index) => [name, ...values[index].map(fmt)]));
    $("correlation").querySelectorAll("tbody tr").forEach((row, i) => [...row.children].slice(1).forEach((cell, j) => {
      const value = values[i][j]; cell.title = `${columns[i]} ↔ ${columns[j]} · 함께 관측된 ${fmt(pairs[i][j])}행 · r=${fmt(value)}`;
      if (value != null) cell.style.background = value < 0 ? `rgba(255,140,120,${Math.abs(value) * .55})` : `rgba(98,220,165,${Math.abs(value) * .45})`;
    }));
  }
  // 분석 결과를 카드·범위 안내·비교 표·차트·실제 10행에 반영한다. 전체 행 수와 표본 행 수를 구분한다.
  function render() {
    $("results").hidden = false; $("export").disabled = false;
    const total = primary.total_rows == null ? "전체 행 수 미집계" : `전체 ${fmt(primary.total_rows)}행`;
    $("scope").textContent = `${primary.dataset.label} · 단위: ${primary.dataset.unit} · ${total} / 분석 ${fmt(primary.rows)}행 · ${primary.truncated ? "앞부분 표본" : "이 파일의 전체 행"}. ${primary.sampling}`;
    const cells = primary.rows * primary.column_count;
    cards("cards", [["전체 행 수", primary.total_rows == null ? "미집계" : fmt(primary.total_rows)], ["분석 행 수", fmt(primary.rows)], ["컬럼", fmt(primary.column_count)], ["결측 셀", fmt(primary.missing_cells)], ["결측 셀 비율", pct(cells ? primary.missing_cells / cells : 0)], ["중복 행 · 표본", fmt(primary.duplicate_rows)]]);
    $("comparison-section").hidden = !comparison;
    document.querySelectorAll(".compare-field").forEach(item => item.hidden = !comparison);
    if (comparison) table("comparison-table", ["자료", "단위", "전체 행", "분석 행", "컬럼", "결측 셀 비율", "중복 행"], [primary, comparison].map(data => [data.dataset.label, data.dataset.unit, fmt(data.total_rows), fmt(data.rows), fmt(data.column_count), pct(data.rows * data.column_count ? data.missing_cells / (data.rows * data.column_count) : 0), fmt(data.duplicate_rows)]));
    const missing = [...primary.columns].sort((a, b) => b.missing_rate - a.missing_rate).slice(0, 20);
    bars("missing-chart", missing.map(column => ({label: column.name, values: [column.missing_rate]})), ["분석 표본의 비어 있는 비율"], true);
    const names = primary.columns.map(column => column.name), others = comparison?.columns.map(column => column.name) || [];
    select("category-column", names, ["category", "카테고리", "intent_clean", "인텐트"]);
    select("value-column", names, ["text", "발화문", "문의", "reply", "답변"]);
    select("compare-category", others, [$("category-column").value, "category", "카테고리"]);
    select("compare-value", others, [$("value-column").value, "text", "문의", "발화문"]);
    drawCategory(); drawValues(); drawCorrelation();
    table("column-table", ["컬럼", "저장 타입", "결측", "결측 비율", "고유값", "중복 값", "평균 글자 수", "숫자 평균"], primary.columns.map(column => [column.name, column.dtype, fmt(column.missing), pct(column.missing_rate), fmt(column.unique), fmt(column.repeated), fmt(column.length.summary.mean), fmt(column.numeric?.summary.mean)]));
    table("sample", primary.sample.columns, primary.sample.data);
  }
  // 선택한 자료·비교 자료의 표본 통계를 함께 요청한다. 분석 중 버튼을 잠그고 가장 최근 요청 결과만 반영한다.
  async function analyze() {
    const current = ++generation; $("analyze").disabled = true; $("export").disabled = true;
    message("파일을 읽고 통계를 계산하는 중…");
    const limit = $("limit").value, query = id => `/editor/api/eda/profile?dataset=${encodeURIComponent(id)}&limit=${limit}`;
    try {
      const results = await Promise.all([api(query($("dataset").value)), $("compare").value ? api(query($("compare").value)) : Promise.resolve(null)]);
      if (current !== generation) return;
      [primary, comparison] = results; render(); message(`분석 완료 · ${fmt(primary.rows)}행. 그래프는 분석한 행 기준입니다.`);
    } catch (error) {message(error.message, true); $("results").hidden = true;} finally {if (current === generation) $("analyze").disabled = false;}
  }
  // 검증 보고서의 임계값별 정밀도 또는 적중률을 방법별 선 그래프로 그린다.
  function drawCurve() {
    const records = (reports?.curves || []).filter(row => Number.isFinite(row.threshold) && Number.isFinite(row[$("curve-metric").value]));
    if (!records.length) {$("curve-chart").textContent = "검증 곡선 보고서가 없습니다."; return;}
    const metric = $("curve-metric").value, methods = [...new Set(records.map(row => row.method))], low = Math.min(...records.map(row => row.threshold)), high = Math.max(...records.map(row => row.threshold));
    const x = value => 60 + (value - low) / (high - low || 1) * 490, y = value => 245 - value * 200;
    const svg = plot("curve-chart", 600, 290, "검증 데이터에서 임계값에 따른 정밀도 또는 적중률");
    [0, .25, .5, .75, 1].forEach(value => svg.append(svgNode("line", {x1: 60, y1: y(value), x2: 550, y2: y(value), class: "axis", opacity: .4}), svgNode("text", {x: 48, y: y(value) + 4, "text-anchor": "end"}, pct(value))));
    methods.forEach((method, index) => {
      const points = records.filter(row => row.method === method).sort((a, b) => a.threshold - b.threshold), color = colors[index % colors.length];
      svg.append(svgNode("polyline", {points: points.map(row => `${x(row.threshold)},${y(row[metric])}`).join(" "), fill: "none", stroke: color, "stroke-width": 2}));
      points.forEach(row => {const dot = svgNode("circle", {cx: x(row.threshold), cy: y(row[metric]), r: 3, fill: color}); dot.append(svgNode("title", {}, `${method} · 임계값 ${row.threshold} · ${metric}: ${pct(row[metric])} · ${fmt(row.hits)}건`)); svg.append(dot);});
    });
    svg.append(svgNode("text", {x: 60, y: 266}, fmt(low)), svgNode("text", {x: 550, y: 266, "text-anchor": "end"}, fmt(high)), svgNode("text", {x: 305, y: 286, "text-anchor": "middle"}, "임계값")); key("curve-chart", methods);
  }
  // 마지막 저장된 모델 평가를 읽어 방법 비교와 검증 곡선을 보여 준다. 모델 학습을 실행하지 않는다.
  async function loadReports() {
    try {
      reports = await api("/editor/api/eda/reports");
      renderResearch();
      if (!reports.metrics && !reports.comparison) {$("reports-message").textContent = "아직 저장된 평가 결과가 없습니다. 학습·평가 후 자동으로 표시됩니다."; return;}
      $("reports").hidden = false;
      const model = reports.metrics?.lightgbm;
      cards("model-cards", [["테스트 문의", fmt(reports.metrics?.rows)], ["LightGBM 적중률", pct(model?.hit_rate)], ["LightGBM 의도 일치율", pct(model?.precision)], ["후보 ROC AUC", fmt(reports.metrics?.candidate_roc_auc)]]);
      table("model-comparison", ["방법", "임계값", "적중 건수", "적중률", "의도 일치율", "검증 목표 달성"], (reports.comparison || []).map(row => [row.method, fmt(row.threshold), fmt(row.hits), pct(row.hit_rate), pct(row.precision), row.achievable_on_val ? "예" : "아니오"])); drawCurve();
    } catch (error) {$("reports-message").textContent = error.message;}
  }
  // 전체 집계와 비교 모델의 실제 결과를 표시한다. 파일 이름은 textContent로 넣어 HTML 실행을 막는다.
  function renderResearch() {
    if (!reports.full_eda && !reports.research && !(reports.files || []).length) return;
    $("research-section").hidden = false;
    const full = reports.full_eda;
    if (full) cards("full-eda-cards", [["전체 문의", fmt(full.rows)], ["상담 수", fmt(full.consultations)], ["업종", fmt(full.categories)], ["정리된 의도", fmt(full.clean_intents)], ["반복 표현 발화", pct(full.repeated_utterance_rate)], ["연결 답장 사실비율", pct(full.answered_fact_rate)]]);
    table("research-comparison", ["모델", "AP (후보)", "AUC (후보)", "val 기준", "test 적중률", "test 의도 일치율"], (reports.research || []).map(row => [row.model, fmt(row.candidate_ap), fmt(row.candidate_roc_auc), fmt(row.threshold), pct(row.hit_rate), pct(row.precision)]));
    table("research-ablation", ["뺀 묶음", "특징 수", "test 적중률", "변화 (%p)"], (reports.ablation || []).map(row => [row.model, fmt(row.feature_count), pct(row.hit_rate), fmt(row.hit_rate_change_pp)]));
    const container = $("research-files"); container.replaceChildren();
    (reports.files || []).forEach(file => {
      const link = document.createElement("a");
      link.href = `/editor/api/eda/files/${encodeURIComponent(file.group)}/${encodeURIComponent(file.name)}`;
      link.textContent = `${file.group} / ${file.name}`;
      if (file.name.endsWith(".png")) {
        const detail = document.createElement("details"), title = document.createElement("summary"), picture = document.createElement("img");
        title.textContent = link.textContent; picture.alt = file.name; picture.loading = "lazy";
        detail.append(title, picture, link); detail.addEventListener("toggle", () => { if (detail.open && !picture.getAttribute("src")) picture.src = link.href; });
        container.append(detail);
      } else { link.className = "report-download"; container.append(link); }
    });
  }
  $("analyze").onclick = analyze;
  ["category-column", "compare-category"].forEach(id => $(id).onchange = drawCategory);
  ["value-column", "compare-value", "measure"].forEach(id => $(id).onchange = drawValues);
  $("curve-metric").onchange = drawCurve;
  // 통계와 분석 범위를 JSON으로 내려받는다. 서버에 새 모델이나 결과를 저장하는 버튼은 아니다.
  $("export").onclick = () => {
    const blob = new Blob([JSON.stringify({primary, comparison, reports}, null, 2)], {type: "application/json"});
    const url = URL.createObjectURL(blob), link = node("a", null, {href: url, download: "eda-report.json"}); link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  // 처음에는 기본 전처리 결과를 우선 선택하고, 없으면 사용 가능한 첫 자료를 분석한다.
  api("/editor/api/eda/datasets").then(datasets => {
    $("dataset").replaceChildren(...datasets.map(item => node("option", item.label, {value: item.id})));
    $("compare").append(...datasets.map(item => node("option", item.label, {value: item.id})));
    if (!datasets.length) {message("원천 ZIP/CSV 또는 전처리 결과를 먼저 넣어주세요.", true); $("analyze").disabled = true; return;}
    $("dataset").value = datasets.some(item => item.id === "shop_qa_clean") ? "shop_qa_clean" : datasets[0].id;
    analyze();
  }).catch(error => message(error.message, true));
  loadReports();
})();
