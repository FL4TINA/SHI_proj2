// 규칙 입력은 설정만 만든다. 같은 Python 규칙을 미리보기와 전체 실행이 사용한다.
(() => {
  "use strict";
  window.PreprocessingRules = class {
    constructor(root) {
      this.root=root;
      // 고정된 화면 구조만 HTML로 만들고 사용자의 이름·값은 value/textContent로 넣는다.
      root.innerHTML=`<div class="rule-grid">
      <fieldset><legend>① 질문·답변 짝짓기</legend>
        <label>연속 질문<select data-rule="questions"><option value="concat">모두 합치기</option><option value="first">첫 문장만</option><option value="last">마지막 문장만</option></select></label>
        <label>연속 답변<select data-rule="answers"><option value="concat">모두 합치기</option><option value="first">첫 문장만</option><option value="last">마지막 문장만</option></select></label>
        <label><input data-rule="recover_speakers" type="checkbox" checked> 단일 QA의 잘못된 답변 화자 복구</label>
        <p class="hint">같은 상담·QA번호 안에서만 연결합니다. 답 없는 질문, 잘못된 순서·화자는 항상 제외합니다.</p>
      </fieldset>
      <fieldset><legend>② 비교용 문장 정리 · norm</legend>
        <label><input data-rule="remove_punctuation" type="checkbox" checked> 문장부호 제거</label>
        <label><input data-rule="remove_spaces" type="checkbox" checked> 공백 제거</label>
        <p class="hint">소문자·웃음 표현은 위에서 고릅니다. 질문 원문 text는 유지하며 BGE는 text를 임베딩합니다. 이 세부 옵션은 MLData 방식에 적용됩니다.</p>
      </fieldset>
      <fieldset><legend>③ 답변 틀 · reply_tmpl</legend><div data-rule="entities" class="entity-options"></div>
        <label><input data-rule="template_numbers" type="checkbox" checked> 남은 숫자 → {숫자}</label>
        <label><input data-rule="template_anonymous" type="checkbox" checked> 비식별화 표식 → 자리표시자</label>
        <p class="hint">원문 reply는 유지됩니다. 가격을 그대로 남기려면 가격과 숫자 치환을 모두 끄세요. MLData 방식에 적용됩니다.</p>
      </fieldset>
      <fieldset><legend>④ 중복 처리</legend><label><input data-rule="dedup_enabled" type="checkbox" checked> 중복 제거</label>
        <div data-rule="dedup_columns" class="entity-options"></div>
        <p class="hint">선택한 컬럼이 전부 같으면 하나만 남깁니다. 질문만 기준으로 고르면 다른 답도 줄어들 수 있습니다. 중복 제거를 꺼도 학습·검증 양쪽에 있는 같은 카테고리·질문·답변은 검증에서 제외합니다.</p>
      </fieldset>
      <fieldset class="intent-rules"><legend>⑤ 의도 통합</legend>
        <label><input data-rule="merge_intents" type="checkbox" checked> 기본 의도 통합표 적용 · MLData 방식</label>
        <label>추가 통합표 · 원래 이름 → 통합 이름<textarea data-rule="intent_merge" rows="5" placeholder="배송_지역_요청 → 배송_지역_질문"></textarea></label>
        <p class="hint">한 줄에 하나씩 입력하세요. 같은 원래 이름이 중복되면 오류로 알려 줍니다. 통합을 끄면 MLData 방식은 원래 의도를 유지합니다.</p>
      </fieldset></div>`;
      for(const [key,values] of Object.entries({entities:["가격","수량","크기","장소","조직","사람","시간","날짜","상품명"],dedup_columns:["category","text","reply","intent"]})){
        for(const name of values){const label=document.createElement("label"),input=document.createElement("input");input.type="checkbox";input.value=name;input.dataset.choice=key;input.checked=key==="entities"||name!=="intent";label.append(input,document.createTextNode(({category:"카테고리",text:"질문",reply:"답변",intent:"의도"})[name]||name));this.node(key).append(label);}
      }
    }
    node(key){return this.root.querySelector('[data-rule="'+key+'"]');}
    choices(key){return Array.from(this.root.querySelectorAll('[data-choice="'+key+'"]'));}
    fill(config={}){
      const options=config.method_options||{},rules=config.rules||{},pair=rules.pairing||{},dedup=rules.dedup||{};
      this.node("questions").value=pair.questions||"concat";this.node("answers").value=pair.answers||"concat";
      this.node("recover_speakers").checked=pair.recover_speakers!==false;this.node("dedup_enabled").checked=dedup.enabled!==false;
      for(const key of ["remove_punctuation","remove_spaces","template_numbers","template_anonymous","merge_intents"])this.node(key).checked=options[key]!==false;
      for(const input of this.choices("entities"))input.checked=!options.template_entities||options.template_entities.includes(input.value);
      for(const input of this.choices("dedup_columns"))input.checked=(dedup.columns||["category","text","reply"]).includes(input.value);
      this.node("intent_merge").value=Object.entries(rules.intent_merge||{}).map(([a,b])=>a+" → "+b).join("\n");
      this.setMethod(config.method||"mldata");
    }
    setMethod(method){
      const disabled=method!=="mldata";
      for(const key of ["remove_punctuation","remove_spaces","template_numbers","template_anonymous","merge_intents"])this.node(key).disabled=disabled;
      for(const input of this.choices("entities"))input.disabled=disabled;
      this.node("intent_merge").disabled=!disabled&&!this.node("merge_intents").checked;
      this.node("merge_intents").onchange=()=>{this.node("intent_merge").disabled=!disabled&&!this.node("merge_intents").checked;};
      for(const input of this.choices("dedup_columns"))input.disabled=!this.node("dedup_enabled").checked;
      this.node("dedup_enabled").onchange=()=>{for(const input of this.choices("dedup_columns"))input.disabled=!this.node("dedup_enabled").checked;};
    }
    read(method){
      const mapping=Object.create(null);
      for(const line of (method!=="mldata"||this.node("merge_intents").checked?this.node("intent_merge").value:"").split(/\r?\n/).filter(x=>x.trim())){
        const parts=line.split("→").map(x=>x.trim());
        if(parts.length!==2||!parts[0]||!parts[1]||Object.hasOwn(mapping,parts[0]))throw new Error("의도 통합표는 한 줄에 원래 이름 → 통합 이름 하나씩, 중복 없이 입력하세요.");
        mapping[parts[0]]=parts[1];
      }
      const options={};if(method==="mldata"){
        for(const key of ["remove_punctuation","remove_spaces","template_numbers","template_anonymous","merge_intents"])options[key]=this.node(key).checked;
        options.template_entities=this.choices("entities").filter(x=>x.checked).map(x=>x.value);
      }
      const columns=this.node("dedup_enabled").checked?this.choices("dedup_columns").filter(x=>x.checked).map(x=>x.value):["category","text","reply"];
      if(!columns.length)throw new Error("중복 기준을 하나 이상 고르세요.");
      return {method_options:options,rules:{pairing:{questions:this.node("questions").value,answers:this.node("answers").value,recover_speakers:this.node("recover_speakers").checked},dedup:{enabled:this.node("dedup_enabled").checked,columns},intent_merge:mapping}};
    }
  };
})();
