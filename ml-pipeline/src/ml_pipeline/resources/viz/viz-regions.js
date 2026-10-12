// Kedro Viz의 영역 상자·선 색상·선택한 작업의 연결 강조를 표시한다.
/* Project-owned overlay: follow the actual Kedro SVG layout, including zoom/pan. */
(() => {
  "use strict";
  const url = new URL(window.location.href);
  const workflowPage=["/","/workflow"].includes(url.pathname);
  // 처음에는 큰 단계만 보인다. 명시적인 공유 링크의 펼침/필터 선택은 유지한다.
  if(workflowPage&&(!url.searchParams.has("expandAllPipelines")||!url.searchParams.has("types"))){
    if(!url.searchParams.has("expandAllPipelines"))url.searchParams.set("expandAllPipelines","false");
    if(!url.searchParams.has("types"))url.searchParams.set("types","nodes");
    window.location.replace(url);return;
  }
  const overview=url.searchParams.get("expandAllPipelines")!=="true";
  // 단계 이름·색·집중해서 볼 실제 파이프라인을 연결한다.
  const stages = [
    { id: "01_전처리", label: "01 전처리", color: "#47c9ff", pipeline: "data_processing" },
    { id: "02_임베딩과캐시", label: "02 임베딩 · 캐시", color: "#b69cff", pipeline: "cache_building" },
    { id: "03_재사용판단학습", label: "03 재사용 판단 학습", color: "#ffbf69", pipeline: "verifier_training" },
    { id: "04_성능평가", label: "04 성능 평가", color: "#62dca5", pipeline: "evaluation" },
    { id: "05_EDA와비교실험", label: "05 EDA · 비교 실험 · 보고서", color: "#f38dd0", pipeline: "research" },
    { id: "06_파라미터변화비교", label: "06 파라미터 변화 비교", color: "#68dedb", pipeline: "parameter_sweep" },
  ];
  const membership = new Map();
  let enabled = !overview, pending = false, previous = "";
  let graphData=null,previousEdgeSelection="";
  const svgNS = "http://www.w3.org/2000/svg";
  const edgeNodes=new Map(),edgeParents=new Map(),edgeStages=new Map();
  // 자료가 여러 영역에서 쓰여도, 그 자료를 만든 작업의 색을 찾아 기억한다.
  function setEdgeGraph(data){
    edgeNodes.clear();edgeParents.clear();edgeStages.clear();
    for(const node of data.nodes||[])edgeNodes.set(node.id,node);
    for(const edge of data.edges||[]){
      if(!edgeParents.has(edge.target))edgeParents.set(edge.target,[]);
      edgeParents.get(edge.target).push(edge.source);
    }
  }
  function edgeStage(id,fallback={},seen=new Set()){
    const direct=stages.find(stage=>stage.id===id);if(direct)return direct.id;
    if(edgeStages.has(id))return edgeStages.get(id);
    if(seen.has(id))return null;seen.add(id);
    const node=edgeNodes.get(id)||fallback,type=node.type;
    if(type==="parameters")return null;
    const full=node.full_name||node.fullName||"";
    const named=stages.find(stage=>full.startsWith(stage.id+"."));
    if(named)return named.id;
    if(type==="data"){
      const producers=new Set((edgeParents.get(id)||[]).map(parent=>edgeStage(parent,{},new Set(seen))).filter(Boolean));
      if(producers.size){const result=producers.size===1?[...producers][0]:null;edgeStages.set(id,result);return result;}
    }
    const owners=(node.modular_pipelines||node.modularPipelines||[]).filter(id=>stages.some(stage=>stage.id===id));
    const result=owners.length===1?owners[0]:null;edgeStages.set(id,result);return result;
  }
  function edgeAppearance(info){
    const source=typeof info.source==="object"?info.source.id:info.source;
    const node=edgeNodes.get(source)||info.sourceNode||{};
    if(node.type==="parameters")return {key:"parameters",color:"#95a4b8",parameter:true};
    const id=edgeStage(source,node),stage=stages.find(stage=>stage.id===id);
    return {key:stage?String(stages.indexOf(stage)):"neutral",color:stage?.color||"#788ba3",parameter:false};
  }
  function toggleClass(node,name,on){if(node.classList.contains(name)!==on)node.classList.toggle(name,on);}
  function edgeMarkers(svg){
    let defs=svg.querySelector("defs.shi-viz-edge-markers");
    if(!defs){defs=element("defs",{class:"shi-viz-edge-markers"});svg.insertBefore(defs,svg.firstChild);}
    const original=svg.querySelector("marker#pipeline-arrowhead");if(!original)return false;
    for(const [key,color] of [...stages.map((stage,index)=>[String(index),stage.color]),["parameters","#95a4b8"],["neutral","#788ba3"]]){
      const id="shi-viz-arrow-"+key;if(defs.querySelector("#"+id))continue;
      const marker=original.cloneNode(true);marker.setAttribute("id",id);marker.removeAttribute("class");
      for(const path of marker.querySelectorAll("path,polygon"))path.style.setProperty("fill",color,"important");
      defs.append(marker);
    }
    return true;
  }
  // 선과 화살촉은 같은 색. 클릭한 노드에 직접 연결된 선만 굵게 보여 준다.
  function styleEdges(svg){
    const selected=new Set([...svg.querySelectorAll(".pipeline-node--selected")].map(node=>node.getAttribute("data-id")));
    const signature=[...selected].sort().join("|");
    // 노드 설명 패널을 읽을 공간을 확보한다. 같은 선택에서 수동으로 펼친 도구는 다시 접지 않는다.
    if(signature&&signature!==previousEdgeSelection){
      const panel=document.querySelector(".shi-viz-legend"),fold=panel?.querySelector(".shi-viz-header button");
      if(panel&&fold){toggleClass(panel,"shi-viz-legend--collapsed",true);fold.textContent="펼치기";fold.setAttribute("aria-expanded","false");fold.setAttribute("aria-label","흐름도 보기 도구 펼치기");}
    }
    previousEdgeSelection=signature;
    const markersReady=edgeMarkers(svg);
    for(const edge of svg.querySelectorAll(".pipeline-edge")){
      const info=edge.__data__;if(!info?.source||!info?.target)continue;
      const look=edgeAppearance(info),source=typeof info.source==="object"?info.source.id:info.source,target=typeof info.target==="object"?info.target.id:info.target;
      const focus=selected.has(source)||selected.has(target),faded=selected.size>0&&!focus;
      toggleClass(edge,"shi-viz-edge",true);toggleClass(edge,"shi-viz-edge--parameter",look.parameter);
      toggleClass(edge,"shi-viz-edge--focus",focus);toggleClass(edge,"shi-viz-edge--faded",faded);
      edge.style.setProperty("--shi-edge-color",look.color);
      const marker="url(#shi-viz-arrow-"+look.key+")";
      if(markersReady)for(const path of edge.querySelectorAll(":scope > path"))if(path.getAttribute("marker-end")!==marker)path.setAttribute("marker-end",marker);
    }
  }
  // 영역 표시용 SVG 도형 또는 글자 요소를 만든다.
  function element(name, attrs, text) {
    const node = document.createElementNS(svgNS, name);
    Object.entries(attrs).forEach(([key, value]) => node.setAttribute(key, value));
    if (text) node.textContent = text;
    return node;
  }
  // Kedro가 지원하는 URL 옵션으로 보기만 전환한다. 학습·설정·실행 파일은 바꾸지 않는다.
  function viewLink(label,expand,types,pipeline){
    const link=document.createElement("a"),target=new URL(window.location.href);
    target.searchParams.set("expandAllPipelines",String(expand));target.searchParams.set("types",types);
    target.searchParams.delete("sid");target.searchParams.delete("sn");target.searchParams.delete("fid");
    if(pipeline){target.searchParams.set("pid",pipeline);target.searchParams.delete("tags");}
    link.href=target.href;link.textContent=label;
    // 왼쪽의 Kedro 기본 필터를 바꾼 뒤에도 현재 선택을 기준으로 보기 수준을 바꾼다.
    link.onclick=()=>{
      const current=new URL(window.location.href);
      current.searchParams.set("expandAllPipelines",String(expand));current.searchParams.set("types",types);
      for(const key of ["sid","sn","fid"])current.searchParams.delete(key);
      if(pipeline){current.searchParams.set("pid",pipeline);current.searchParams.delete("tags");}
      link.href=current.href;
    };
    if(target.searchParams.get("pid")===url.searchParams.get("pid")&&String(expand)===url.searchParams.get("expandAllPipelines")&&types===url.searchParams.get("types"))link.setAttribute("aria-current","page");
    return link;
  }
  function legend(){
    if(!workflowPage||document.querySelector(".shi-viz-legend"))return;
    const panel=document.createElement("aside");panel.className="shi-viz-legend";panel.setAttribute("aria-label","흐름도 보기와 영역 선택");
    const header=document.createElement("div");header.className="shi-viz-header";
    const heading=document.createElement("strong");heading.textContent="흐름도 읽기";
    const fold=document.createElement("button");fold.textContent="접기";fold.setAttribute("aria-expanded","true");fold.setAttribute("aria-label","흐름도 보기 도구 접기");
    fold.onclick=()=>{const collapsed=panel.classList.toggle("shi-viz-legend--collapsed");fold.textContent=collapsed?"펼치기":"접기";fold.setAttribute("aria-expanded",String(!collapsed));fold.setAttribute("aria-label",collapsed?"흐름도 보기 도구 펼치기":"흐름도 보기 도구 접기");};header.append(heading,fold);panel.append(header);
    const views=document.createElement("nav");views.className="shi-viz-views";views.setAttribute("aria-label","표시 수준");
    views.append(viewLink("① 큰 단계",false,"nodes"),viewLink("② 작업 노드",true,"nodes"),viewLink("③ 자료·설정",true,"nodes,datasets,parameters"));panel.append(views);
    const hint=document.createElement("p");hint.className="shi-viz-help";hint.textContent=overview?"큰 단계로 순서를 보고, 아래에서 필요한 영역만 펼치세요.":"작업을 클릭하면 Preview에서 역할·입력·출력을 볼 수 있습니다.";panel.append(hint);
    const list=document.createElement("nav");list.className="shi-viz-stages";list.setAttribute("aria-label","영역별로 집중해서 보기");
    for(const stage of stages){
      if(graphData&&!graphData.pipelines.some(item=>item.id===stage.pipeline))continue;
      const link=viewLink(stage.label,true,"nodes",stage.pipeline),swatch=document.createElement("i");swatch.style.setProperty("--stage-color",stage.color);
      link.replaceChildren(swatch,document.createTextNode(stage.label));list.append(link);
    }
    panel.append(list);
    const edgeHelp=document.createElement("p");edgeHelp.className="shi-viz-help shi-viz-edge-help";
    edgeHelp.textContent="선 색 = 출발 영역 · 회색 점선 = 설정\n노드 클릭: 연결은 굵게, 나머지는 흐리게";panel.append(edgeHelp);
    const all=viewLink("전체 순서로 돌아가기",false,"nodes","__default__");all.className="shi-viz-all";panel.append(all);
    const button=document.createElement("button");button.textContent=enabled?"색상 상자 숨기기":"색상 상자 보이기";button.setAttribute("aria-pressed",String(enabled));
    button.onclick=()=>{enabled=!enabled;button.textContent=enabled?"색상 상자 숨기기":"색상 상자 보이기";button.setAttribute("aria-pressed",String(enabled));previous="";schedule();};panel.append(button);document.body.append(panel);
    fetch("/shi-viz/editor-status").then(response=>response.json()).then(status=>{
      if(status.enabled){const links=document.createElement("div");links.className="shi-viz-tools";
        for(const [path,label] of [["/editor/workbench","모델 실험 작업실 ↗"],["/editor/eda","EDA ↗"]]){const link=document.createElement("a");link.href=path;link.textContent=label;links.append(link);}panel.append(links);
      }
    }).catch(()=>{});
  }
  // 현재 노드 위치에서 단계별 외곽 범위를 구해 큰 색상 상자를 그린다. 확대·축소 상태에서도 제목이 읽히도록 크기를 조절한다.
  function draw() {
    pending = false;
    const nodes = document.querySelector("svg #nodes");
    const parent = nodes?.parentNode;
    const panel = document.querySelector(".shi-viz-legend");
    if (panel) panel.hidden = !nodes || !workflowPage;
    if (!parent || !workflowPage) return;
    legend();
    styleEdges(nodes.closest("svg"));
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
      // 접힌 단계도 범례와 같은 색으로 구분한다. 선택/위치/연결 정보는 유지한다.
      if(overview&&id===stage&&!node.classList.contains("shi-viz-stage")){
        node.style.setProperty("--shi-stage-color",stages.find(item=>item.id===stage).color);node.classList.add("shi-viz-stage");
      }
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
    if(changes.some(change=>{
      if(change.target.closest?.(".shi-viz-regions, .shi-viz-legend, .shi-viz-edge-markers"))return false;
      // 우리가 넣은 선 클래스/화살촉 변경은 무시한다. Kedro가 다시 그린 화살촉은 재색칠한다.
      if(change.type==="attributes"&&change.attributeName==="class"&&change.target.classList?.contains("shi-viz-edge"))return false;
      if(change.attributeName==="marker-end")return !change.target.getAttribute("marker-end")?.startsWith("url(#shi-viz-arrow-");
      return true;
    }))schedule();
  });
  observer.observe(document.body, { subtree: true, childList: true, attributes: true,
    attributeFilter: ["transform", "class", "data-id", "data-node-fullname", "marker-end"] });
  window.addEventListener("resize", schedule);
  // Kedro 그래프 정보를 읽어 각 노드가 어느 단계에 속하는지 알아 둔다.
  fetch("/api/main").then(response => {
    if (!response.ok) throw new Error("Cannot read Kedro Viz graph");
    return response.json();
  }).then(data => {
    graphData=data;setEdgeGraph(data);legend();
    for (const node of data.nodes) {
      const owners = (node.modular_pipelines || []).filter(id => stages.some(stage => stage.id === id));
      if (owners.length === 1) membership.set(node.id, owners[0]);
    }
    schedule();
  }).catch(error => console.warn("Stage boundaries:", error));
  schedule();
})();
