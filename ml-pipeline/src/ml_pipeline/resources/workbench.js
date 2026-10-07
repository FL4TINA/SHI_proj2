// 자료 선택 → 조건 확정 → 학습 → 결과 비교를 한 화면에서 진행한다.
// 서버 값은 textContent로 표시하며 사용자가 올린 이름을 HTML 코드로 실행하지 않는다.
(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const statusNames = {queued:"실행 대기",running:"학습 중",completed:"완료",failed:"실패",cancelled:"중지됨"};
  const baseFields = ["learning_rate","n_estimators","num_leaves","target_precision"];
  const extraFields = ["n_build","n_train","batch_size"];
  let metadata, records = [], current = "", refreshTimer, jobTimer;
  const selected = new Set();
  function notice(text, kind="") { $("notice").textContent=text; $("notice").className=kind; }
  // HTTP 오류를 사용자에게 읽을 수 있는 문장으로 바꾼다.
  async function api(path, body) {
    const response=await fetch("/editor/api/workbench/"+path,body===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
    let result;try { result=await response.json(); } catch { throw new Error(`서비스 응답을 읽을 수 없습니다 (${response.status}).`); }
    if(!response.ok)throw new Error(typeof result.detail==="string"?result.detail:JSON.stringify(result.detail));
    return result;
  }
  function option(value,label) {const node=document.createElement("option");node.value=value;node.textContent=label;return node;}
  function mode() {return document.querySelector('input[name="mode"]:checked').value;}
  function source() {return metadata?.datasets.find(item=>item.id===$("source").value);}
  function percent(value) {return typeof value==="number"&&Number.isFinite(value)?(value*100).toFixed(2)+"%":"—";}
  function number(value) {return typeof value==="number"?value.toLocaleString("ko-KR"):"—";}
  // 모드에 따라 실제 쓰이는 설정만 보여 준다. 빠른 실험은 기존 후보를 그대로 사용한다.
  function updateMode() {
    const full=mode()==="full";
    $("source-panel").hidden=!full;$("fast-source-panel").hidden=full;$("full-settings").hidden=!full;
    $("comparison-settings").hidden=mode()!=="compare";$("lgb-settings").open=mode()!=="compare";
    $("setup-help").hidden=metadata?.workers.some(worker=>mode()!=="compare"||worker.capabilities?.includes("seven_model_comparison"));
    $("preprocessing-panel").hidden=source()?.kind!=="raw";
    const selectedDemo=full?source()?.demo:metadata?.fast_sources.find(item=>item.id===$("fast-source").value)?.demo;
    $("demo-warning").hidden=!selectedDemo;
    $("edit-source").hidden=!full||source()?.kind!=="raw";
    $("edit-source").href="/editor?dataset="+encodeURIComponent($("source").value);
    const compatible=metadata?.workers.some(worker=>mode()!=="compare"||worker.capabilities?.includes("seven_model_comparison"));
    $("start").disabled=!compatible || (!full&&!metadata.fast_available) || (full&&!source());
    const item=source();$("source-info").textContent=item?(item.demo?"가상 상담 자료 · 형식과 실행 연습용":"선택한 자료: "+item.name)+(item.ready===false?" · Train/Validation 업로드가 아직 필요합니다.":""):"사용할 자료를 올리거나 연습 자료를 만들어 주세요.";
  }
  // 현재 화면을 서버의 허용된 설정 구조로 만든다. 숫자 변환 실패는 서버에서도 거절한다.
  function draft() {
    const full=mode()==="full", settings={};
    for(const key of [...baseFields,...(full?extraFields:[])])settings[key]=Number($(key).value);
    const request={name:$("experiment-name").value.trim()||"새 실험 · "+new Date().toLocaleString("ko-KR"),mode:mode(),settings,device:$("device").value};
    if(!full)request.source=$("fast-source").value;
    if(mode()==="compare")request.comparison_profile=$("comparison-profile").value;
    if(full) {
      request.source=$("source").value;
      if(source()?.kind==="raw") {
        const column_map={};for(const input of $("mapping").querySelectorAll("input"))if(input.value!==input.dataset.column)column_map[input.dataset.column]=input.value;
        request.preprocessing={method:$("method").value,method_options:{lowercase:$("lowercase").checked,remove_reactions:$("reactions").checked},
          csv:{encoding:$("encoding").value,delimiter:$("delimiter").value==="tab"?"\t":$("delimiter").value,column_map}};
      }
    }
    return request;
  }
  // 자료와 실행기 상태를 다시 읽지만 사용자가 입력한 학습 숫자는 초기화하지 않는다.
  async function refreshStatus(preferred) {
    metadata=await api("status");const previous=preferred||$("source").value;
    $("source").replaceChildren(option("","자료 선택"),...metadata.datasets.map(item=>option(item.id,item.name+(item.rows?` · ${number(item.rows)}건`:""))));
    if(metadata.datasets.some(item=>item.id===previous))$("source").value=previous;
    else if(metadata.datasets.length)$("source").value=metadata.datasets[0].id;
    const previousFast=$("fast-source").value;
    $("fast-source").replaceChildren(...metadata.fast_sources.map(item=>option(item.id,item.name+(item.demo?" · 가상 연습 자료":""))));
    if(metadata.fast_sources.some(item=>item.id===previousFast))$("fast-source").value=previousFast;
    const devices=[...new Set(metadata.workers.map(item=>item.device==="cuda"?"GPU":"CPU"))];
    $("worker-badge").textContent=devices.length?devices.join(" / ")+" 학습 실행기 연결됨":"학습 실행기 미연결";
    $("setup-help").hidden=metadata.workers.some(worker=>mode()!=="compare"||worker.capabilities?.includes("seven_model_comparison"));$("fast-hint").textContent=metadata.fast_available?"기존 후보 준비됨 · 첫 비교에 추천":"기존 후보 없음 · 전체 학습을 먼저 실행하세요";
    if(!metadata.fast_available&&mode()!=="full")document.querySelector('input[value="full"]').checked=true;
    updateMode();return metadata;
  }
  // 실험 기록에서도 비교 모델을 선택한다. 미실행 모델을 LGB 숫자로 채우지 않는다.
  function metrics(record) {
    const name=$("history-model").value||"lightgbm_base";
    const found=record.architecture_results?.find(item=>item.model===name);
    return found||(name==="lightgbm_base"?record.metrics?.lightgbm||{}:{});
  }
  function mlflowUrl(tracking) {
    const url=new URL(window.location.href);url.port=String(metadata.mlflow_port||5000);url.pathname="/";url.search="";
    url.hash=`/experiments/${encodeURIComponent(tracking.experiment_id)}/runs/${encodeURIComponent(tracking.run_id)}`;
    return url.href;
  }
  // 기록별 성능 막대는 0~100% 같은 축을 사용한다. 임의 점수나 가짜 성능은 생성하지 않는다.
  function compare() {
    const rows=records.filter(item=>selected.has(item.id)&&item.status==="completed").reverse();
    $("comparison-chart").replaceChildren();
    for(const record of rows) {
      const row=document.createElement("div");row.className="compare-row";const name=document.createElement("strong");name.textContent=record.name;row.append(name);
      const bars=document.createElement("div");bars.className="bars";
      for(const [key,label,style] of [["precision","정밀도",""],["hit_rate","재사용 비율","coverage"]]) {
        const value=metrics(record)[key],track=document.createElement("div"),fill=document.createElement("div"),caption=document.createElement("span");
        track.className="bar-track";fill.className="bar-fill "+style;fill.style.width=(Number.isFinite(value)?Math.max(0,Math.min(100,value*100)):0)+"%";
        caption.className="bar-label";caption.textContent=label+" "+percent(value);track.append(fill,caption);bars.append(track);
      }
      row.append(bars);$("comparison-chart").append(row);
    }
    if(rows.length===2) {
      const first=metrics(rows[0]),second=metrics(rows[1]);
      const delta=(key)=>typeof first[key]==="number"&&typeof second[key]==="number"?((second[key]-first[key])*100).toFixed(2)+"%p":"계산 불가";
      $("comparison-summary").textContent=`${rows[0].name} → ${rows[1].name}: 정밀도 차이 ${delta("precision")}, 재사용 비율 차이 ${delta("hit_rate")}. 자료·평가 조건이 같은지 함께 확인하세요.`;
    } else $("comparison-summary").textContent="완료된 실험 두 개를 체크하면 차이를 보여 줍니다.";
  }
  function cell(row,text) {const node=document.createElement("td");node.textContent=text;row.append(node);return node;}
  // 상태·결과를 실험 이름으로 보여 주므로 MLflow의 긴 영어 키를 검색할 필요가 없다.
  async function history() {
    records=await api("jobs");$("experiments").replaceChildren();
    if(!selected.size)for(const item of records.filter(item=>item.status==="completed").slice(0,2))selected.add(item.id);
    for(const record of records) {
      const row=document.createElement("tr"),select=document.createElement("input");select.type="checkbox";select.checked=selected.has(record.id);select.disabled=record.status!=="completed";select.setAttribute("aria-label",record.name+" 비교");
      select.onchange=()=>{if(select.checked){if(selected.size>=2)selected.delete(selected.values().next().value);selected.add(record.id);}else selected.delete(record.id);history().catch(showError);};
      cell(row,"").append(select);cell(row,record.name+(record.demo?" · 가상 자료":"")+(record.mode==="baseline"?"":" · "+(record.mode==="fast"?"LGB 설정 비교":record.mode==="compare"?"여러 모델 비교":"전체 학습")));
      const status=cell(row,"");const chip=document.createElement("span");chip.className="status-chip "+record.status;chip.textContent=statusNames[record.status]||record.status;status.append(chip);
      const values=metrics(record);cell(row,percent(values.precision));cell(row,percent(values.hit_rate));cell(row,number(values.hits));
      const actions=cell(row,"");if(record.id!=="baseline") {const button=document.createElement("button");button.className="secondary";button.textContent="열기";button.onclick=()=>watch(record.id).catch(showError);actions.append(button);}
      if(record.tracking?.run_id){const link=document.createElement("a");link.textContent=" MLflow 기록";link.href=mlflowUrl(record.tracking);link.target="_blank";link.rel="noopener";actions.append(link);}
      $("experiments").append(row);
    }
    if(!records.length){const row=document.createElement("tr");const node=cell(row,"아직 실험이 없습니다. 위에서 자료를 준비하고 학습을 시작하세요.");node.colSpan=7;$("experiments").append(row);}
    compare();
  }
  const modelNames={similarity:"유사도만 · 기준",logistic:"로지스틱 회귀",random_forest:"랜덤포레스트",xgboost:"XGBoost",catboost:"CatBoost",lightgbm_base:"LightGBM 기본",lightgbm_tuned:"LightGBM 튜닝",voting_lr_lgb:"LR + LGB · 확률 결합",voting_lr_rf_lgb:"LR + RF + LGB · 확률 결합",cascade_lr_lgb:"LR → 애매하면 LGB",cascade_rf_lgb:"RF → 애매하면 LGB"};
  const mainModels=["similarity","logistic","random_forest","xgboost","catboost","lightgbm_base","lightgbm_tuned"];
  function decimal(value,digits=3){return typeof value==="number"&&Number.isFinite(value)?value.toFixed(digits):"—";}
  function drawArchitectures(record) {
    // 서로 다른 모델 7개와 결합 구조를 별도 표로 보여 준다. 과거 미실행 모델은 숨기지 않는다.
    const results=record.architecture_results||[];$("architecture-panel").hidden=!results.length;
    $("model-result-title").textContent="ModelMain · 7개 모델 비교 · "+record.name;
    $("model-main-results").replaceChildren();$("model-detail-results").replaceChildren();
    $("architecture-results").replaceChildren();$("architecture-chart").replaceChildren();
    for(const name of mainModels){
      const item=results.find(row=>row.model===name),row=document.createElement("tr"),detail=document.createElement("tr");
      cell(row,modelNames[name]);cell(detail,modelNames[name]);
      if(!item){const missing=cell(row,"미실행 · 새 비교 실행 필요");missing.colSpan=8;const other=cell(detail,"미실행");other.colSpan=8;}
      else{
        for(const value of [decimal(item.threshold,2),percent(item.val_hit_rate),percent(item.hit_rate),percent(item.precision),decimal(item.fit_seconds,2),decimal(item.val_candidate_ap),decimal(item.candidate_ap),decimal(item.candidate_roc_auc)])cell(row,value);
        for(const key of ["candidate_accuracy","candidate_precision","candidate_recall","candidate_f1"])cell(detail,percent(item[key]));
        for(const key of ["tp","fp","fn","tn"])cell(detail,number(item[key]));
      }
      $("model-main-results").append(row);$("model-detail-results").append(detail);
    }
    for(const item of results.filter(row=>row.architecture==="soft_voting"||row.architecture==="cascade")) {
      const row=document.createElement("tr");cell(row,modelNames[item.model]||item.model);cell(row,percent(item.precision));cell(row,percent(item.hit_rate));
      cell(row,item.achievable_on_val?"달성":"미달");cell(row,item.meets_target_on_test?"달성":"미달");
      cell(row,decimal(item.prediction_ms_per_query,4));cell(row,item.architecture==="cascade"?percent(item.stage2_fraction_candidates):"—");cell(row,typeof item.serialized_model_bytes==="number"?(item.serialized_model_bytes/1024/1024).toFixed(2)+" MB":"—");$("architecture-results").append(row);
    }
    // 한 축에 7개 모델의 적중률을 나란히 그린다. 승인하지 않은 경우 정밀도는 미평가다.
    for(const name of mainModels){const item=results.find(row=>row.model===name);if(!item)continue;
      const chart=document.createElement("div");chart.className="compare-row";const title=document.createElement("strong");title.textContent=modelNames[name];const bars=document.createElement("div");bars.className="bars";
      for(const [key,label,style] of [["precision","정밀도(test)",""],["hit_rate","적중률(test)","coverage"]]){const track=document.createElement("div"),fill=document.createElement("div"),caption=document.createElement("span");track.className="bar-track";fill.className="bar-fill "+style;fill.style.width=(Number.isFinite(item[key])?Math.max(0,Math.min(100,item[key]*100)):0)+"%";caption.className="bar-label";caption.textContent=label+" "+percent(item[key]);track.append(fill,caption);bars.append(track);}
      chart.append(title,bars);$("architecture-chart").append(chart);
    }
  }
  function cards(record) {
    $("current-cards").replaceChildren();if(record.mode==="compare")return;const values=record.metrics?.lightgbm||{};
    for(const [label,value] of [["정밀도 · 의도 기준",percent(values.precision)],["전체 문의 중 재사용 승인",percent(values.hit_rate)],["재사용 승인 건수",number(values.hits)]]) {
      const card=document.createElement("div"),title=document.createElement("strong"),caption=document.createElement("span");card.className="result-card";title.textContent=value;caption.textContent=label;card.append(title,caption);$("current-cards").append(card);
    }
  }
  async function watch(identifier) {
    current=identifier;clearTimeout(jobTimer);const record=await api("jobs/"+identifier);if(current!==identifier)return;
    $("progress-panel").hidden=false;$("job-name").textContent=record.name;$("job-status").textContent=(statusNames[record.status]||record.status)+(record.error?" · "+record.error:"");
    drawArchitectures(record);
    $("job-log").textContent=record.log||"실행기가 예약을 가져오면 로그가 표시됩니다.";cards(record);$("cancel").hidden=!["queued","running"].includes(record.status);$("reuse").hidden=false;
    if(record.status==="failed"){$("log-details").open=true;notice(record.error||"실험에 실패했습니다. 실행 로그를 확인하세요.","error");}
    if(["queued","running"].includes(record.status))jobTimer=setTimeout(()=>watch(identifier).catch(showError),2000);
    else {
      // 방금 끝난 실험을 비교 목록에 넣어 기존 결과와 바로 나란히 볼 수 있게 한다.
      if(record.status==="completed"&&!selected.has(record.id)){if(selected.size>=2)selected.delete(selected.values().next().value);selected.add(record.id);}
      await history();
    }
    return record;
  }
  function showError(error) {notice(error.message||String(error),"error");}
  function action(id,task) {$(id).onclick=async()=>{const button=$(id);button.disabled=true;try{await task();}catch(error){showError(error);}finally{button.disabled=false;if(id==="start")updateMode();}};}
  // 업로드는 JSON/base64로 통째로 복사하지 않고 브라우저 파일을 스트림으로 보낸다.
  function uploadFile(dataset,file,split) {
    return new Promise((resolve,reject)=>{const xhr=new XMLHttpRequest();xhr.open("POST",`/editor/api/workbench/datasets/${dataset}/files?filename=${encodeURIComponent(file.name)}&split=${split}`);xhr.setRequestHeader("Content-Type","application/octet-stream");
      xhr.upload.onprogress=event=>{if(event.lengthComputable){$("upload-progress").value=event.loaded/event.total*100;notice(`${file.name} 업로드 ${Math.round(event.loaded/event.total*100)}%`);}};
      xhr.onload=()=>{if(xhr.status>=200&&xhr.status<300)resolve();else{let detail;try{detail=JSON.parse(xhr.responseText).detail;}catch{detail="업로드에 실패했습니다.";}reject(new Error(detail));}};
      xhr.onerror=()=>reject(new Error("파일 업로드 연결이 끊겼습니다."));xhr.send(file);});
  }
  async function initialize() {
    $("history-model").replaceChildren(...mainModels.map(name=>option(name,modelNames[name])));$("history-model").value="lightgbm_base";$("history-model").onchange=()=>history().catch(showError);
    await refreshStatus();
    for(const key of [...baseFields,...extraFields])$(key).value=metadata.defaults[key];
    const preprocessing=metadata.preprocessing;$("method").value=preprocessing.method;$("encoding").value=preprocessing.csv?.encoding||"utf-8-sig";$("delimiter").value=preprocessing.csv?.delimiter==="\t"?"tab":preprocessing.csv?.delimiter||",";
    $("lowercase").checked=preprocessing.method_options?.lowercase!==false;$("reactions").checked=preprocessing.method_options?.remove_reactions!==false;
    for(const column of metadata.raw_columns) {const label=document.createElement("label"),input=document.createElement("input");label.textContent=column+" → CSV 컬럼";input.dataset.column=column;input.value=preprocessing.csv?.column_map?.[column]||column;label.append(input);$("mapping").append(label);}
    document.querySelectorAll('input[name="mode"]').forEach(input=>input.onchange=updateMode);$("source").onchange=updateMode;$("fast-source").onchange=updateMode;
    action("refresh",async()=>{await refreshStatus();await history();notice("자료 목록과 실행기 상태를 갱신했습니다.");});
    action("demo",async()=>{const result=await api("demo",{});await refreshStatus(result.id);$("n_build").value=200;$("n_train").value=300;$("n_estimators").value=100;$("experiment-name").value="가상 상담 · 작동 연습";notice("가상 Train/Validation 자료를 만들었습니다. 점수는 연습용이며 실제 성능이 아닙니다.");});
    action("upload",async()=>{const train=Array.from($("train-file").files),validation=Array.from($("validation-file").files);if(!train.length||!validation.length)throw new Error("Train과 Validation 파일을 각각 선택하세요.");
      const dataset=await api("datasets",{name:$("dataset-name").value});$("upload-progress").hidden=false;
      try{for(const file of train)await uploadFile(dataset.id,file,"train");for(const file of validation)await uploadFile(dataset.id,file,"validation");}
      finally{$("upload-progress").hidden=true;await refreshStatus("upload-"+dataset.id);}
      notice("자료 업로드 완료. CSV 컬럼 연결을 확인하고 전체 학습을 시작하세요.","success");});
    action("start",async()=>{const record=await api("jobs",draft());notice("실험을 예약했습니다. 학습 실행기가 실제 Kedro 파이프라인을 실행합니다.","success");await watch(record.id);await history();$("progress-panel").scrollIntoView({behavior:"smooth",block:"start"});});
    action("cancel",async()=>{await api("jobs/"+current+"/cancel",{});notice("중지 요청을 보냈습니다. 실행기가 해당 학습을 정리합니다.");await watch(current);});
    action("reuse",async()=>{const record=await api("jobs/"+current);const request=record.request;document.querySelector(`input[name="mode"][value="${request.mode}"]`).checked=true;
      if(request.source)$(request.mode!=="full"?"fast-source":"source").value=request.source;for(const [key,value] of Object.entries(request.settings))if($(key))$(key).value=value;
      if(request.preprocessing){$("method").value=request.preprocessing.method;$("encoding").value=request.preprocessing.csv.encoding;$("delimiter").value=request.preprocessing.csv.delimiter==="\t"?"tab":request.preprocessing.csv.delimiter;$("lowercase").checked=request.preprocessing.method_options.lowercase;$("reactions").checked=request.preprocessing.method_options.remove_reactions;
        for(const input of $("mapping").querySelectorAll("input"))input.value=request.preprocessing.csv.column_map[input.dataset.column]||input.dataset.column;}
      $("device").value=request.device;$("comparison-profile").value=request.comparison_profile||"quick";$("experiment-name").value=record.name+" · 변경";updateMode();notice("선택한 조건을 가져왔습니다. 한 가지 설정을 바꾸고 새 실험을 시작하세요.");window.scrollTo({top:0,behavior:"smooth"});});
    await history();const recent=records.find(record=>record.status==="completed"&&record.architecture_results?.length);if(recent)await watch(recent.id);
    notice(metadata.workers.some(worker=>mode()!=="compare"||worker.capabilities?.includes("seven_model_comparison"))?"학습 실행기가 준비됐습니다. 자료를 선택하고 첫 실험을 시작해 보세요.":"새 비교 기능의 실행기를 준비하세요. Start-Workbench.cmd를 다시 실행하면 이미지가 갱신됩니다.");
    refreshTimer=setInterval(()=>{refreshStatus().then(history).catch(showError);},10000);
  }
  initialize().catch(showError);
})();
