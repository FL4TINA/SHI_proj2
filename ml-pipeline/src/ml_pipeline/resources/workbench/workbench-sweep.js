// 변화 범위 입력과 실제 결과 그래프. 사용자 문구는 HTML로 실행하지 않는다.
(() => {
  "use strict";
  const $=id=>document.getElementById(id),labels={candidate_ap:"AP · 후보",candidate_roc_auc:"ROC-AUC · 후보",precision:"정밀도 · 승인 후보",hit_rate:"재사용 비율 · 전체 val",candidate_accuracy:"Accuracy · 후보",candidate_f1:"F1 · 후보",fit_seconds:"학습 시간(초)",effective_rounds:"실제 사용 나무/회차"};
  window.ParameterSweepForm=class {
    constructor(metadata,onchange){
      this.metadata=metadata;this.onchange=onchange;this.rows={};
      for(const [name,fields] of Object.entries(metadata.sweep_fields||{})){
        const card=document.createElement("div");card.className="sweep-model";const title=document.createElement("label"),check=document.createElement("input"),caption=document.createElement("strong");check.type="checkbox";caption.textContent=metadata.model_fields[name].label;title.append(check,caption);card.append(title);
        const row={check};
        for(const [key,label] of [["parameter","바꿀 항목"],["start","시작값"],["stop","끝값"],["step","간격"]]){
          const holder=document.createElement("label"),input=document.createElement(key==="parameter"?"select":"input");holder.textContent=label;
          if(key==="parameter")for(const [value,info] of Object.entries(fields)){const option=document.createElement("option");option.value=value;option.textContent=info.label;input.append(option);}
          else{input.type="number";input.step="any";}
          row[key]=input;holder.append(input);card.append(holder);input.oninput=input.onchange=()=>{this.update();this.onchange();};
        }
        check.onchange=()=>{this.update();this.onchange();};this.rows[name]=row;$("sweep-models").append(card);
      }
      for(const id of ["sweep-early","sweep-threshold-mode","sweep-fixed-threshold"])$(id).onchange=()=>{this.update();this.onchange();};
      this.fill(metadata.sweep_defaults);
    }
    names(){return Object.entries(this.rows).filter(([,row])=>row.check.checked).map(([name])=>name);}
    parameter(name){return this.rows[name]?.parameter.value;}
    fill(config={}){
      for(const [name,row] of Object.entries(this.rows)){
        const value=config.models?.[name];row.check.checked=Boolean(value);
        const key=value?.parameter||(name==="logistic"?"C":name==="catboost"?"iterations":"n_estimators");row.parameter.value=key;
        for(const part of ["start","stop","step"])row[part].value=value?.[part]??(key==="C"?{start:.1,stop:1,step:.1}[part]:{start:10,stop:100,step:10}[part]);
      }
      $("sweep-early").checked=config.early_stopping===true;$("sweep-threshold-mode").value=config.threshold_mode||"fixed";$("sweep-fixed-threshold").value=config.fixed_threshold??.5;this.update();
    }
    read(){
      const models={};let total=0;
      for(const name of this.names()){
        const row=this.rows[name],parameter=row.parameter.value,info=this.metadata.sweep_fields[name][parameter];
        const [start,stop,step]=["start","stop","step"].map(key=>{if(!String(row[key].value).trim())throw Error("시작값·끝값·간격을 입력하세요.");return Number(row[key].value);});
        if(!info||![start,stop,step].every(Number.isFinite)||start>stop||step<=0||start<info.min||stop>info.max)throw Error(this.metadata.model_fields[name].label+"의 변화 범위를 확인하세요.");
        if(info.integer&&![start,stop,step].every(Number.isInteger))throw Error("나무 개수·깊이는 정수로 입력하세요.");
        const distance=(stop-start)/step;if(Math.abs(distance-Math.round(distance))>1e-7)throw Error("간격이 끝값까지 정확히 나누어지도록 입력하세요.");
        const count=Math.round(distance)+1;if(count>500)throw Error("모델 하나는 최대 500개 값을 시험합니다.");total+=count;models[name]={parameter,start,stop,step};
      }
      if(!total)throw Error("변화 비교할 모델을 하나 이상 체크하세요.");if(total>2000)throw Error("전체 학습은 최대 2,000회입니다.");
      const threshold_mode=$("sweep-threshold-mode").value,result={models,early_stopping:$("sweep-early").checked,threshold_mode};
      if(threshold_mode==="fixed"){
        const fixed_threshold=Number($("sweep-fixed-threshold").value);if(!$("sweep-fixed-threshold").value.trim()||!Number.isFinite(fixed_threshold)||fixed_threshold<0||fixed_threshold>1)throw Error("고정 채택선은 0~1 숫자입니다.");
        result.fixed_threshold=fixed_threshold;
      }
      return result;
    }
    valid(){try{this.read();return true;}catch{return false;}}
    update(){
      for(const row of Object.values(this.rows))for(const key of ["parameter","start","stop","step"])row[key].disabled=!row.check.checked;
      $("sweep-fixed-threshold").disabled=$("sweep-threshold-mode").value!=="fixed";
      try{const config=this.read(),count=Object.values(config.models).reduce((sum,row)=>sum+Math.round((row.stop-row.start)/row.step)+1,0);$("sweep-plan").textContent=`${Object.keys(config.models).length}개 모델 · 총 ${count}회 학습 · 모든 값을 순서대로 시험 · 검증(val)만 평가`;}
      catch(error){$("sweep-plan").textContent=error.message;}
    }
  };
  let activeRecord=null;
  function svg(tag,attributes={},text=""){
    const node=document.createElementNS("http://www.w3.org/2000/svg",tag);for(const [key,value] of Object.entries(attributes))node.setAttribute(key,String(value));if(text)node.textContent=text;return node;
  }
  function render(){
    if(!activeRecord)return;const results=activeRecord.sweep_results||[],metric=$("sweep-metric").value;
    $("sweep-charts").replaceChildren();$("sweep-result-rows").replaceChildren();
    const colors=["#bda4ff","#64d6c8","#ffba77","#78b9ff","#fb90b3","#bdd57a"],names=[...new Set(results.map(row=>row.model))];
    for(const group of [...new Set(results.map(row=>row.plot_group))]){
      const rows=results.filter(row=>row.plot_group===group),card=document.createElement("div"),title=document.createElement("h3");card.className="sweep-chart";title.textContent=(group==="n_estimators"?"나무 개수 / 최대 부스팅 회차":group)+" → "+labels[metric];card.append(title);
      const width=760,height=310,left=70,right=25,top=20,bottom=52;
      const values=rows.map(row=>row.value),xmin=Math.min(...values),xmax=Math.max(...values);
      const numeric=rows.map(row=>row[metric]).filter(value=>typeof value==="number"&&Number.isFinite(value));const ymax=["fit_seconds","effective_rounds"].includes(metric)?Math.max(1,...numeric)*1.08:1;
      const x=value=>left+(xmax===xmin ? .5 :(value-xmin)/(xmax-xmin))*(width-left-right),y=value=>height-bottom-value/ymax*(height-top-bottom);
      const graph=svg("svg",{viewBox:`0 0 ${width} ${height}`,role:"img","aria-label":title.textContent});
      for(let i=0;i<=5;i++){const value=ymax*i/5;graph.append(svg("line",{x1:left,x2:width-right,y1:y(value),y2:y(value),stroke:"#374157"}),svg("text",{x:left-8,y:y(value)+4,"text-anchor":"end",fill:"#b4c0d4","font-size":11},value.toFixed(2)));const xv=xmin+(xmax-xmin)*i/5;graph.append(svg("text",{x:x(xv),y:height-bottom+22,"text-anchor":"middle",fill:"#b4c0d4","font-size":11},Number(xv.toPrecision(4)).toString()));}
      graph.append(svg("text",{x:width/2,y:height-8,"text-anchor":"middle",fill:"#d2ddf0","font-size":12},group==="n_estimators"?"n_estimators / iterations":group));
      const legend=document.createElement("div");legend.className="sweep-legend";
      for(const name of names){
        const points=rows.filter(row=>row.model===name).sort((a,b)=>a.value-b.value);if(!points.length)continue;
        const color=colors[names.indexOf(name)%colors.length],layer=svg("g");let path="",move=true;
        for(const row of points){const value=row[metric];if(typeof value!=="number"||!Number.isFinite(value)){move=true;continue;}path+=(move?"M":"L")+x(row.value)+","+y(value)+" ";move=false;const circle=svg("circle",{cx:x(row.value),cy:y(value),r:4,fill:color,tabindex:0});circle.append(svg("title",{},`${name} · ${row.parameter}=${row.value} · ${labels[metric]}=${value} · 채택선=${row.threshold??"승인 없음"} · 실제 회차=${row.effective_rounds}`));layer.append(circle);}
        layer.append(svg("path",{d:path,fill:"none",stroke:color,"stroke-width":2}));graph.append(layer);
        const button=document.createElement("button");button.type="button";button.className="secondary";button.style.color=color;button.textContent=name+" · "+points[0].parameter;button.setAttribute("aria-pressed","true");let visible=true;button.onclick=()=>{visible=!visible;layer.style.display=visible?"":"none";button.setAttribute("aria-pressed",String(visible));};legend.append(button);
      }
      card.append(graph,legend);$("sweep-charts").append(card);
    }
    for(const row of results){const tr=document.createElement("tr");for(const key of ["model","parameter","value","candidate_ap","candidate_roc_auc","precision","hit_rate","fit_seconds","fitted_rounds","effective_rounds","threshold"]){const td=document.createElement("td"),value=row[key];td.textContent=value==null?"—":typeof value==="number"?(Number.isInteger(value)?value.toString():value.toFixed(4)):String(value);tr.append(td);}$("sweep-result-rows").append(tr);}
  }
  window.drawParameterSweep=record=>{
    activeRecord=record;const rows=record.sweep_results||[];$("sweep-results-panel").hidden=!rows.length;if(!rows.length)return;
    const summary=record.sweep_summary||{};$("sweep-result-info").textContent=`${record.name} · ${rows.length}회 · val ${summary.validation_queries??"—"}문의 · 조기 종료 ${summary.config?.early_stopping?"켜짐":"꺼짐"} · 채택선 ${summary.config?.threshold_mode==="val_target"?"값마다 val 목표로 선택":"고정"}`;
    $("sweep-download").hidden=record.status!=="completed";$("sweep-download").href="/editor/api/workbench/jobs/"+encodeURIComponent(record.id)+"/sweep.csv";
    $("sweep-metric").onchange=render;render();
  };
})();
