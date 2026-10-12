// 전처리 편집기 화면 제어. 화면 입력을 JSON 설정으로 모아 서버에 요청하고 결과를 표시한다.
(() => {
  "use strict";
  // 화면 요소 찾기, 현재 실행 ID, 조회 타이머 같은 화면 상태를 보관한다.
  const $ = id => document.getElementById(id);
  let ruleForm;
  let metadata, currentJob = "", poll, inspecting = false;
  const statuses = {queued:"실행 준비 중",running:"전처리 실행 중",completed:"전처리 완료",failed:"실행 실패",cancelled:"실행 중지됨"};
  // 상태 안내나 오류를 화면에 표시한다. textContent를 써서 안내 문구를 HTML로 실행하지 않는다.
  function message(text, kind="") { $("message").textContent=text; $("message").className=kind; }
  // 서버에 요청한다. body가 없으면 조회 GET, 있으면 JSON POST로 보내고 실패 이유를 사용자에게 알려 준다.
  async function api(path, body) {
    const dataset = new URLSearchParams(location.search).get("dataset");
    const query = dataset ? "?dataset="+encodeURIComponent(dataset) : "";
    const response=await fetch("/editor/api/"+path+query, body===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
    if(!response.ok) {
      let error; try {error=await response.json();} catch {throw new Error(`요청 실패 (${response.status}). 편집 서비스 실행 상태를 확인하세요.`);}
      throw new Error(typeof error.detail==="string"?error.detail:JSON.stringify(error.detail));
    }
    return response.json();
  }
  // 선택 상자의 항목 하나를 만든다. 저장할 값 value와 화면에 보여 줄 label을 구분한다.
  function option(value,label=value) {const node=document.createElement("option");node.value=value;node.textContent=label;return node;}
  // 서버가 준 컬럼·행을 HTML 표로 그린다. 실제 값은 문자열로 표시하고 빈 결과에는 안내를 붙인다.
  function drawTable(id,data) {
    const target=$(id);target.replaceChildren();
    if(!data?.columns) return;
    const table=document.createElement("table"),head=document.createElement("thead"),row=document.createElement("tr");
    for(const name of data.columns) {const cell=document.createElement("th");cell.textContent=name;row.append(cell);}
    head.append(row);table.append(head);
    const body=document.createElement("tbody");
    for(const values of data.data) {const row=document.createElement("tr");for(const value of values){const cell=document.createElement("td");cell.textContent=value==null?"—":String(value);cell.title=cell.textContent;row.append(cell);}body.append(row);}
    table.append(body);target.append(table);
    if(!data.data.length){const hint=document.createElement("p");hint.textContent="이 샘플에는 유효한 문의가 없습니다. 다른 CSV를 선택하세요.";target.append(hint);}
  }
  // 현재 화면의 방법·옵션·CSV 컬럼 연결·이름 변경·새 컬럼 규칙을 실행할 설정 사전으로 모은다.
  function draft() {
    const rename={};for(const input of $("renames").querySelectorAll("input")) if(input.value!==input.dataset.source) rename[input.dataset.source]=input.value;
    const add=Array.from($("additions").children).map(row=>{
      const operation=row.querySelector(".operation").value;
      return operation==="constant"?{name:row.querySelector(".name").value,operation,value:row.querySelector(".value").value}:{name:row.querySelector(".name").value,operation,source:row.querySelector(".source-column").value};
    });
    const column_map={};for(const select of $("mapping").querySelectorAll("select")) if(select.value!==select.dataset.field) column_map[select.dataset.field]=select.value;
    const extra=ruleForm.read($("method").value);
    return {rule_name:$("preset-name").value.trim(),rules:extra.rules,method:$("method").value,method_options:{...extra.method_options,lowercase:$("lowercase").checked,...($("method").value==="mldata"?{remove_reactions:$("reactions").checked}:{})},
      csv:{encoding:$("encoding").value,delimiter:$("delimiter").value==="tab"?"\t":$("delimiter").value,column_map},output_columns:{rename,add}};
  }
  // 이름 변경 입력칸을 읽어 현재 결과 컬럼 이름 목록을 만든다.
  function renamedNames() {return metadata.output_columns.map(name=>$("renames").querySelector(`input[data-source="${name}"]`).value);}
  // 새 컬럼의 원본 선택 목록을 갱신한다. 앞에서 만든 컬럼은 뒤의 새 컬럼에서 참조할 수 있다.
  function refreshSources() {
    let names=renamedNames();
    for(const row of $("additions").children){const select=row.querySelector(".source-column"),previous=select.value;select.replaceChildren(...names.map(name=>option(name)));if(names.includes(previous))select.value=previous;names=[...names,row.querySelector(".name").value];}
  }
  // 새 컬럼 만들기 입력칸 한 묶음을 추가한다. 복사·길이·고정값 등 선택한 연산에 맞는 입력을 보여 준다.
  function addition(item={}) {
    const row=document.createElement("div");row.className="addition";
    row.innerHTML='<label>새 컬럼 이름<input class="name" placeholder="예: 문의_길이"></label><label>만드는 방법<select class="operation"></select></label><label class="source-label">원본 컬럼<select class="source-column"></select></label><label class="value-label" hidden>고정값<input class="value" placeholder="예: 소상공인"></label><button class="secondary remove" type="button">삭제</button>';
    const methods={copy:"그대로 복사",length:"글자 수",constant:"고정값",lowercase:"소문자로 변환",strip:"앞뒤 공백 제거"};
    const select=row.querySelector(".operation");select.append(...Object.entries(methods).map(([value,label])=>option(value,label)));
    select.value=item.operation||"length";row.querySelector(".name").value=item.name||"";row.querySelector(".value").value=item.value||"";
    // 고정값 연산이면 값 입력칸, 나머지 연산이면 원본 컬럼 선택칸을 보여 준다.
    function visibility(){row.querySelector(".source-label").hidden=select.value==="constant";row.querySelector(".value-label").hidden=select.value!=="constant";row.querySelector(".source-column").disabled=select.value==="constant";row.querySelector(".value").disabled=select.value!=="constant";}
    select.onchange=visibility;visibility();row.querySelector(".remove").onclick=()=>{row.remove();refreshSources();dirty();};
    $("additions").append(row);refreshSources();row.querySelector(".source-column").value=item.source||renamedNames()[metadata.output_columns.indexOf("text")];
    row.querySelector(".name").addEventListener("input",refreshSources);
  }
  // 화면 설정이 바뀌었음을 표시한다. 표시만 바꾸며 파일 저장이나 전처리 실행은 하지 않는다.
  function dirty(){ $("draft-state").textContent="설정 변경됨 · 미리보기로 확인하세요"; }
  // 현재 CSV 형식으로 실제 헤더를 읽어 필수 컬럼 연결 선택 상자를 채운다. 없는 이름도 표시해 수정할 수 있게 한다.
  async function inspect() {
    if(!$("source").value) throw new Error("data/01_raw/shop에 ZIP 또는 CSV를 넣어 주세요.");
    const existing=draft().csv.column_map;
    inspecting=true;
    try {
      const result=await api("inspect",{config:draft(),source:Number($("source").value)});
      for(const select of $("mapping").querySelectorAll("select")){
        const desired=existing[select.dataset.field]||select.dataset.field;
        select.replaceChildren(...result.columns.map(name=>option(name)));
        if(result.columns.includes(desired))select.value=desired;
        else {select.prepend(option(desired,desired+" (파일에 없음)"));select.value=desired;}
      }
      return result;
    } finally { inspecting=false; }
  }
  // 현재 설정으로 앞 200행을 처리해 컬럼 변경 전후의 표와 행 수를 보여 준다.
  async function preview() {
    const result=await api("preview",{config:draft(),source:Number($("source").value)});
    drawTable("before",result.before);drawTable("after",result.after);$("preview-section").hidden=false;
    $("preview-info").textContent=`샘플 원천 ${result.raw_rows}행 · 기본 ${result.baseline_rows}쌍 → 현재 ${result.qa_rows}쌍 · 최대 10건 표시. 미리보기는 파일 앞부분이라 잘린 상담·다른 파일의 중복은 전체 실행과 다를 수 있습니다.`;
    const audit=result.audit||{};$("preview-audit").textContent=`짝 후보 ${audit.pair_candidates||0} · 화자 제외 ${audit.rejected_speakers||0} · 순서 제외 ${audit.rejected_sequence||0} · 답 없는 묶음 ${audit.unanswered_question_blocks||0} · 중복 제외 ${audit.duplicates_removed||0} · 규칙 ${result.rule_sha256.slice(0,12)}`;
    $("draft-state").textContent="현재 변경 내용 미리보기 완료";
    message("변경 결과를 확인했습니다. 설정을 저장하거나 전체 전처리를 실행하세요.","success");
    return result;
  }
  // 최근 실행 목록을 가져와 선택 상자에 넣고 필요하면 가장 최근 작업을 보여 준다.
  async function history(selected=currentJob) {
    const records=await api("jobs");$("history").replaceChildren(option("","실행 기록 선택"));
    for(const job of records) $("history").append(option(job.id,`${job.name||"전처리"} · ${new Date(job.created).toLocaleString("ko-KR")} · ${statuses[job.status]}`));
    $("history").value=selected;
    if(!currentJob && records.length) await watch(records[0].id);
  }
  // 작업 상태·로그·결과·다운로드 링크를 갱신한다. 실행 중이면 2초 후 다시 조회한다.
  async function updateJob(id) {
    const job=await api("jobs/"+id);if(id!==currentJob)return;
    const choice=Array.from($("history").options).find(item=>item.value===id);
    if(choice)choice.textContent=`${job.name||"전처리"} · ${new Date(job.created).toLocaleString("ko-KR")} · ${statuses[job.status]}`;
    $("job-status").textContent=statuses[job.status]+(job.rows!==undefined?` · ${job.rows.toLocaleString()}건`:"");
    $("output-path").textContent=job.output+(job.quality?` · 원천 ${job.quality.raw_turns||0}행 → QA ${job.rows||0}쌍 · 중복 제외 ${job.quality.duplicates_removed||0} · 규칙 ${job.quality.rule_sha256.slice(0,12)}`:"");$("log").textContent=job.log;$("cancel").hidden=!["queued","running"].includes(job.status);
    $("downloads").hidden=job.status!=="completed";
    if(job.status==="completed") {
      drawTable("result",job.result);$("downloads").replaceChildren();
      for(const format of ["csv","parquet"]){const link=document.createElement("a");link.href=`/editor/api/jobs/${id}/download?format=${format}`;link.textContent=format.toUpperCase()+" 내려받기";$("downloads").append(link);}
    }
    if(job.status==="failed") {$("logs").open=true;message(job.error||"실행에 실패했습니다. 아래 실행 로그를 확인하세요.","error");}
    clearTimeout(poll);if(["queued","running"].includes(job.status))poll=setTimeout(()=>updateJob(id).catch(()=>{poll=setTimeout(()=>watch(id),2000);}),2000);
    return job;
  }
  // 화면이 추적할 실행 ID를 바꾸고 예전 조회 타이머·결과 표시를 정리한다.
  async function watch(id) {clearTimeout(poll);currentJob=id;$("history").value=id;$("result").replaceChildren();$("downloads").hidden=true;if(id)await updateJob(id);}
  // 버튼을 누른 동안 비활성화하고 작업을 실행한다. 성공·실패 모두 끝나면 버튼을 다시 켠다.
  function action(id,task) {$(id).onclick=async()=>{const button=$(id);button.disabled=true;try{await task();}catch(error){message(error.message,"error");}finally{button.disabled=false;}};}
  function fillConfig(config){
    $("method").value=config.method;$("reactions").disabled=config.method!=="mldata";$("lowercase").checked=config.method_options?.lowercase!==false;$("reactions").checked=config.method_options?.remove_reactions!==false;
    $("encoding").value=config.csv?.encoding||"utf-8-sig";$("delimiter").value=config.csv?.delimiter==="\t"?"tab":config.csv?.delimiter||",";
    for(const select of $("mapping").querySelectorAll("select")){const value=config.csv?.column_map?.[select.dataset.field]||select.dataset.field;select.replaceChildren(option(value));select.value=value;}
    for(const input of $("renames").querySelectorAll("input"))input.value=config.output_columns?.rename?.[input.dataset.source]||input.dataset.source;
    $("additions").replaceChildren();for(const item of config.output_columns?.add||[])addition(item);
    ruleForm.fill(config);$("reactions").disabled=config.method!=="mldata";refreshSources();dirty();
  }
  async function presets(selected=""){
    const records=await api("presets");$("preset-list").replaceChildren(option("","규칙 선택"),...records.map(x=>option(x.id,x.name+" · "+x.rule_sha256.slice(0,8))));$("preset-list").value=selected;
  }
  // 저장한 설정으로 화면을 채우고 버튼·입력 변경 이벤트를 연결한 뒤 원천 컬럼과 실행 기록을 읽는다.
  async function initialize() {
    metadata=await api("config");const config=metadata.config;$("preset-name").value=config.rule_name||"";
    ruleForm=new window.PreprocessingRules($("rules-form"));ruleForm.fill(config);$("method").onchange=()=>{ruleForm.setMethod($("method").value);$("reactions").disabled=$("method").value!=="mldata";dirty();};
    $("method").value=config.method;$("reactions").disabled=config.method!=="mldata";$("lowercase").checked=config.method_options?.lowercase!==false;$("reactions").checked=config.method_options?.remove_reactions!==false;
    $("encoding").value=config.csv?.encoding||"utf-8-sig";const delimiter=config.csv?.delimiter||",";$("delimiter").value=delimiter==="\t"?"tab":delimiter;
    $("source").append(option("",metadata.sources.length?"파일 선택":"원천 ZIP/CSV가 없습니다"));
    for(const source of metadata.sources)$("source").append(option(source.id,source.split+" · "+source.name));
    if(metadata.sources.length)$("source").value=String(metadata.sources[0].id);
    for(const name of metadata.raw_columns){const label=document.createElement("label");label.textContent=name;const select=document.createElement("select");select.dataset.field=name;select.append(option(config.csv?.column_map?.[name]||name));label.append(select);$("mapping").append(label);}
    for(const name of metadata.output_columns){const row=document.createElement("div");row.className="rename-row";const label=document.createElement("code");label.textContent=name;const input=document.createElement("input");input.dataset.source=name;input.setAttribute("aria-label",name+"의 새 이름");input.value=config.output_columns?.rename?.[name]||name;input.oninput=refreshSources;row.append(label,input);$("renames").append(row);}
    for(const item of config.output_columns?.add||[])addition(item);
    document.querySelector("main").addEventListener("input",event=>{if(event.target.matches("input,select,textarea"))dirty();});
    $("add").onclick=()=>{addition();dirty();};
    action("inspect",async()=>{await inspect();message("원천 컬럼을 읽었습니다. 필요한 항목을 연결하세요.","success");});
    action("preview",preview);
    action("preset-save",async()=>{const record=await api("presets",{name:$("preset-name").value,config:draft()});await presets(record.id);message("규칙 보관 완료. 실행하려면 전처리 실행을 누르세요.","success");});
    action("preset-load",async()=>{if(!$("preset-list").value)throw new Error("규칙을 선택하세요.");const record=await api("presets/"+$("preset-list").value);fillConfig(record.config);$("preset-name").value=record.name;message("규칙을 불러왔습니다. 미리보기에서 비교하세요.");});
    await presets();
    // 저장은 로컬 설정 파일을 바꾸는 작업이다. 먼저 현재 미리보기가 가능한지 확인한다.
    action("save",async()=>{if(metadata.sources.length)await preview();const saved=await api("config",draft());message("설정 저장 완료: "+saved.saved,"success");$("draft-state").textContent="설정 저장됨 · 다음 CLI 실행에도 적용";});
    // 실행은 현재 설정의 사본으로 전체 원천을 처리한다. 저장 버튼을 누르지 않아도 이 설정으로 실행된다.
    action("run",async()=>{await preview();const job=await api("jobs",draft());message("전체 전처리를 시작했습니다. 현재 화면 설정을 실행 기록에 보관합니다.","success");await watch(job.id);await history(job.id);$("logs").open=true;});
    // 선택한 작업을 중지하고 목록·로그를 새로 읽는다.
    action("cancel",async()=>{await api("jobs/"+currentJob+"/cancel",{});await updateJob(currentJob);await history();});
    $("history").onchange=()=>watch($("history").value).catch(error=>message(error.message,"error"));
    $("source").onchange=()=>inspect().catch(error=>message(error.message,"error"));
    for(const id of ["encoding","delimiter"])$(id).onchange=()=>inspect().catch(error=>message(error.message,"error"));
    message(metadata.sources.length?"규칙을 고르고 변경 미리보기를 눌러 보세요. A/B 규칙을 보관하고 각각 전처리할 수 있습니다.":"원천 자료가 없습니다. data/01_raw/shop에 ZIP 또는 CSV를 넣고 새로고침하세요.");
    if(metadata.sources.length)await inspect();await history();
  }
  // 페이지를 처음 열 때 준비를 시작한다. 실패하면 빈 화면 대신 오류 안내를 표시한다.
  initialize().catch(error=>message(error.message,"error"));
})();
