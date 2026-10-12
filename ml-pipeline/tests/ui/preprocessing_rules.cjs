// 실제 규칙 폼 JS의 설정 생성·복원·오류 검사를 실행한다. 외부 브라우저 설치는 필요 없다.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
class Element {
 constructor(){this.children=[];this.value='';this.checked=false;this.disabled=false;this.dataset={};}
 append(...nodes){this.children.push(...nodes);}
}
class Root {
 constructor(){this.nodes={};this.inputs=[];}
 set innerHTML(html){for(const match of html.matchAll(/data-rule="([^"]+)"/g))this.nodes[match[1]]=new Element();}
 querySelector(selector){return this.nodes[selector.match(/data-rule="([^"]+)"/)[1]];}
 querySelectorAll(selector){const key=selector.match(/data-choice="([^"]+)"/)[1];return this.nodes[key==='entities'?'entities':'dedup_columns'].children.map(label=>label.children[0]);}
}
const context={window:{},document:{createElement:()=>new Element(),createTextNode:text=>({textContent:text})}};
vm.createContext(context);vm.runInContext(fs.readFileSync(path.join(__dirname,'../../src/ml_pipeline/resources/editor/preprocessing-rules.js'),'utf8'),context);
const form=new context.window.PreprocessingRules(new Root());
form.fill({});let settings=JSON.parse(JSON.stringify(form.read('mldata')));
assert.equal(settings.rules.pairing.questions,'concat');assert.equal(settings.method_options.template_entities.length,9);
assert.equal(settings.method_options.remove_punctuation,true);
form.node('questions').value='last';form.node('answers').value='first';form.node('remove_punctuation').checked=false;
form.node('template_numbers').checked=false;for(const input of form.choices('entities'))input.checked=input.value==='상품명';
form.node('intent_merge').value='배송_요청 → 배송_질문\n환불_요청 → 환불_질문';
settings=JSON.parse(JSON.stringify(form.read('mldata')));
assert.equal(settings.rules.pairing.questions,'last');assert.equal(settings.rules.pairing.answers,'first');
assert.deepEqual(settings.method_options.template_entities,['상품명']);assert.equal(settings.rules.intent_merge['배송_요청'],'배송_질문');
form.fill({method:'mldata',...settings});assert.deepEqual(JSON.parse(JSON.stringify(form.read('mldata'))),settings);
form.node('intent_merge').value='배송 → 질문\n배송 → 답';assert.throws(()=>form.read('mldata'),/중복/);
form.node('intent_merge').value='배송';assert.throws(()=>form.read('mldata'),/한 줄/);
form.node('intent_merge').value='';for(const input of form.choices('dedup_columns'))input.checked=false;
assert.throws(()=>form.read('mldata'),/하나 이상/);
form.fill({method:'minimal'});assert.equal(form.node('remove_punctuation').disabled,true);
assert.deepEqual(JSON.parse(JSON.stringify(form.read('minimal').method_options)),{});
assert.equal(form.node('intent_merge').disabled,false);form.node('intent_merge').value='배송 → 배송_질문';assert.equal(form.read('minimal').rules.intent_merge['배송'],'배송_질문');
form.fill({method:'mldata'});form.node('merge_intents').checked=false;form.node('merge_intents').onchange();assert(form.node('intent_merge').disabled);
form.node('intent_merge').value='잘못된 표';assert.deepEqual(JSON.parse(JSON.stringify(form.read('mldata').rules.intent_merge)),{});
form.node('dedup_enabled').checked=false;form.node('dedup_enabled').onchange();for(const input of form.choices('dedup_columns')){assert(input.disabled);input.checked=false;}
assert.equal(form.read('mldata').rules.dedup.enabled,false);
console.log('PASS: rules controls serialize, restore, guard invalid maps and dedup keys');
