// 왼쪽에서 단계를 고르면 해당 작업만 보여 준다. 폼을 지우지 않으므로 입력값은 유지된다.
// 서버 값은 textContent로 표시하며 사용자가 올린 이름을 HTML 코드로 실행하지 않는다.
(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const statusNames = {queued:"실행 대기",running:"학습 중",completed:"완료",failed:"실패",cancelled:"중지됨"};
  const baseFields = ["target_precision"];
  let activeModel="lightgbm_base";
  const extraFields = ["n_build","n_train","batch_size"];
  let preprocessingConfig={}, preprocessingLoading=false;
  let metadata, records = [], current = "", refreshTimer, jobTimer;
  const selected = new Set();
  // 실험 기록의 체크와 이번에 학습할 모델의 체크를 서로 다른 목록으로 보관한다.
  let chosenModels = new Set();
  let compositeSettings, compositeError="";
  let embeddingChoice = null;
  let sweepUI=null;
  let controlsReady=false;
  let sourceInfo=null, sourceRequest=0, processingJob=null, processingSource="", processingTimer=null, activeJob=null;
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
  const workflowSteps=[
    {target:"data-preparation",panel:"data-preparation",title:"자료 넣기"},
    {target:"data-processing",panel:"data-processing",title:"전처리 / 저장"},
    {target:"experiment-settings",panel:"experiment-settings",title:"모델 선택"},
    {target:"training-controls",panel:"training-stage",title:"모델 학습"},
    {target:"performance-comparison",panel:"results-stage",title:"결과 비교"},
  ];
  let activeStep=0;
  // DOM과 실행 예약은 그대로 둔다. 표시할 바깥 영역 다섯 개만 전환한다.
  function showStep(index,{focus=true,remember=true}={}){
    if(!Number.isInteger(index)||index<0||index>=workflowSteps.length)return;
    activeStep=index;
    workflowSteps.forEach((step,i)=>{if($(step.panel))$(step.panel).hidden=i!==index;});
    for(const button of document.querySelectorAll("[data-step-target]"))button.setAttribute("aria-current",button.dataset.stepTarget===workflowSteps[index].target?"step":"false");
    if($("workspace-position"))$("workspace-position").textContent=`STEP ${String(index+1).padStart(2,"0")} / 05`;
    if($("workspace-title"))$("workspace-title").textContent=workflowSteps[index].title;
    if($("stage-pagination-label"))$("stage-pagination-label").textContent=`${index+1} / 5`;
    if($("previous-step")){$("previous-step").disabled=index===0;$("previous-step").textContent=index?`← 이전 · ${workflowSteps[index-1].title}`:"← 이전 단계";}
    if($("next-step")){$("next-step").disabled=index===4;$("next-step").textContent=index<4?`다음 · ${workflowSteps[index+1].title} →`:"마지막 단계";}
    // 새로고침할 때도 같은 단계로 돌아온다. 서버 상태 갱신은 이 함수를 호출하지 않는다.
    if(remember)window.history?.replaceState(null,"",`#${workflowSteps[index].target}`);
    if(focus){
      let id=workflowSteps[index].target;
      if(index===3&&!$("progress-panel").hidden)id="progress-panel";
      if(index===4){if(!$("sweep-results-panel").hidden)id="sweep-results-panel";else if(!$("architecture-panel").hidden)id="architecture-panel";}
      const target=$(id);target.scrollIntoView({behavior:"smooth",block:"start"});target.tabIndex=-1;target.focus({preventScroll:true});
    }
  }
  function jumpTo(id){
    const index=workflowSteps.findIndex(step=>step.target===id||step.panel===id);
    if(index!==-1)showStep(index);
  }
  // ②는 실제 Parquet를 입력으로 연결한다. 원천 폴더가 남았는지는 이후 학습 조건이 아니다.
  async function refreshSourceInfo(){
    const identifier=$("source").value,sequence=++sourceRequest;
    if(!identifier){sourceInfo=null;renderWorkflow();return;}
    try{
      const info=await api("source?identifier="+encodeURIComponent(identifier));
      if(sequence!==sourceRequest||identifier!==$("source").value)return;
      sourceInfo=info;
    }catch(error){if(sequence!==sourceRequest)return;sourceInfo={id:identifier,available:false,error:error.message};}
    updateMode();
  }
  function renderWorkflow(){
    if(!metadata||!$("flow-data"))return;
    const item=source(),reused=mode()!=="full",candidate=metadata.fast_sources.find(row=>row.id===$("fast-source").value);
    const info=sourceInfo?.id===item?.id?sourceInfo:null;
    const busy=processingJob&&["queued","running"].includes(processingJob.status),sameJob=processingSource===item?.id;
    const qaReady=!reused&&item?.kind==="processed"&&item.ready!==false&&info?.available;
    const inputName=reused?(candidate?.name||"재사용할 후보 선택"):item?.name||"자료 선택";
    const names=controlsReady?effectiveModels().map(modelLabel):[];
    const stages=[
      ["flow-data",inputName,Boolean(reused?candidate:item&&item.ready!==false)],
      ["flow-qa",reused?(candidate?"전처리·특징 재사용":"후보 미선택"):qaReady?"QA Parquet 준비됨":busy&&sameJob?"전처리 중":item?.kind==="raw"?"전처리 필요":"QA 데이터 준비",Boolean(reused?candidate:qaReady)],
      ["flow-models",names.length?names.length+"개 모델 / 부품":"모델 선택",names.length>0],
      ["flow-training",activeJob?statusNames[activeJob.status]||activeJob.status:"학습 대기",activeJob?.status==="completed"],
      ["flow-results",activeJob?.status==="completed"?"결과 있음":"학습 후 비교",activeJob?.status==="completed"],
    ];
    for(const [id,label,ready] of stages){$(id).textContent=label;$(id).setAttribute("data-state",ready?"ready":"pending");}
    $("processing-input").textContent=inputName;
    $("raw-processing-controls").hidden=reused||item?.kind!=="raw";
    $("run-preprocessing").disabled=reused||item?.kind!=="raw"||item.ready===false||preprocessingLoading||Boolean(busy);
    $("prepared-data-output").hidden=!qaReady;
    $("use-prepared").disabled=reused?!candidate:!qaReady;
    if(qaReady){
      $("qa-output-name").textContent=item.name;$("qa-output-path").textContent=info.path;
      $("qa-output-details").textContent=number(info.rows)+"행 · "+(info.columns||[]).length+"개 컬럼 · 이후 학습의 입력 파일";
      $("download-prepared").href=info.download_url;
    }
    $("processing-state").textContent=reused?(candidate?"이미 만든 전처리·임베딩·후보 특징을 재사용합니다. 원천 자료와 전처리를 다시 요구하지 않습니다.":"기존 후보를 선택하거나 완성 Parquet를 사용하세요."):
      info?.error?info.error:busy&&sameJob?"원천 자료를 QA Parquet로 전처리하고 있습니다. 완료된 파일을 다음 단계에 넘기세요.":qaReady?"전처리 데이터 준비 완료. 이 Parquet만 사용하므로 원천 자료는 다시 확인하지 않습니다.":item?.kind==="raw"?"원천 자료가 선택됐습니다. 아래 규칙을 확인하고 전처리를 실행하세요.":item?"선택한 전처리 파일을 확인하고 있습니다.":"①에서 원천 자료 또는 전처리 Parquet를 선택하세요.";
    $("model-input-name").textContent=reused?(candidate?.name||"기존 후보 미선택"):qaReady?item.name+" · "+number(info.rows)+"행":"②에서 학습용 Parquet를 준비하세요.";
    $("training-plan").textContent="학습 입력: "+inputName+" → 모델: "+(names.join(" · ")||"선택 필요");
    $("training-readiness").textContent=workerIssue()|| (reused?(candidate?"기존 후보로 판단 모델을 다시 학습합니다.":"기존 후보를 먼저 선택하세요."):qaReady?(embeddingReady()?"Parquet와 임베딩 모델이 준비됐습니다. 학습 시작을 누르세요.":"③에서 임베딩 모델을 선택하세요."):"②에서 전처리를 완료하거나 저장한 Parquet를 선택하세요. 원천 자료를 직접 학습 입력으로 사용하지 않습니다.");
    $("results-state").textContent=activeJob?.status==="completed"?"현재 확인하는 결과: "+activeJob.name:activeJob?"실험 "+activeJob.name+" · "+(statusNames[activeJob.status]||activeJob.status):"학습이 완료되면 여기에 모델별 결과가 표시됩니다. 아래에서 저장한 실험도 열 수 있습니다.";
  }
  function draftPreprocessing(){
    const column_map={};for(const input of $("mapping").querySelectorAll("input"))if(input.value!==input.dataset.column)column_map[input.dataset.column]=input.value;
    return {...preprocessingConfig,method:$("method").value,method_options:{...($("method").value==="mldata"?preprocessingConfig.method_options||{}:{}),lowercase:$("lowercase").checked,...($("method").value==="mldata"?{remove_reactions:$("reactions").checked}:{})},
      csv:{encoding:$("encoding").value,delimiter:$("delimiter").value==="tab"?"\t":$("delimiter").value,column_map}};
  }
  async function editorApi(path,body){
    const response=await fetch("/editor/api/"+path,body===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
    const result=await response.json();if(!response.ok)throw Error(typeof result.detail==="string"?result.detail:JSON.stringify(result.detail));return result;
  }
  async function watchProcessing(identifier){
    clearTimeout(processingTimer);processingJob=await editorApi("jobs/"+encodeURIComponent(identifier));
    $("processing-log-panel").hidden=false;$("processing-log").textContent=processingJob.log||"전처리 실행기가 자료를 읽고 있습니다.";
    if(processingJob.status==="completed"){
      const useResult=processingSource===$("source").value;
      await refreshStatus(useResult?"prepared-"+identifier:undefined);
      if(!useResult){notice("전처리 완료. 결과는 ①의 전처리 자료 목록에서 선택할 수 있습니다.","success");return;}
      $("processing-state").textContent="전처리 완료 · "+number(processingJob.rows)+"행 Parquet 저장: "+processingJob.output;
      $("use-prepared").disabled=false;$("prepared-data-output").hidden=false;
      $("qa-output-name").textContent="이번 전처리 결과";$("qa-output-path").textContent=processingJob.output;$("qa-output-details").textContent=number(processingJob.rows)+"행 · 저장한 결과를 학습에 사용하세요.";
      $("download-prepared").href="/editor/api/jobs/"+identifier+"/download?format=parquet";
      notice("전처리 완료. Parquet가 저장됐습니다. 결과를 내려받거나 ③ 모델 선택으로 넘기세요.","success");
    }else if(["queued","running"].includes(processingJob.status)){
      renderWorkflow();processingTimer=setTimeout(()=>watchProcessing(identifier).catch(showError),2000);
    }else{renderWorkflow();notice(processingJob.error||"전처리에 실패했습니다. 진행 로그를 확인하세요.","error");}
  }
  const modelHelp={logistic:"숫자 특징의 가중치를 학습하는 로지스틱 회귀. 표준화 후 확률을 계산합니다.",random_forest:"서로 다른 결정나무 여러 개를 학습해 판단을 합치는 랜덤포레스트.",xgboost:"앞선 나무의 오류를 다음 나무가 보완하는 XGBoost 부스팅.",catboost:"오류를 차례로 보완하는 CatBoost 부스팅. 이 파이프라인에서는 숫자 특징을 사용합니다.",lightgbm_base:"기본 설정의 LightGBM. 서비스 판단 성능을 비교하는 기준 모델입니다.",lightgbm_tuned:"별도 조건으로 비교하는 LightGBM. 같은 알고리즘의 다른 학습 설정입니다."};
  function modelDescription(name){return modelHelp[name]||"캐시 후보의 정답 확률을 계산하는 판단 모델.";}
  // 이동 버튼은 작업 영역을 바꿀 뿐 전처리·학습을 실행하거나 설정을 바꾸지 않는다.
  function bindNavigation(){
    for(const button of document.querySelectorAll("[data-step-target]"))button.onclick=()=>jumpTo(button.dataset.stepTarget);
    $("previous-step").onclick=()=>showStep(activeStep-1);
    $("next-step").onclick=()=>showStep(activeStep+1);
    const restore=()=>{const id=window.location?.hash?.slice(1);const index=workflowSteps.findIndex(step=>step.target===id||step.panel===id);showStep(index<0?0:index,{focus:false,remember:false});};
    restore();window.addEventListener?.("hashchange",restore);
  }
  function useSelectedSource(){
    document.querySelector('input[name="mode"][value="full"]').checked=true;updateMode();
  }
  function modelInput(model,key){return $("model-"+model+"-"+key);}
  function settingsMode(){return document.querySelector('input[name="settings-source"]:checked')?.value==="preset"?"preset":"custom";}
  function renderSettingsSource(){
    if(!controlsReady)return;
    if(mode()==="sweep")$("settings-custom").checked=true;
    $("settings-preset").disabled=mode()==="sweep";
    $("comparison-profile").disabled=settingsMode()!=="preset";
    $("target_precision").disabled=mode()==="sweep"&&$("sweep-threshold-mode").value==="fixed";
    $("settings-source-summary").textContent=settingsMode()==="preset"?"적용할 설정: 기본값 · "+($("comparison-profile").value==="quick"?"간단 탐색":"보고서 탐색"):"적용할 설정: 직접 설정 · 아래 입력값만 사용합니다.";
    $("ablation-settings").hidden=!["full","compare"].includes(mode());$("run-ablation").disabled=!["full","compare"].includes(mode());
  }
  function markCustomSettings(){ $("settings-custom").checked=true;renderSettingsSource(); }
  function applyPreset(){
    $("settings-preset").checked=true;
    fillModelSettings($("comparison-profile").value==="quick"?metadata.model_quick_defaults:metadata.model_defaults);
    renderSettingsSource();updateMode();notice("기본값을 적용했습니다. 특징 제거 실험 체크는 그대로 유지합니다.","success");
  }
  function candidateSearch(){
    if(!compositeSettings)return {ensemble:{enabled:false,candidates:[],sizes:[]},cascade:{enabled:false,first:[],second:[]}};
    if(!$("pool-ensemble-logistic"))return compositeSettings;
    const pool=group=>Object.keys(metadata.model_fields).filter(name=>$("pool-"+group+"-"+name)?.checked);
    const depth=Number($("cascade-depth").value),stages=["first","second","third","fourth"].slice(0,depth).map(pool);
    return {ensemble:{enabled:$("ensemble-enabled").checked,candidates:pool("ensemble"),sizes:[2,3,4,5,6].filter(size=>$("ensemble-size-"+size).checked),
      methods:[...($("ensemble-soft").checked?["soft_voting"]:[]),...($("ensemble-hard").checked?["hard_voting"]:[])],weight_mode:$("ensemble-weight-mode").value,
      weights:$("ensemble-enabled").checked&&$("ensemble-weight-mode").value==="manual"?Object.fromEntries(pool("ensemble").map(name=>[name,Number($("ensemble-weight-"+name).value)])):{},
      weight_candidates:$("ensemble-enabled").checked&&$("ensemble-weight-mode").value==="tune"?$("ensemble-weight-candidates").value.split(",").map(value=>Number(value.trim())):[.25,.5,.75],
      vote_threshold:$("ensemble-enabled").checked&&$("ensemble-hard").checked?Number($("ensemble-vote-threshold").value):.5,tie_policy:$("ensemble-enabled").checked&&$("ensemble-hard").checked?$("ensemble-tie-policy").value:"reject"},
      cascade:{enabled:$("cascade-enabled").checked,first:stages[0],second:stages[1],stages,routing:$("cascade-routing").value,
        boundary_mode:$("cascade-boundary-mode").value,boundaries:$("cascade-enabled").checked&&$("cascade-boundary-mode").value==="fixed"?stages.slice(1).map((_,index)=>[$("cascade-routing").value==="below_accept"?0:Number($("cascade-low-"+(index+1)).value),$("cascade-routing").value==="above_reject"?1:Number($("cascade-high-"+(index+1)).value)]):[[.1,.9]]}};
  }
  function combinations(names,size){
    if(size===0)return [[]];const rows=[];
    for(let i=0;i<=names.length-size;i++)for(const rest of combinations(names.slice(i+1),size-1))rows.push([names[i],...rest]);
    return rows;
  }
  // 단계마다 후보 하나씩 고른 모든 순서. 같은 모델이 한 구조에 반복되면 제외한다.
  function stageCombinations(pools){
    if(!pools.length)return [[]];return pools[0].flatMap(name=>stageCombinations(pools.slice(1)).filter(rest=>!rest.includes(name)).map(rest=>[name,...rest]));
  }
  function previewComposites(){
    const search=candidateSearch(),specs=[];
    if(search.ensemble.enabled)for(const size of search.ensemble.sizes)for(const members of combinations(search.ensemble.candidates,size))
      for(const architecture of search.ensemble.methods||["soft_voting"])specs.push({architecture,members});
    if(search.cascade.enabled)for(const members of stageCombinations(search.cascade.stages||[search.cascade.first,search.cascade.second]))
      specs.push({architecture:"cascade",members,first:members[0],second:members[1]});
    return specs;
  }
  // 학습을 시작하기 전에 빈 조합·잘못된 숫자·과도한 구조 수를 화면에서 알려 준다.
  function structureError(search,specs){
    const ensemble=specs.filter(spec=>spec.architecture!=="cascade");
    if(search.ensemble.enabled&&!ensemble.length)return "앙상블 후보 2개 이상·조합 크기·결합 방식을 선택하세요.";
    if(search.cascade.enabled&&!specs.some(spec=>spec.architecture==="cascade"))return "각 단계에 서로 다른 모델 후보를 선택하세요.";
    if(specs.length>256)return "비교 구조는 최대 256개입니다. 후보·조합 크기·단계를 줄이세요.";
    if(search.ensemble.enabled&&search.ensemble.weight_mode==="manual"&&search.ensemble.candidates.some(name=>!Number.isFinite(search.ensemble.weights[name])||search.ensemble.weights[name]<=0))return "모든 후보의 가중치를 0보다 크게 입력하세요.";
    if(search.ensemble.enabled&&search.ensemble.weight_mode==="tune"&&search.ensemble.weight_candidates?.some(value=>!Number.isFinite(value)||value<=0||value>=1))return "가중치 탐색 후보는 0~1 사이입니다.";
    if(search.cascade.enabled&&search.cascade.boundary_mode==="fixed"&&search.cascade.boundaries.some(([low,high])=>!Number.isFinite(low)||!Number.isFinite(high)||low<0||high>1||(search.cascade.routing==="uncertain"&&low>=high)))return "단계 경계는 0 ≤ 하한 < 상한 ≤ 1입니다.";
    return "";
  }
  const routingNames={uncertain:"중간 점수만 다음",below_accept:"상한 이하 모두 다음",above_reject:"하한 이상 모두 다음"};
  // 모델 상자와 연결 조건을 그림으로 보여 준다. 사용자 이름은 HTML로 실행하지 않는다.
  function renderStructures(specs,search){
    const holder=$("structure-diagrams");if(!holder)return;holder.replaceChildren();
    for(const spec of specs.slice(0,8)){
      const card=document.createElement("section"),title=document.createElement("strong"),flow=document.createElement("div"),description=document.createElement("p");
      card.className="structure-card";flow.className="architecture-flow";
      const block=(text,kind="")=>{const node=document.createElement("span");node.className="flow-block "+kind;node.textContent=text;flow.append(node);};
      const arrow=()=>{const node=document.createElement("span");node.className="flow-arrow";node.textContent="→";flow.append(node);};
      const parallel=spec.architecture!=="cascade";title.textContent=parallel?(spec.architecture==="hard_voting"?"병렬 · 예/아니오 투표":"병렬 · 확률 평균"):"직렬 · "+spec.members.length+"단계";
      block("후보 특징");arrow();
      if(parallel){
        const parts=document.createElement("span");parts.className="parallel-parts";for(const name of spec.members){const node=document.createElement("span");node.className="flow-block model";const share=search.ensemble.weight_mode==="manual"?search.ensemble.weights[name]/spec.members.reduce((sum,member)=>sum+search.ensemble.weights[member],0):search.ensemble.weight_mode==="equal"?1/spec.members.length:null;
          node.textContent=modelLabel(name)+(share===null?" · 비율은 val 선택":" · "+percent(share));parts.append(node);}flow.append(parts);arrow();
        block(spec.architecture==="hard_voting"?"가중 과반 투표":"가중 확률 평균","combine");
        description.textContent="모든 후보가 모든 모델을 통과. 가중치: "+({equal:"균등",manual:"직접 입력",tune:"val 탐색"}[search.ensemble.weight_mode]||"val 탐색")+(spec.architecture==="hard_voting"?` · 찬성 기준 ${search.ensemble.vote_threshold} · 동점 ${search.ensemble.tie_policy==="accept"?"승인":"거절"}`:"");
      }else{
        spec.members.forEach((name,index)=>{block(`${index+1}차 · ${modelLabel(name)}`,"model");if(index<spec.members.length-1){arrow();const pair=search.cascade.boundaries?.[index]||search.cascade.boundaries?.[0];block((routingNames[search.cascade.routing]||routingNames.uncertain)+(search.cascade.boundary_mode==="fixed"?(search.cascade.routing==="below_accept"?` (점수 ≤ ${pair[1]})`:search.cascade.routing==="above_reject"?` (점수 ≥ ${pair[0]})`:` (${pair[0]} ≤ 점수 ≤ ${pair[1]})`):" · val에서 경계 선택"),"gate");arrow();}});
        description.textContent="각 단계 조건을 통과한 문의만 다음 모델 호출. 조기 종료는 현재 점수 유지, 강제 거절은 -1. 마지막에 최종 채택 기준 적용.";
      }
      arrow();block("val 채택 기준","decision");card.append(title,flow,description);holder.append(card);
    }
    if(specs.length>8){const note=document.createElement("p");note.textContent=`그림은 처음 8개 표시. 전체 ${specs.length}개는 아래 목록에서 확인.`;holder.append(note);}
  }
  function compositeParts(){
    const names=new Set();for(const spec of previewComposites())for(const name of spec.members||[spec.first,spec.second])names.add(name);return [...names];
  }
  function modelLabel(name){
    if(name.startsWith("hard_voting__"))return "투표 · "+name.slice(13).split("__").map(part=>modelNames[part]||part).join(" + ");
    if(name.startsWith("voting__"))return name.slice(8).split("__").map(part=>modelNames[part]||part).join(" + ");
    if(name.startsWith("cascade__"))return name.slice(9).split("__").map(part=>modelNames[part]||part).join(" → ");
    return modelNames[name]||name;
  }
  function effectiveModels(){
    if(mode()==="sweep")return sweepUI?.names()||[];
    const names=new Set([...chosenModels,"lightgbm_base"]);
    if(["full","compare"].includes(mode())&&$("run-ablation")?.checked)names.add("lightgbm_tuned");
    for(const name of chosenModels)for(const dependency of metadata?.model_options?.[name]?.dependencies||[])names.add(dependency);
    for(const name of compositeParts())names.add(name);
    return [...names];
  }
  function editableModels(){
    return Object.keys(metadata?.model_fields||{}).filter(name=>mode()==="fast"?name==="lightgbm_base":effectiveModels().includes(name));
  }
  // 사용자의 로컬 선택은 유지한다. 기본 BGE는 있으면 재사용, 없으면 자동 준비한다.
  function updateEmbedding(){
    const info=metadata?.embedding;if(!info)return;
    const previous=$("embedding-local").value;
    const options=info.models.map(item=>{const node=option(item.id,item.id+(item.ready?"":" · 검수 필요"));node.disabled=!item.ready;return node;});
    $("embedding-local").replaceChildren(option("", "모델 폴더 선택"),...options);
    if(info.models.some(item=>item.ready&&item.id===previous))$("embedding-local").value=previous;
    $("embedding-cached").disabled=!info.cached;
    if(!embeddingChoice){
      const configured=info.models.find(item=>item.ready&&item.id===info.configured_local_id);
      embeddingChoice=configured&&info.configured_mode==="local"?{mode:"local",local_id:configured.id}:{mode:info.cached?"cache_only":"download"};
    }
    if(embeddingChoice.mode==="local")$("embedding-local").value=embeddingChoice.local_id||"";
    for(const input of document.querySelectorAll('input[name="embedding-source"]'))input.checked=input.value===embeddingChoice.mode;
    $("embedding-status").textContent=(info.cached?"기존 기본 BGE 준비됨: ":"기본 BGE 캐시 없음: ")+info.model_name;
    $("embedding-folder").textContent=info.folder;$("embedding-container-folder").textContent=info.container_folder||"/app/"+info.folder;
    $("embedding-errors").textContent=info.models.filter(item=>!item.ready).map(item=>item.id+": "+item.error).join(" · ");
    const selected=info.models.find(item=>item.id===embeddingChoice.local_id);
    $("embedding-choice-help").textContent=embeddingChoice.mode==="local"?(selected?.ready?"선택한 모델: "+selected.id+" · 실제 파일: "+(selected.path||info.folder+"/"+selected.id):info.models.length?"선택 가능한 완성 모델이 없습니다. 위의 검수 오류를 확인하세요.":"모델 자료함이 비어 있습니다. 모델 전체 폴더를 넣고 목록을 새로고침하세요."):embeddingChoice.mode==="cache_only"?(info.cached?"이미 받은 고정 버전 BGE를 사용합니다.":"선택한 기존 캐시가 없습니다. 모델 폴더 또는 자동 준비를 선택하세요."):"학습 시작 시 BGE가 없으면 받고, 이미 있으면 재사용합니다.";
  }
  function selectEmbedding(mode){
    embeddingChoice={mode};
    if(mode==="local")embeddingChoice.local_id=metadata.embedding.models.find(item=>item.ready&&item.id===$("embedding-local").value)?.id||metadata.embedding.models.find(item=>item.ready)?.id||"";
    updateEmbedding();updateMode();
  }
  function embeddingReady(){
    if(!embeddingChoice)return false;
    if(embeddingChoice.mode==="cache_only")return metadata.embedding.cached;
    return embeddingChoice.mode!=="local"||metadata.embedding.models.some(item=>item.ready&&item.id===embeddingChoice.local_id);
  }
  function selectedDevice(){return $("device").value||"auto";}
  function workerIssue(){
    const all=metadata?.workers||[],device=selectedDevice();
    if(!all.length)return "학습 실행기 미연결. Start-Workbench.cmd로 실행기를 켜고 목록을 새로고침하세요.";
    const matching=all.filter(worker=>device==="auto"||worker.device===device);
    if(!matching.length){
      const name=device==="cuda"?"GPU":"CPU",available=[...new Set(all.map(worker=>worker.device==="cuda"?"GPU":"CPU"))].join(" / ");
      return name+" 실행기 미연결 · 현재 연결: "+available+". "+(device==="cuda"?"Start-Workbench.cmd -Gpu":"Start-Workbench.cmd")+"로 실행기를 켜세요.";
    }
    return matching.some(selectionWorkerReady)?"":"선택한 실행기가 이 학습 방식을 지원하지 않습니다. Start-Workbench.cmd로 앱 코드를 갱신하세요.";
  }
  function selectionWorkerReady(worker){
    if(selectedDevice()!=="auto"&&worker.device!==selectedDevice())return false;
    if(mode()==="sweep")return worker.capabilities?.includes("qa_20261008")&&worker.capabilities?.includes("parameter_sweep");
    return worker.capabilities?.includes("qa_20261008")&&(mode()!=="full"||source()?.kind!=="raw"||worker.capabilities?.includes("preprocessing_rules"))&&(mode()!=="full"||worker.capabilities?.includes("embedding_sources"))&&worker.capabilities?.includes("model_specific_settings")&&(mode()==="fast"||(worker.capabilities?.includes("composite_candidates")&&worker.capabilities?.includes("composite_structures")))&&
      (mode()!=="compare"||worker.capabilities?.includes("seven_model_comparison"));
  }
  function updateModelSelection(){
    // 첫 상태 조회는 동적 체크박스를 만들기 전이다. 생성 완료 뒤에만 요소를 갱신한다.
    if(!controlsReady)return;
    if(mode()==="sweep"){$("model-selection").hidden=true;compositeError="";updateModelTabs();return;}
    const names=effectiveModels(),required=new Set(["lightgbm_base"]);
    if(["full","compare"].includes(mode())&&$("run-ablation").checked)required.add("lightgbm_tuned");
    for(const name of chosenModels)for(const dependency of metadata?.model_options?.[name]?.dependencies||[])required.add(dependency);
    for(const name of compositeParts())required.add(name);
    for(const name of Object.keys(metadata?.model_options||{})){
      const input=$("choose-"+name);if(!input)continue;
      input.checked=names.includes(name);input.disabled=required.has(name);
      $("choice-note-"+name).textContent=name==="lightgbm_base"?"필수 서비스 기준":required.has(name)?(name==="lightgbm_tuned"&&$("run-ablation").checked?"특징 제거 실험 기준 모델":"선택한 결합 구조의 필수 부품"):
        (metadata.model_options[name].dependencies||[]).map(member=>metadata.model_options[member].label).join(" + ");
    }
    $("model-selection").hidden=mode()==="fast";
    const search=candidateSearch(),specs=previewComposites(),ensembleCount=specs.filter(spec=>spec.architecture!=="cascade").length;
    compositeError=structureError(search,specs);
    $("composite-search-summary").textContent=compositeError||`비교 구조: 앙상블 ${ensembleCount}개 · 캐스케이드 ${specs.length-ensembleCount}개. 직접 설정은 고정 적용, 자동 설정·최종 채택 기준은 val에서 선택.`;
    $("composite-preview").replaceChildren();for(const spec of specs){const row=document.createElement("li");row.textContent=(spec.architecture==="hard_voting"?"투표 · ":spec.architecture==="soft_voting"?"확률 평균 · ":"캐스케이드 · ")+spec.members.map(modelLabel).join(spec.architecture==="cascade"?" → ":" + ");$("composite-preview").append(row);}
    if($("cascade-depth")){
      const depth=Number($("cascade-depth").value);$("cascade-stage-3").hidden=depth<3;$("cascade-stage-4").hidden=depth<4;
      $("cascade-boundary-2").hidden=depth<3;$("cascade-boundary-3").hidden=depth<4;
      for(let step=1;step<=3;step++)for(const kind of ["low","high"])$("cascade-"+kind+"-"+step).disabled=!search.cascade.enabled||search.cascade.boundary_mode!=="fixed"||step>=depth||(kind==="low"&&search.cascade.routing==="below_accept")||(kind==="high"&&search.cascade.routing==="above_reject");
      for(const name of Object.keys(metadata.model_fields))$("ensemble-weight-label-"+name).hidden=!search.ensemble.candidates.includes(name);
      $("ensemble-weights").hidden=!search.ensemble.enabled||search.ensemble.weight_mode!=="manual";$("ensemble-tuning-controls").hidden=!search.ensemble.enabled||search.ensemble.weight_mode!=="tune";
      $("ensemble-vote-controls").hidden=!search.ensemble.enabled||!search.ensemble.methods.includes("hard_voting");
      for(const id of ["ensemble-soft","ensemble-hard","ensemble-weight-mode"])$(id).disabled=!search.ensemble.enabled;
      $("ensemble-weight-candidates").disabled=!search.ensemble.enabled||search.ensemble.weight_mode!=="tune";
      for(const id of ["ensemble-vote-threshold","ensemble-tie-policy"])$(id).disabled=!search.ensemble.enabled||!search.ensemble.methods.includes("hard_voting");
      for(const size of [2,3,4,5,6])$("ensemble-size-"+size).disabled=!search.ensemble.enabled;
      for(const id of ["cascade-depth","cascade-routing","cascade-boundary-mode"])$(id).disabled=!search.cascade.enabled;
      for(const name of Object.keys(metadata.model_fields)){
        $("pool-ensemble-"+name).disabled=!search.ensemble.enabled;
        $("ensemble-weight-"+name).disabled=!search.ensemble.enabled||search.ensemble.weight_mode!=="manual"||!search.ensemble.candidates.includes(name);
        for(const [index,group] of ["first","second","third","fourth"].entries())$("pool-"+group+"-"+name).disabled=!search.cascade.enabled||index>=depth;
      }
      $("cascade-rule-help").textContent={uncertain:"하한 미만은 거절. 하한~상한(양끝 포함)은 다음 모델. 상한 초과는 현재 점수로 종료.",below_accept:"상한 초과는 현재 점수로 종료. 나머지는 낮은 점수도 다음 모델에서 재검사.",above_reject:"하한 미만은 거절. 나머지는 높은 점수도 다음 모델에서 재검사."}[search.cascade.routing];
    }
    $("ensemble-members").textContent=search.ensemble.enabled?"사용할 후보 모델: "+search.ensemble.candidates.map(modelLabel).join(" + ")+" · 생성할 앙상블 "+ensembleCount+"개":"앙상블 꺼짐 · 켠 뒤 아래 모델을 체크하세요.";
    $("cascade-members").textContent=search.cascade.enabled?"단계별 후보: "+(search.cascade.stages||[search.cascade.first,search.cascade.second]).map((pool,index)=>(index+1)+"차 ["+pool.map(modelLabel).join(", ")+"]").join(" → "):"캐스케이드 꺼짐 · 켠 뒤 1차·2차 모델을 각각 체크하세요.";
    renderStructures(specs,search);
    $("model-selection-summary").textContent="이번 실행: "+names.map(name=>metadata.model_options?.[name]?.label||name).join(" · ")+". 선택하지 않은 나머지 모델은 학습하지 않습니다.";
    updateModelTabs();renderWorkflow();
  }
  function buildModelSelection(){
    if(!metadata.model_options)throw new Error("모델 체크 화면을 업데이트하세요. Start-Workbench.cmd를 다시 실행하세요.");
    // 처음에는 필수 기준만 켠다. 사용자가 고른 후보군의 부품을 자동으로 더한다.
    chosenModels=new Set(["lightgbm_base"]);
    for(const [name,info] of Object.entries(metadata.model_options)){
      if(info.group!=="single")continue;
      const label=document.createElement("label"),input=document.createElement("input"),text=document.createElement("span"),note=document.createElement("small");
      label.className="model-choice";input.type="checkbox";input.id="choose-"+name;input.value=name;
      text.textContent=info.label;const description=document.createElement("small");description.textContent=modelDescription(name);text.append(description);note.id="choice-note-"+name;text.append(note);label.append(input,text);
      input.onchange=()=>{if(input.checked)chosenModels.add(name);else chosenModels.delete(name);updateModelSelection();};
      $("single-model-choices").append(label);
    }
    for(const [id,names] of [["models-all",Object.keys(metadata.model_options).filter(name=>metadata.model_options[name].group==="single")],["models-single",Object.keys(metadata.model_options).filter(name=>metadata.model_options[name].group==="single")],["models-reset",["lightgbm_base"]]]){
      $(id).onclick=()=>{chosenModels=new Set(names);if(id!=="models-all"){$("ensemble-enabled").checked=false;$("cascade-enabled").checked=false;}updateMode();};
    }
    buildCandidatePools();
    controlsReady=true;
    updateModelSelection();
  }
  // 실험 기록을 불러오면 모델 순서뿐 아니라 가중치·투표·단계 경계도 복원한다.
  function fillCandidatePools(values){
    const defaults=metadata.composite_defaults,raw=values||defaults;if(!defaults)return;
    compositeSettings={ensemble:{...defaults.ensemble,...raw.ensemble},cascade:{...defaults.cascade,...raw.cascade}};
    const ensemble=compositeSettings.ensemble,cascade=compositeSettings.cascade,stages=cascade.stages||[cascade.first,cascade.second];
    const pools=[ensemble.candidates,...stages];while(pools.length<5)pools.push(pools.length===3?["xgboost"]:["catboost"]);
    for(const [index,group] of ["ensemble","first","second","third","fourth"].entries())
      for(const name of Object.keys(metadata.model_fields))$("pool-"+group+"-"+name).checked=pools[index].includes(name);
    $("ensemble-enabled").checked=ensemble.enabled;$("cascade-enabled").checked=cascade.enabled;
    for(const size of [2,3,4,5,6])$("ensemble-size-"+size).checked=ensemble.sizes.includes(size);
    $("ensemble-soft").checked=(ensemble.methods||["soft_voting"]).includes("soft_voting");$("ensemble-hard").checked=(ensemble.methods||[]).includes("hard_voting");
    $("ensemble-weight-mode").value=ensemble.weight_mode||"tune";$("ensemble-weight-candidates").value=(ensemble.weight_candidates||[.25,.5,.75]).join(", ");
    for(const name of Object.keys(metadata.model_fields))$("ensemble-weight-"+name).value=ensemble.weights?.[name]??1;
    $("ensemble-vote-threshold").value=ensemble.vote_threshold??.5;$("ensemble-tie-policy").value=ensemble.tie_policy||"reject";
    $("cascade-depth").value=stages.length;$("cascade-routing").value=cascade.routing||"uncertain";$("cascade-boundary-mode").value=cascade.boundary_mode||"tune";
    for(let step=1;step<=3;step++){const pair=cascade.boundaries?.[step-1]||cascade.boundaries?.[0]||[.1,.9];$("cascade-low-"+step).value=pair[0];$("cascade-high-"+step).value=pair[1];}
  }
  // 후보 체크·구조 선택·숫자 입력을 만들고 변경 때 실제 생성할 조합을 다시 계산한다.
  function buildCandidatePools(){
    for(const [group,target] of [["ensemble","ensemble-candidates"],["first","cascade-first"],["second","cascade-second"],["third","cascade-third"],["fourth","cascade-fourth"]]){
      for(const [name,info] of Object.entries(metadata.model_fields)){
        const label=document.createElement("label"),input=document.createElement("input"),text=document.createElement("span");
        label.className="model-choice";input.type="checkbox";input.id="pool-"+group+"-"+name;text.textContent=info.label;const description=document.createElement("small");description.textContent=modelDescription(name);text.append(description);input.onchange=updateMode;label.append(input,text);$(target).append(label);
      }
    }
    for(const [name,info] of Object.entries(metadata.model_fields)){
      const label=document.createElement("label"),input=document.createElement("input");label.id="ensemble-weight-label-"+name;label.textContent=info.label+" 가중치";input.type="number";input.id="ensemble-weight-"+name;input.min="0.001";input.step="0.1";input.value=1;input.onchange=updateMode;label.append(input);$("ensemble-weights").append(label);
    }
    for(const size of [2,3,4,5,6]){const label=document.createElement("label"),input=document.createElement("input"),text=document.createElement("span");input.type="checkbox";input.id="ensemble-size-"+size;input.onchange=updateMode;text.textContent=size+"개 조합";label.append(input,text);$("ensemble-sizes").append(label);}
    for(const id of ["ensemble-enabled","cascade-enabled","ensemble-soft","ensemble-hard","ensemble-weight-mode","ensemble-weight-candidates","ensemble-vote-threshold","ensemble-tie-policy","cascade-depth","cascade-routing","cascade-boundary-mode"])
      $(id).onchange=updateMode;
    for(let step=1;step<=3;step++)for(const kind of ["low","high"])$("cascade-"+kind+"-"+step).onchange=updateMode;
    fillCandidatePools(metadata.composite_defaults);
  }
  function fillModelSettings(values){
    for(const [model,settings] of Object.entries(values||{}))for(const [key,value] of Object.entries(settings)){
      const input=modelInput(model,key);if(input)input.value=Array.isArray(value)?value.join(", "):value;
    }
  }
  function updateModelTabs(){
    const visible=editableModels();
    if(!visible.includes(activeModel))activeModel=visible[0]||"lightgbm_base";
    for(const name of Object.keys(metadata?.model_fields||{})){
      const tab=$("tab-"+name),panel=$("panel-"+name);if(!tab||!panel)continue;
      tab.hidden=!visible.includes(name);tab.setAttribute("aria-selected",String(name===activeModel));tab.tabIndex=name===activeModel?0:-1;
      panel.hidden=name!==activeModel||!visible.includes(name);
      for(const key of Object.keys(metadata.model_fields[name].fields)){const input=modelInput(name,key);if(input)input.disabled=mode()==="sweep"&&(key===sweepUI?.parameter(name)||key==="trials"||key==="early_stopping_rounds"&&!$("sweep-early").checked);}
    }
  }
  function buildModelSettings(){
    if(!metadata.model_fields)throw new Error("모델별 설정 화면을 업데이트하세요. Start-Workbench.cmd를 다시 실행하세요.");
    for(const [model,spec] of Object.entries(metadata.model_fields)){
      const tab=document.createElement("button");tab.id="tab-"+model;tab.type="button";tab.className="secondary";tab.textContent=spec.label;
      tab.setAttribute("role","tab");tab.setAttribute("aria-controls","panel-"+model);tab.onclick=()=>{activeModel=model;updateModelTabs();};
      tab.onkeydown=event=>{if(!["ArrowLeft","ArrowRight","Home","End"].includes(event.key))return;event.preventDefault();
        const names=editableModels();let index=names.indexOf(activeModel);
        index=event.key==="Home"?0:event.key==="End"?names.length-1:(index+(event.key==="ArrowRight"?1:-1)+names.length)%names.length;
        activeModel=names[index];updateModelTabs();$("tab-"+activeModel).focus();};$("model-tabs").append(tab);
      const panel=document.createElement("div");panel.id="panel-"+model;panel.className="model-panel";panel.setAttribute("role","tabpanel");panel.setAttribute("aria-labelledby",tab.id);
      const title=document.createElement("h3");title.textContent=spec.label+" 학습 설정";panel.append(title);
      const grid=document.createElement("div");grid.className="settings-grid";
      for(const [key,field] of Object.entries(spec.fields)){
        const label=document.createElement("label"),input=document.createElement("input");label.textContent=field.label;input.id="model-"+model+"-"+key;
        const scalar=["int","float"].includes(field.kind);input.type=scalar?"number":"text";
        if(scalar){input.min=field.min;input.max=field.max;input.step=field.kind==="int"?"1":"any";}
        else{input.maxLength=300;const hint=document.createElement("small");hint.textContent="쉼표로 후보 구분";label.append(hint);}
        input.oninput=input.onchange=()=>{markCustomSettings();updateMode();};label.append(input);grid.append(label);
      }
      panel.append(grid);$("model-panels").append(panel);
    }
    fillModelSettings(mode()==="compare"?metadata.model_quick_defaults:metadata.model_defaults);updateModelTabs();
  }
  function draftModelSettings(){
    const result={};
    for(const [model,spec] of Object.entries(metadata.model_fields)){
      if(!editableModels().includes(model))continue;
      result[model]={};
      for(const [key,field] of Object.entries(spec.fields)){
        if(mode()==="sweep"&&(key===sweepUI?.parameter(model)||key==="trials"||key==="early_stopping_rounds"&&!$("sweep-early").checked))continue;
        const raw=modelInput(model,key).value.trim();if(!raw)throw new Error(spec.label+" · "+field.label+"을 입력하세요.");
        const scalar=["int","float"].includes(field.kind);
        if(mode()==="sweep"&&!scalar&&raw.includes(","))throw new Error(spec.label+" · 스윕에서 다른 파라미터는 값 하나로 고정하세요.");
        result[model][key]=scalar?Number(raw):raw.split(",").map(value=>{const item=value.trim();if(!item)throw new Error("비어 있는 후보가 있습니다.");return field.kind==="features"&&["sqrt","log2"].includes(item)?item:Number(item);});
      }
    }
    return result;
  }
  // 모드에 따라 실제 쓰이는 설정만 보여 준다. 빠른 실험은 기존 후보를 그대로 사용한다.
  function updateMode() {
    const full=mode()==="full";
    $("embedding-panel").hidden=!full;$("embedding-local").disabled=embeddingChoice?.mode!=="local";
    $("source-panel").hidden=false;$("fast-source-panel").hidden=full;$("full-settings").hidden=!full;
    renderSettingsSource();$("sweep-controls").hidden=mode()!=="sweep"; updateModelSelection();
    $("setup-help").hidden=!workerIssue();$("worker-help-message").textContent=workerIssue();
    $("preprocessing-panel").hidden=!full||source()?.kind!=="raw";
    const selectedDemo=full?source()?.demo:metadata?.fast_sources.find(item=>item.id===$("fast-source").value)?.demo;
    $("demo-warning").hidden=!selectedDemo;
    $("edit-source").hidden=!full||source()?.kind!=="raw";
    $("edit-source").href="/editor?dataset="+encodeURIComponent($("source").value);
    const compatible=metadata?.workers.some(selectionWorkerReady);
    $("start").disabled=(full&&(source()?.kind!=="processed"||!sourceInfo?.available||sourceInfo.id!==$("source").value)) || !controlsReady || preprocessingLoading || (mode()==="sweep"&&!sweepUI?.valid()) || (mode()!=="fast"&&Boolean(compositeError)) || !compatible || (!full&&(!metadata.fast_available||!$("fast-source").value)) || (full&&(!source()||source().ready===false||!embeddingReady()));
    $("use-source").disabled=!source()||source().ready===false;
    $("source-mode-help").textContent=full?"선택한 자료를 임베딩·학습에 사용합니다.":"지금은 기존 후보로 비교합니다. 자료 업로드는 가능하며, 새 자료를 학습하려면 선택한 자료 확인 버튼을 누르세요.";
    renderWorkflow();$("reactions").disabled=$("method").value!=="mldata";
    const item=source();$("source-info").textContent=item?(item.demo?"가상 상담 자료 · 형식과 실행 연습용":"선택한 자료: "+item.name)+(item.kind==="processed"?" · 전처리 건너뛰고 임베딩·학습부터 실행":"")+(item.ready===false?(item.kind==="processed"?" · QA Parquet 업로드·검수가 아직 필요합니다.":" · Train/Validation 업로드가 아직 필요합니다."):""):"사용할 자료를 올리거나 연습 자료를 만들어 주세요.";
  }
  // 현재 화면을 서버의 허용된 설정 구조로 만든다. 숫자 변환 실패는 서버에서도 거절한다.
  function draft() {
    const full=mode()==="full", settings={};
    for(const key of [...baseFields,...(full?extraFields:[])])if(!$(key).disabled)settings[key]=Number($(key).value);
    const request={name:$("experiment-name").value.trim()||"새 실험 · "+new Date().toLocaleString("ko-KR"),mode:mode(),settings,settings_mode:settingsMode(),model_settings:settingsMode()==="preset"?{}:draftModelSettings(),device:selectedDevice()};
    if(!full)request.source=$("fast-source").value;
    if(settingsMode()==="preset")request.comparison_profile=$("comparison-profile").value;
    if(!["fast","sweep"].includes(mode())){
      request.run_ablation=$("run-ablation").checked;
      request.selected_models=[...new Set([...chosenModels,"lightgbm_base",...($("run-ablation").checked?["lightgbm_tuned"]:[])])];
      request.composite_search=candidateSearch();
    }
    if(mode()==="sweep")request.parameter_sweep=sweepUI.read();
    if(full) {
      if(!embeddingReady())throw new Error("임베딩 모델 폴더 또는 기본 BGE 새로 받기를 선택하세요.");
      request.embedding_choice={...embeddingChoice};
      request.source=$("source").value;
      if(source()?.kind==="raw") {
        const column_map={};for(const input of $("mapping").querySelectorAll("input"))if(input.value!==input.dataset.column)column_map[input.dataset.column]=input.value;
        request.preprocessing={...preprocessingConfig,method:$("method").value,method_options:{...($("method").value==="mldata"?preprocessingConfig.method_options||{}:{}),lowercase:$("lowercase").checked,...($("method").value==="mldata"?{remove_reactions:$("reactions").checked}:{})},
          csv:{encoding:$("encoding").value,delimiter:$("delimiter").value==="tab"?"\t":$("delimiter").value,column_map}};
      }
    }
    return request;
  }
  // 첫 접속만 기본 모드/자료를 고른다. 주기 갱신은 사용자가 고른 조건을 바꾸지 않는다.
  async function refreshStatus(preferred, firstLoad=false) {
    metadata=await api("status");const previous=preferred||$("source").value;
    $("source").replaceChildren(option("","자료 선택"),...metadata.datasets.map(item=>option(item.id,item.name+(item.rows?` · ${number(item.rows)}건`:""))));
    if(metadata.datasets.some(item=>item.id===previous))$("source").value=previous;
    else if(firstLoad&&metadata.datasets.length){
      // 이미 짝지어진 최신 QA가 있으면 원천 전처리를 반복하지 않는다.
      const initial=metadata.datasets.find(item=>item.id==="latest_qa")||metadata.datasets.find(item=>item.kind==="processed")||metadata.datasets[0];
      $("source").value=initial.id;
    }
    const previousFast=$("fast-source").value;
    $("fast-source").replaceChildren(option("","재사용할 후보 선택"),...metadata.fast_sources.map(item=>option(item.id,item.name+(item.demo?" · 가상 연습 자료":""))));
    if(metadata.fast_sources.some(item=>item.id===previousFast))$("fast-source").value=previousFast;
    else if(firstLoad&&metadata.fast_sources.length)$("fast-source").value=metadata.fast_sources[0].id;
    const devices=[...new Set(metadata.workers.map(item=>item.device==="cuda"?"GPU":"CPU"))];
    $("worker-badge").textContent=devices.length?devices.join(" / ")+" 학습 실행기 연결됨":"학습 실행기 미연결";
    $("setup-help").hidden=metadata.workers.some(selectionWorkerReady);$("fast-hint").textContent=metadata.fast_available?"기존 후보 준비됨 · 첫 비교에 추천":"기존 후보 없음 · 전체 학습을 먼저 실행하세요";
    if(firstLoad)document.querySelector('input[name="mode"][value="full"]').checked=true;
    updateEmbedding();updateMode();await refreshSourceInfo();return metadata;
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
    const previousModel=$("history-model").value,names=new Set(Object.keys(modelNames));
    for(const record of records)for(const result of record.architecture_results||[])names.add(result.model);
    $("history-model").replaceChildren(...[...names].map(name=>option(name,modelLabel(name))));
    $("history-model").value=names.has(previousModel)?previousModel:"lightgbm_base";
    if(!selected.size)for(const item of records.filter(item=>item.status==="completed").slice(0,2))selected.add(item.id);
    for(const record of records) {
      const row=document.createElement("tr"),select=document.createElement("input");select.type="checkbox";select.checked=selected.has(record.id);select.disabled=record.status!=="completed";select.setAttribute("aria-label",record.name+" 비교");
      select.onchange=()=>{if(select.checked){if(selected.size>=2)selected.delete(selected.values().next().value);selected.add(record.id);}else selected.delete(record.id);history().catch(showError);};
      cell(row,"").append(select);cell(row,record.name+(record.demo?" · 가상 자료":"")+(record.mode==="baseline"?"":" · "+(record.mode==="fast"?"LGB 설정 비교":record.mode==="compare"?"여러 모델 비교":record.mode==="sweep"?"파라미터 변화 비교":"전체 학습")));
      const status=cell(row,"");const chip=document.createElement("span");chip.className="status-chip "+record.status;chip.textContent=statusNames[record.status]||record.status;status.append(chip);
      const values=metrics(record);cell(row,percent(values.precision));cell(row,percent(values.hit_rate));cell(row,number(values.hits));
      const actions=cell(row,"");if(record.id!=="baseline") {const button=document.createElement("button");button.className="secondary";button.textContent="열기";button.onclick=async()=>{try{await watch(record.id);jumpTo(record.status==="completed"?"performance-comparison":"training-controls");}catch(error){showError(error);}};actions.append(button);}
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
    const displayed=record.request?.selected_models?mainModels.filter(name=>results.some(item=>item.model===name)):mainModels;
    $("model-result-title").textContent="ModelMain · "+displayed.length+"개 모델 비교 · "+record.name;
    $("model-main-results").replaceChildren();$("model-detail-results").replaceChildren();
    $("architecture-results").replaceChildren();$("architecture-chart").replaceChildren();
    for(const name of displayed){
      const item=results.find(row=>row.model===name),row=document.createElement("tr"),detail=document.createElement("tr");
      cell(row,modelNames[name]);cell(detail,modelNames[name]);
      if(!item){const missing=cell(row,"미실행 · 새 비교 실행 필요");missing.colSpan=8;const other=cell(detail,"미실행");other.colSpan=8;}
      else{
        const thresholdCell=cell(row,decimal(item.threshold,6));if(typeof item.threshold==="number")thresholdCell.title=String(item.threshold);
        for(const value of [percent(item.val_hit_rate),percent(item.hit_rate),percent(item.precision),decimal(item.fit_seconds,2),decimal(item.val_candidate_ap),decimal(item.candidate_ap),decimal(item.candidate_roc_auc)])cell(row,value);
        for(const key of ["candidate_accuracy","candidate_precision","candidate_recall","candidate_f1"])cell(detail,percent(item[key]));
        for(const key of ["tp","fp","fn","tn"])cell(detail,number(item[key]));
      }
      $("model-main-results").append(row);$("model-detail-results").append(detail);
    }
    const composites=results.filter(row=>row.architecture==="soft_voting"||row.architecture==="hard_voting"||row.architecture==="cascade");
    $("composite-results").hidden=!composites.length;
    for(const item of composites) {
      const row=document.createElement("tr");cell(row,modelLabel(item.model));
      let settings="—";try{const params=JSON.parse(item.parameters_json||"{}");
        if(item.architecture==="cascade")settings=(params.members||[params.first,params.second]).map(modelLabel).join(" → ")+" · "+(routingNames[params.routing]||routingNames.uncertain)+" · "+JSON.stringify(params.boundaries||[[params.reject_below,params.accept_above]]);
        else settings=params.members.map((name,index)=>modelLabel(name)+" "+percent(params.weights[index])).join(" + ")+(item.architecture==="hard_voting"?` · 찬성 ≥ ${params.vote_threshold} · 동점 ${params.tie_policy==="accept"?"승인":"거절"}`:"");
      }catch{}
      cell(row,settings);cell(row,percent(item.precision));cell(row,percent(item.hit_rate));
      cell(row,item.achievable_on_val?"달성":"미달");cell(row,item.meets_target_on_test?"달성":"미달");
      cell(row,decimal(item.prediction_ms_per_query,4));let stages="—";if(item.architecture==="cascade"){try{const values=JSON.parse(item.stage_fractions_json||"[]");stages=values.length?values.map((value,index)=>`${index+1}차 ${percent(value)}`).join(" · "):percent(item.stage2_fraction_candidates);}catch{}}cell(row,stages);cell(row,typeof item.serialized_model_bytes==="number"?(item.serialized_model_bytes/1024/1024).toFixed(2)+" MB":"—");$("architecture-results").append(row);
    }
    // 한 축에 7개 모델의 적중률을 나란히 그린다. 승인하지 않은 경우 정밀도는 미평가다.
    for(const name of mainModels){const item=results.find(row=>row.model===name);if(!item)continue;
      const chart=document.createElement("div");chart.className="compare-row";const title=document.createElement("strong");title.textContent=modelNames[name];const bars=document.createElement("div");bars.className="bars";
      for(const [key,label,style] of [["precision","정밀도(test)",""],["hit_rate","적중률(test)","coverage"]]){const track=document.createElement("div"),fill=document.createElement("div"),caption=document.createElement("span");track.className="bar-track";fill.className="bar-fill "+style;fill.style.width=(Number.isFinite(item[key])?Math.max(0,Math.min(100,item[key]*100)):0)+"%";caption.className="bar-label";caption.textContent=label+" "+percent(item[key]);track.append(fill,caption);bars.append(track);}
      chart.append(title,bars);$("architecture-chart").append(chart);
    }
  }
  function cards(record) {
    $("current-cards").replaceChildren();if(["compare","sweep"].includes(record.mode))return;const values=record.metrics?.lightgbm||{};
    for(const [label,value] of [["정밀도 · 의도 기준",percent(values.precision)],["전체 문의 중 재사용 승인",percent(values.hit_rate)],["재사용 승인 건수",number(values.hits)]]) {
      const card=document.createElement("div"),title=document.createElement("strong"),caption=document.createElement("span");card.className="result-card";title.textContent=value;caption.textContent=label;card.append(title,caption);$("current-cards").append(card);
    }
  }
  async function watch(identifier) {
    current=identifier;clearTimeout(jobTimer);const record=await api("jobs/"+identifier);if(current!==identifier)return;
    $("progress-panel").hidden=false;$("job-name").textContent=record.name;$("job-status").textContent=(statusNames[record.status]||record.status)+(record.error?" · "+record.error:"");
    activeJob=record;renderWorkflow();
    drawArchitectures(record);window.drawParameterSweep(record);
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
  function action(id,task) {$(id).onclick=async()=>{const button=$(id);button.disabled=true;try{await task();}catch(error){showError(error);}finally{button.disabled=false;if(["start","run-preprocessing","use-prepared"].includes(id))updateMode();}};}
  // 업로드는 JSON/base64로 통째로 복사하지 않고 브라우저 파일을 스트림으로 보낸다.
  // 이 선택은 업로드 형식만 바꾼다. 실행 모드나 이미 선택한 학습 자료는 건드리지 않는다.
  function updateUploadForm() {
    const processed=$("upload-kind").value==="processed";
    $("qa-upload-panel").hidden=!processed;$("raw-upload-panel").hidden=processed;
  }
  function uploadFile(dataset,file,split) {
    return new Promise((resolve,reject)=>{const xhr=new XMLHttpRequest();xhr.open("POST",`/editor/api/workbench/datasets/${dataset}/files?filename=${encodeURIComponent(file.name)}&split=${split}`);xhr.setRequestHeader("Content-Type","application/octet-stream");
      xhr.upload.onprogress=event=>{if(event.lengthComputable){$("upload-progress").value=event.loaded/event.total*100;notice(event.loaded===event.total&&split==="qa"?`${file.name} 전송 완료 · 모든 행의 QA 규격 검사 중…`:`${file.name} 업로드 ${Math.round(event.loaded/event.total*100)}%`);}};
      xhr.onload=()=>{if(xhr.status>=200&&xhr.status<300)resolve();else{let detail;try{detail=JSON.parse(xhr.responseText).detail;}catch{detail="업로드에 실패했습니다.";}reject(new Error(detail));}};
      xhr.onerror=()=>reject(new Error("파일 업로드 연결이 끊겼습니다."));xhr.send(file);});
  }
  function portablePreprocessing(config){return Object.fromEntries(["method","method_options","csv","output_columns","rules","rule_name"].filter(k=>config[k]!==undefined).map(k=>[k,config[k]]));}
  async function loadPreprocessing(){
    if(source()?.kind!=="raw")throw new Error("원천 자료를 먼저 선택하세요.");
    const sourceId=$("source").value;preprocessingLoading=true;updateMode();
    try{
      const response=await fetch("/editor/api/config?dataset="+encodeURIComponent(sourceId));const result=await response.json();if(!response.ok)throw new Error(result.detail||"규칙을 불러오지 못했습니다.");
      if($("source").value!==sourceId)throw new Error("자료 선택이 바뀌었습니다. 선택한 자료의 규칙을 다시 불러오세요.");
      preprocessingConfig=portablePreprocessing(result.config);const config=preprocessingConfig;
      $("method").value=config.method;$("encoding").value=config.csv?.encoding||"utf-8-sig";$("delimiter").value=config.csv?.delimiter==="\t"?"tab":config.csv?.delimiter||",";
      $("lowercase").checked=config.method_options?.lowercase!==false;$("reactions").checked=config.method_options?.remove_reactions!==false;
      for(const input of $("mapping").querySelectorAll("input"))input.value=config.csv?.column_map?.[input.dataset.column]||input.dataset.column;
      $("loaded-preprocessing").textContent="이 자료의 저장된 짝짓기·답변 틀·중복·의도·컬럼 규칙을 적용합니다.";
    }finally{preprocessingLoading=false;updateMode();}
  }
  async function initialize() {
    bindNavigation();
    if(!["auto","cpu","cuda"].includes($("device").value))$("device").value="auto";
    $("history-model").replaceChildren(...Object.keys(modelNames).map(name=>option(name,modelNames[name])));$("history-model").value="lightgbm_base";$("history-model").onchange=()=>history().catch(showError);
    await refreshStatus(undefined,true);
    $("comparison-profile").value=mode()==="compare"?"quick":"report";
    sweepUI=new window.ParameterSweepForm(metadata,updateMode);
    buildModelSelection();buildModelSettings();
    $("comparison-profile").onchange=applyPreset;
    $("run-ablation").onchange=updateMode;
    $("settings-preset").onchange=applyPreset;$("settings-custom").onchange=()=>{renderSettingsSource();updateMode();};
    $("device").onchange=()=>{updateMode();const issue=workerIssue();notice(issue||"선택한 장치의 학습 실행기가 준비됐습니다.",issue?"error":"success");};
    $("method").onchange=updateMode;
    for(const key of [...baseFields,...extraFields])$(key).value=metadata.defaults[key];
    preprocessingConfig=portablePreprocessing(metadata.preprocessing);
    const preprocessing=metadata.preprocessing;$("method").value=preprocessing.method;$("encoding").value=preprocessing.csv?.encoding||"utf-8-sig";$("delimiter").value=preprocessing.csv?.delimiter==="\t"?"tab":preprocessing.csv?.delimiter||",";
    $("lowercase").checked=preprocessing.method_options?.lowercase!==false;$("reactions").checked=preprocessing.method_options?.remove_reactions!==false;
    for(const column of metadata.raw_columns) {const label=document.createElement("label"),input=document.createElement("input");label.textContent=column+" → CSV 컬럼";input.dataset.column=column;input.value=preprocessing.csv?.column_map?.[column]||column;label.append(input);$("mapping").append(label);}
    document.querySelectorAll('input[name="mode"]').forEach(input=>input.onchange=()=>{if(mode()==="sweep")for(const [name,spec] of Object.entries(metadata.model_fields))for(const [key,field] of Object.entries(spec.fields))if(!["int","float"].includes(field.kind))modelInput(name,key).value=modelInput(name,key).value.split(",")[0].trim();updateMode();});$("source").onchange=async()=>{updateMode();try{if(source()?.kind==="raw")await loadPreprocessing();await refreshSourceInfo();}catch(error){showError(error);}};$("fast-source").onchange=updateMode;
    document.querySelectorAll('input[name="embedding-source"]').forEach(input=>input.onchange=()=>{
      selectEmbedding(input.value);
    });
    $("embedding-local").onchange=()=>{embeddingChoice={mode:"local",local_id:$("embedding-local").value};updateEmbedding();updateMode();};
    action("embedding-refresh",async()=>{await refreshStatus();notice("모델 폴더 목록을 새로 읽었습니다.");});
    action("refresh",async()=>{await refreshStatus();await history();notice("자료 목록과 실행기 상태를 갱신했습니다.");});
    action("demo",async()=>{const result=await api("demo",{});await refreshStatus(result.id);$("n_build").value=200;$("n_train").value=300;modelInput("lightgbm_base","n_estimators").value=100;$("experiment-name").value="가상 상담 · 작동 연습";notice("가상 Train/Validation 자료를 만들었습니다. 점수는 연습용이며 실제 성능이 아닙니다.");});
    $("use-source").onclick=()=>{useSelectedSource();jumpTo("data-processing");};
    action("run-preprocessing",async()=>{
      if(source()?.kind!=="raw"||source().ready===false)throw Error("①에서 완성된 원천 자료를 선택하세요.");
      if(processingJob&&["queued","running"].includes(processingJob.status))throw Error("진행 중인 전처리가 끝난 뒤 실행하세요.");
      processingSource=$("source").value;processingJob=await editorApi("jobs?dataset="+encodeURIComponent(processingSource),draftPreprocessing());
      await watchProcessing(processingJob.id);
    });
    action("use-prepared",async()=>{
      if(processingJob?.status==="completed"&&processingSource===$("source").value){await refreshStatus("prepared-"+processingJob.id);}
      if(source()?.kind!=="processed"&&mode()==="full")throw Error("전처리 완료 Parquet를 선택하세요.");
      if(mode()==="full")useSelectedSource();updateMode();jumpTo("experiment-settings");
    });
    $("choose-qa-file").onclick=()=>{$("upload-kind").value="processed";updateUploadForm();$("qa-file").click();};
    for(const id of ["qa-file","train-file","validation-file"])$(id).onchange=()=>{$("upload-selection").textContent=["qa-file","train-file","validation-file"].flatMap(key=>Array.from($(key).files||[])).map(file=>file.name).join(" · ")||"파일을 선택하세요.";};
    $("upload-kind").onchange=updateUploadForm;updateUploadForm();
    action("upload",async()=>{
      const processed=$("upload-kind").value==="processed";
      const qa=Array.from($("qa-file").files),train=Array.from($("train-file").files),validation=Array.from($("validation-file").files);
      if(processed&&qa.length!==1)throw new Error("완성 QA Parquet 한 파일을 선택하세요.");
      if(!processed&&(!train.length||!validation.length))throw new Error("Train과 Validation 파일을 각각 선택하세요.");
      const dataset=await api("datasets",{name:$("dataset-name").value,kind:processed?"processed":"raw"});
      $("upload-progress").value=0;$("upload-progress").hidden=false;
      try{
        if(processed)await uploadFile(dataset.id,qa[0],"qa");
        else{for(const file of train)await uploadFile(dataset.id,file,"train");for(const file of validation)await uploadFile(dataset.id,file,"validation");}
      }finally{$("upload-progress").hidden=true;await refreshStatus("upload-"+dataset.id);}
      notice(processed?"QA 검수·등록 완료. 전처리를 건너뛰고 임베딩·학습합니다. 모델을 체크하고 학습 시작을 누르세요.":"원천 자료 업로드 완료. ②에서 CSV 컬럼과 규칙을 확인하고 전처리·저장을 실행하세요.","success");
    });
    action("load-preprocessing",async()=>{await loadPreprocessing();notice("선택 자료의 저장 규칙을 불러왔습니다.","success");});
    action("start",async()=>{const record=await api("jobs",draft());notice("실험을 예약했습니다. 학습 실행기가 실제 Kedro 파이프라인을 실행합니다.","success");await watch(record.id);await history();jumpTo("training-controls");});
    action("cancel",async()=>{await api("jobs/"+current+"/cancel",{});notice("중지 요청을 보냈습니다. 실행기가 해당 학습을 정리합니다.");await watch(current);});
    action("reuse",async()=>{const record=await api("jobs/"+current);const request=record.request;document.querySelector(`input[name="mode"][value="${request.mode}"]`).checked=true;
      chosenModels=new Set((request.selected_models||Object.keys(metadata.model_options)).filter(name=>metadata.model_options[name]?.group==="single"));
      let pools=request.composite_search;
      if(!pools){pools=JSON.parse(JSON.stringify(metadata.composite_defaults));pools.ensemble.enabled=false;pools.cascade.enabled=false;delete pools.cascade.stages;
        const legacy=(request.selected_models||Object.keys(metadata.model_options)).filter(name=>metadata.model_options[name]?.group!=="single");
        const voting=legacy.filter(name=>metadata.model_options[name]?.group==="soft_voting"),cascade=legacy.filter(name=>metadata.model_options[name]?.group==="cascade");
        if(voting.length){pools.ensemble.enabled=true;pools.ensemble.candidates=[...new Set(voting.flatMap(name=>metadata.model_options[name].dependencies))];pools.ensemble.sizes=[...new Set(voting.map(name=>metadata.model_options[name].dependencies.length))];}
        if(cascade.length){pools.cascade.enabled=true;pools.cascade.first=[...new Set(cascade.map(name=>metadata.model_options[name].dependencies[0]))];pools.cascade.second=[...new Set(cascade.map(name=>metadata.model_options[name].dependencies[1]))];}}
      if(request.parameter_sweep)sweepUI.fill(request.parameter_sweep);
      fillCandidatePools(pools);updateModelSelection();
      if(request.source)$(request.mode!=="full"?"fast-source":"source").value=request.source;fillModelSettings(request.comparison_profile==="quick"?metadata.model_quick_defaults:metadata.model_defaults);for(const [key,value] of Object.entries(request.settings)){if($(key))$(key).value=value;else if(modelInput("lightgbm_base",key))modelInput("lightgbm_base",key).value=value;}fillModelSettings(record.resolved_model_settings||request.model_settings);$("settings-custom").checked=true;
      $("run-ablation").checked=record.resolved_run_ablation??request.run_ablation??(["full","compare"].includes(request.mode)&&request.comparison_profile!=="quick"&&metadata.ablation_default===true);
      if(request.preprocessing){preprocessingConfig=portablePreprocessing(request.preprocessing);$("method").value=request.preprocessing.method;$("encoding").value=request.preprocessing.csv.encoding;$("delimiter").value=request.preprocessing.csv.delimiter==="\t"?"tab":request.preprocessing.csv.delimiter;$("lowercase").checked=request.preprocessing.method_options.lowercase;$("reactions").checked=request.preprocessing.method_options.remove_reactions;
        for(const input of $("mapping").querySelectorAll("input"))input.value=request.preprocessing.csv.column_map[input.dataset.column]||input.dataset.column;}
      if(request.mode==="full"){embeddingChoice=request.embedding_choice?{...request.embedding_choice}:null;updateEmbedding();}
      $("device").value=request.device;$("comparison-profile").value=request.comparison_profile||"quick";$("experiment-name").value=record.name+" · 변경";updateMode();await refreshSourceInfo();notice("선택한 조건을 가져왔습니다. 한 가지 설정을 바꾸고 새 실험을 시작하세요.");jumpTo("experiment-settings");});
    if(source()?.kind==="raw")await loadPreprocessing();
    updateMode();
    await history();const recent=records.find(record=>record.status==="completed"&&(record.architecture_results?.length||record.sweep_points));if(recent)await watch(recent.id);
    notice(workerIssue()||"학습 실행기가 준비됐습니다. 모델을 체크하고 학습을 시작하세요.");
    refreshTimer=setInterval(()=>{refreshStatus().then(history).catch(showError);},10000);
  }
  initialize().catch(showError);
})();
