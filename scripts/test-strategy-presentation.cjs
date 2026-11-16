const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const path=require('node:path');
const html=fs.readFileSync(path.join(__dirname,'../projects/estudo-de-mercado/panel/bundle.html'),'utf8');
const scripts=[...html.matchAll(/<script(?:\s[^>]*)?>([\s\S]*?)<\/script>/g)].map(x=>x[1]);
for(const script of scripts)new vm.Script(script);
function extract(name){const start=html.indexOf('function '+name+'(');assert(start>=0);return html.slice(start,html.indexOf('\nfunction ',start+10));}
const elements={};const el=id=>elements[id]??=( {textContent:id==='#market'?'Sem referência suficiente':'',innerHTML:'',classList:{toggle(){},remove(){}},before(){}} );
const context=vm.createContext({$,Date,Number,Set,money:x=>'R$ '+x,
 esc:x=>String(x??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;'),
 safeLink:x=>x,date:x=>x,referenceNote:()=>'',apiReferenceCurrent:()=>true});
function $(id){return el(id);}
vm.runInContext(extract('offerGroup')+'\n'+extract('currentApiOffers')+'\n'+extract('marketInfo')+'\n'+extract('strategicAssessmentHTML')+'\n'+extract('renderApiReferences'),context);
assert.equal(vm.runInContext('marketInfo({result:{study_economics:{market_range:{min:1,max:2,distinct_sellers:2}}}})',context),null);
context.item={team_study:{schema:'team-study/v2',market:{corroborated:true,min:1,max:2,distinct_sellers:2}},team_study_alignment:{stale:false}};
assert.equal(vm.runInContext('marketInfo(item)',context),null);
context.item.team_study.schema='team-study/v3';assert.equal(vm.runInContext('marketInfo(item).min',context),1);
context.item.team_study_alignment.stale=true;assert.equal(vm.runInContext('marketInfo(item)',context),null);
context.item={api_market_reference:{observed_at:new Date().toISOString(),offers:[{price:9,seller_id:'one',title:'Outro produto',identity_match:'similar',differences:['Outra marca'],url:'https://example.com'}]}};
vm.runInContext('renderApiReferences(item)',context);
assert.equal(el('#market').textContent,'Sem referência suficiente');
assert.match(el('#api-references').innerHTML,/similar/i);
assert.match(el('#api-references').innerHTML,/Outra marca/);
context.assessment={summary:'<script>teste</script>',facts:['Comprovado'],inferences:['Hipótese'],missing_data:['Frete'],opportunities:[{kind:'margin',hypothesis:'Testar maior margem',next_test:'Conferir procura',evidence:['Busca limitada'],risks:['Demanda não comprovada']}]};
const rendered=vm.runInContext('strategicAssessmentHTML(assessment)',context);
assert.match(rendered,/&lt;script&gt;/);assert.doesNotMatch(rendered,/<script>/);
assert.match(rendered,/hipótese a validar/);assert.match(rendered,/Próximo teste/);
console.log('Apresentação: sintaxe válida; legado e catálogo não substituem mercado auditado; hipóteses e escape conferidos.');
