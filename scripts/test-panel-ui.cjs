// Isolated JavaScript checks. No browser, network, ERP or persisted state.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const html = fs.readFileSync(path.join(__dirname, '../projects/estudo-de-mercado/panel/bundle.html'), 'utf8');
const olistUi = fs.readFileSync(path.join(__dirname, '../projects/estudo-de-mercado/panel/olist_ui.js'), 'utf8');
assert.ok(olistUi.includes('Aprovar estratégia e estrutura escolhidas'));
assert.ok(olistUi.includes('2ª aprovação · Confirmar e gravar este plano'));
assert.ok(olistUi.includes('Atualizar o custo da Olist com o custo deste estudo'));
assert.ok(olistUi.includes('Link de referência desta variação'));
assert.ok(olistUi.includes('Sugerir título claro'));
assert.ok(olistUi.includes('/api/olist/title-suggestion'));
assert.ok(olistUi.includes('EAN/GTIN confirmado'));
assert.ok(!olistUi.includes('op-description'));
assert.ok(olistUi.indexOf('Aprovar estratégia e estrutura escolhidas') < olistUi.indexOf('Preparar plano para revisão'));
const source = html.match(/<script>([\s\S]*?)<\/script>/)[1];
const node = () => ({style:{},classList:{add(){},remove(){},toggle(){}},addEventListener(){},value:'',innerHTML:'',textContent:''});
const nodes = new Map();
const context = vm.createContext({
  document:{querySelector(s){if(!nodes.has(s))nodes.set(s,node());return nodes.get(s);},querySelectorAll(){return [];},addEventListener(){}},
  fetch:()=>new Promise(()=>{}), setInterval(){}, setTimeout(){}, clearTimeout(){}, console,
  URL, Intl, Date, Map, Set, navigator:{}, window:{addEventListener(){}}, confirm:()=>false,
});
vm.runInContext(source, context);
const parse = text => JSON.parse(vm.runInContext(`JSON.stringify(parseBatch(${JSON.stringify(text)}))`, context));
const rows = parse('Minipa ET-3200; R$ 1.234,56; 01; 1; Clássico\nKit 2 TX Max; 42,50; 02; 2; Premium');
assert.equal(rows[0].input.cost,1234.56);
assert.equal(rows[1].input.cost,42.50);
assert.equal(rows[1].input.units_per_pack,2);
assert.equal(rows[1].channel,'ML_PREMIUM');
assert.equal(parse('Produto\t10.75\tSKU\t1\tClássico')[0].input.cost,10.75);
assert.throws(()=>parse('Produto; 1.23,45; SKU'));
assert.throws(()=>parse('Produto; Infinity; SKU'));
assert.throws(()=>parse('Produto; 10; SKU; 1,5'));
assert.throws(()=>parse(Array.from({length:101},()=> 'Produto;10').join('\n')));
const fixture = {id:'fixture',input:{},team_study_alignment:{stale:false},team_study:{id:'fixture-report',
  observed_at:'2026-11-03T09:00:00-03:00',recommendation:{action:'test_price',headline:'Preço para teste',suggested_price:100,explanation:'Fixture isolada'},
  assumptions:{source:'Teste temporário'},market:{corroborated:false},offers:[],limitations:['Fonte ainda limitada'],debate:[],
  team:[{role:'precificacao_mercado',finding:'Referência conferida'},{role:'precificacao_margens',finding:'Meta conferida'},{role:'precificacao_estrategista',finding:'Preço de teste'}],
  finance:{shipping_mode:'table_per_price',shipping:null,expense_total_pct:30,desired_margin_pct:5,target_margin_price:80,break_even_price:70,
    scenarios:[{label:'Candidato',price:100,shipping:25,contribution_amount:15,contribution_margin_pct:15,max_purchase_cost_for_desired_margin:40}]},
}};
vm.runInContext(`renderTeam(${JSON.stringify(fixture)})`,context);
assert.match(nodes.get('#team-study').innerHTML,/Frete da tabela recalculado/);
assert.doesNotMatch(nodes.get('#team-study').innerHTML,/Frete declarado:/);
assert.match(nodes.get('#team-study').innerHTML,/Pesquisa de mercado/);
assert.match(nodes.get('#team-study').innerHTML,/<summary>Limitações e verificações da pesquisa<\/summary>/);
console.log('UI: moeda brasileira, TAB, canais, kits e entradas inválidas conferidos sem persistência.');

const subsidized=vm.runInContext('subsidyMath(500,40,200,0,0)',context);
assert.equal(subsidized.customer,500);assert.equal(Math.round(subsidized.listPrice*100)/100,833.33);assert.equal(subsidized.receipt,500);assert.equal(subsidized.gain,300);
assert.equal(vm.runInContext('subsidyMath(500,60,200,0,0).gain',context),300);
assert.equal(vm.runInContext('subsidyMath(500,40,200,30,20).gain',context),130);
assert.equal(vm.runInContext('subsidyMath(500,40,200,30,null).bounded',context),true);
assert.equal(vm.runInContext('subsidyMath(350,30,200,0,0).listPrice',context),500);
console.log('Preço cheio recomposto pelo desconto; ganho calculado no preço final recebido.');

const referenceItem={revision:4,api_market_reference:{item_revision:3},history:[{type:'edit',from_revision:3,to_revision:4,changed:['weight_kg','pricing','cost'],evidence_invalidated:false}]};
assert.equal(vm.runInContext('apiReferenceCurrent('+JSON.stringify(referenceItem)+')',context),true);
referenceItem.history[0].evidence_invalidated=true;
assert.equal(vm.runInContext('apiReferenceCurrent('+JSON.stringify(referenceItem)+')',context),false);
referenceItem.history=[];
assert.equal(vm.runInContext('apiReferenceCurrent('+JSON.stringify(referenceItem)+')',context),false);
console.log('Referências preservadas após ajuste financeiro/logístico; identidade alterada ou histórico incompleto exige conferência.');

assert.equal(vm.runInContext('grossList(341,40)',context),568.33);assert.equal(vm.runInContext('grossList(350,30)',context),500);
console.log('Cartões e prévia: final341, desconto40%, lista568.33; ganho usa final.');
