'use strict';
const $=id=>document.getElementById(id);
const roleNames={'demanda-controle':'Demanda e controle','produtor':'Produtor','revisor-auditor':'Revisor e auditor','gestor':'Gestor','fila':'Controle da fila'};
const statusNames={waiting:'Em espera',eligible:'Elegível',processing:'Em produção',done:'Concluído',blocked:'Bloqueado',needs_reference:'Precisa de referência',waiting_images:'Aguardando imagens',needs_reconciliation:'Conciliação necessária',cancelled:'Cancelado',historical_done:'Histórico conferido',pending:'Aguardando execução',resolving:'Conferindo SKU',queued:'Incluída na fila',rejected:'Não incluída',needs_information:'Precisa de informação'};
const kindNames={setup_completed:'Configuração registrada',scan_started:'Consulta iniciada',scan_completed:'Consulta concluída',started:'Trabalho iniciado',progress:'Trabalho em andamento',completed:'Etapa concluída',job_completed:'Cadastro concluído',sku_completed:'SKU concluído',verified:'Conferência concluída',blocked:'Pendência registrada',image_generated:'Imagem gerada',images_generated:'Imagens geradas',claimed:'Trabalho reservado',observed:'Marcação observada',created:'Entrada criada',removed:'Marcação retirada',released:'Trabalho devolvido à fila',lease_expired:'Posse expirada: precisa conciliar',finished_done:'Cadastro concluído',finished_blocked:'Bloqueio registrado',finished_waiting_images:'Aguardando geração de imagens',finished_needs_reference:'Referência necessária',finished_cancelled:'Trabalho cancelado',finished_needs_reconciliation:'Conciliação necessária'};
Object.assign(kindNames,{scan_complete:'Consulta concluída',manual_task_queued:'Solicitação incluída na fila',job_claimed:'Trabalho reservado',job_cancelled:'Produção cancelada',snapshot_ready:'Estado atual coletado',write_started:'Gravação na Olist iniciada',needs_reconciliation:'Conciliação necessária',job_done:'Cadastro salvo e conferido',images_ready:'Galeria pronta para revisão',production_complete:'Produção concluída',review_complete:'Revisão concluída',audit_approved:'Auditoria aprovada',phase_started:'Etapa iniciada',phase_completed:'Etapa concluída'});
const roleDetails={'demanda-controle':{symbol:'⌕',permission:'API em leitura · organiza a fila'},produtor:{symbol:'✦',permission:'Imagens e plano · sem publicar'},'revisor-auditor':{symbol:'✓',permission:'Parecer independente · sem publicar'},gestor:{symbol:'◫',permission:'Coordenação · único escritor na Olist'}};
let state=null,view='overview',table='queue',busy=false,debounce=null,lastDetail=null;
const e=(tag,cls,text)=>{const node=document.createElement(tag);if(cls)node.className=cls;if(text!==undefined)node.textContent=String(text);return node;};
const num=value=>Number(value||0).toLocaleString('pt-BR');
const date=value=>{if(!value)return 'Sem horário registrado';const d=new Date(Number(value)*1000);return Number.isNaN(d.valueOf())?'Sem horário registrado':new Intl.DateTimeFormat('pt-BR',{dateStyle:'short',timeStyle:'short',timeZone:'America/Sao_Paulo'}).format(d);};
const relative=value=>{if(!value)return 'Sem registro';const age=Math.max(0,Math.floor(Date.now()/1000-Number(value)));if(age<60)return 'agora';if(age<3600)return `há ${Math.floor(age/60)} min`;if(age<86400)return `há ${Math.floor(age/3600)} h`;return date(value);};
function badge(status,label){const kind=['done','historical_done'].includes(status)?'done':['blocked','needs_reference','waiting_images','needs_reconciliation','rejected','needs_information'].includes(status)?'blocked':status;return e('span','badge '+kind,label||statusNames[status]||status);}
function clear(node){node.replaceChildren();return node;}
function toast(message){$('toast').textContent=message;$('toast').hidden=false;setTimeout(()=>$('toast').hidden=true,6500);}
function switchView(next){view=next;$('olistPreviewPanel').hidden=next!=='overview';$('runSummary').hidden=next!=='overview';for(const name of ['overview','queue','activity','criteria'])$(name+'View').hidden=name!==view;document.querySelectorAll('.nav-item').forEach(b=>b.classList.toggle('selected',b.dataset.view===view));const titles={overview:['Produção de catálogo','Acompanhe o que foi feito, o que está acontecendo e o que vem a seguir.'],queue:['Fila de produção','Uma fila persistente, sem perder o que já foi produzido ou conferido.'],activity:['Linha do tempo','Ações realmente registradas pelos agentes e pelo controle da fila.'],criteria:['Critérios de qualidade','As regras usadas para aprovar dados, imagens e liberação do cadastro.']};$('pageTitle').textContent=titles[view][0];$('pageSubtitle').textContent=titles[view][1];load();}
function switchTable(next){table=next;document.querySelectorAll('[data-table]').forEach(b=>{const active=b.dataset.table===next;b.classList.toggle('active',active);b.setAttribute('aria-selected',String(active));});renderTable();}
function filterParams(){const p=new URLSearchParams();if(view==='queue'){if($('searchInput').value.trim())p.set('q',$('searchInput').value.trim());if($('statusFilter').value)p.set('status',$('statusFilter').value);if($('dateFilter').value)p.set('date',$('dateFilter').value);}if(view==='activity'&&$('roleFilter').value)p.set('role',$('roleFilter').value);return p;}
async function load(){if(busy)return;busy=true;try{const r=await fetch('/api/state?'+filterParams(),{cache:'no-store'});if(!r.ok)throw Error('Não foi possível ler o controle local.');state=await r.json();$('connectionStatus').className='connection online';$('connectionStatus').lastChild.textContent='Estado local ao vivo';$('loadError').hidden=true;render();}catch(error){$('connectionStatus').className='connection offline';$('connectionStatus').lastChild.textContent='Sem atualização';$('loadError').hidden=false;$('loadError').textContent='O painel não conseguiu atualizar o estado local. Os últimos dados exibidos podem estar desatualizados. '+error.message;}finally{busy=false;}}
function render(){if(!state)return;const c=state.counts;const manual=state.schedule.mode==='manual';const hours=items=>items.map(x=>x+'h').join(', ');$('scheduleTitle').textContent=manual?'Execução sob demanda':'Consultas às '+hours(state.schedule.discovery);$('scheduleDescription').textContent=manual?'Consulte a Olist, selecione os SKUs e autorize a produção':'Produção a partir das '+hours(state.schedule.production)+' · Brasília · espera mínima de '+state.schedule.delay_hours+(state.schedule.delay_hours===1?' hora':' horas');for(const [id,key] of [['metricWaiting','waiting'],['metricEligible','eligible'],['metricProcessing','processing'],['metricDone','done_unique'],['historySkuCount','historical_unique'],['historyImageCount','historical_images'],['navQueueCount','queued']])$(id).textContent=num(c[key]);$('historyPriceNote').textContent=c.historical_price_pending?`${num(c.historical_price_pending)} cadastro(s) no histórico com preço provisório de R$ 0,01. Isso não representa revisão comercial do preço.`:'';$('updatedAt').textContent='Estado local atualizado em '+date(state.now)+' · Brasília';renderRunSummary();renderAgents();renderNext();renderRecent();renderTable();renderTimeline();}
function renderHealth(){const health=state.operation_health;if(!health){$('readStatus').textContent='Servidor precisa ser atualizado';return;}const r=health.olist_read,a=health.automation;const conn=health.connection;if(state.schedule.mode==='manual'&&conn?.status!=='unknown'){const good=conn?.status==='verified';$('connectionStatus').className='connection '+(good?'online':'offline');$('connectionStatus').lastChild.textContent=good?'Olist verificada em '+date(conn.at):'Falha no teste da Olist';}const age=seconds=>seconds==null?'Sem registro':seconds<60?'menos de 1 min':seconds<3600?Math.floor(seconds/60)+' min':seconds<86400?Math.floor(seconds/3600)+' h':Math.floor(seconds/86400)+' dia(s)';$('readStatus').textContent=({success:'Leitura registrada',stale:'Consulta atrasada',failed:'Falha registrada',unknown:'Sem leitura comprovada'})[r.status];$('readStatus').className='badge '+(r.status==='success'?'done':['stale','failed'].includes(r.status)?'blocked':'waiting');$('lastOlistRead').textContent=r.last_success_at?date(r.last_success_at):'Nenhuma leitura concluída';$('lastOlistResult').textContent=r.last_success_at?'Há '+age(r.age_seconds)+' · '+(r.tag_count==null?'Quantidade não registrada':num(r.tag_count)+' produto(s) com “Descrição e foto”'):'Fila vazia não comprova consulta à Olist.';$('nextOlistRead').textContent=r.next_scheduled_at?date(r.next_scheduled_at):'Sob demanda';$('olistScheduleNote').textContent=r.schedule_note;$('dashboardProcess').textContent=health.dashboard_process.alive?'Painel local respondendo':'Sem confirmação';$('automationState').textContent='Atividade registrada. '+(a.last_event_at?'Última atividade há '+age(a.age_seconds)+'. ':'')+a.note+(state.manual_resume?.message?' Último pedido manual: '+state.manual_resume.message:'');const warnings=[];if(r.overdue)warnings.push('A consulta prevista para '+date(r.expected_after_success_at)+' ainda não tem conclusão registrada (tolerância de 15 min).');if(r.last_failure)warnings.push('Última falha registrada: '+date(r.last_failure.at)+' · '+r.last_failure.message);$('olistReadWarning').hidden=!warnings.length;$('olistReadWarning').textContent=warnings.join(' ');}
function renderAgents(){renderHealth();const box=clear($('agentCards'));for(const [index,r] of state.roles.entries()){const d=roleDetails[r.role];const card=e('article','agent-card');const top=e('div','agent-top');top.append(e('span','agent-symbol',d.symbol),e('span','agent-number',String(index+1).padStart(2,'0')));card.append(top,e('h3','',roleNames[r.role]),e('p','agent-permission',d.permission));const last=r.latest;let label='Sem execução registrada',cls='agent-status';if(last){if((['started','progress','scan_started','running','job_claimed','write_started'].includes(last.kind)||last.kind.endsWith('_started'))){label='Último registro: em andamento';cls+=' running';}else if(['blocked','failed','error','needs_reconciliation','needs_reference','waiting_images'].includes(last.kind)){label='Precisa de atenção';cls+=' issue';}else if(last.kind==='setup_completed'){label='Configuração registrada';}else label='Última etapa registrada';}card.append(e('span',cls,label),e('p','agent-current',last?(last.message||kindNames[last.kind]||last.kind):'As ações deste agente aparecerão aqui quando forem executadas.'));const next=e('div','agent-next');next.append(e('strong','','Plano da próxima etapa'),document.createTextNode(r.next_plan));card.append(next);const time=e('div','agent-time',last?date(last.at)+' · '+num(r.done_unique)+' SKU(s) com etapa concluída':'Nenhuma produção atribuída a este agente');card.append(time);if(last){const b=e('button','text-button','Ver registros ↗');b.addEventListener('click',()=>{$('roleFilter').value=r.role;switchView('activity');});card.append(b);}box.append(card);}}
function emptyMini(container,title,text){const box=e('div','empty-mini');box.append(e('strong','',title),e('p','',text));container.append(box);}
function sortedQueue(){return [...state.jobs].sort((a,b)=>{const rank=r=>r.status==='processing'?0:r.priority==='urgent'?1:r.display_status==='eligible'?2:r.status==='waiting'?3:4;return rank(a)-rank(b)||(a.first_seen||0)-(b.first_seen||0);});}
function renderNext(){const box=clear($('nextJobs'));const pending=state.requests.filter(r=>['pending','resolving'].includes(r.status)).slice().reverse();const jobs=sortedQueue().filter(r=>!['done','cancelled'].includes(r.status)).slice(0,3);for(const r of pending.slice(0,2)){const row=e('div','mini-row');row.append(e('span','mini-icon',r.priority==='urgent'?'!':'+'));const info=e('div');info.append(e('strong','',r.sku),e('p','',statusNames[r.status]||r.status));row.append(info,badge(r.priority==='urgent'?'urgent':'pending',r.priority==='urgent'?'Solicitação urgente':'Solicitação manual'));box.append(row);}for(const job of jobs){const row=e('div','mini-row');row.append(e('span','mini-icon',job.priority==='urgent'?'!':'↗'));const b=e('button');b.append(e('strong','',job.sku),e('p','',job.display_status==='waiting'?'Elegível a partir de '+date(job.eligible_at):job.note||'Trabalho registrado na fila'));b.addEventListener('click',()=>detail(job));row.append(b,badge(job.priority==='urgent'?'urgent':job.display_status));box.append(row);}if(!jobs.length&&!pending.length)emptyMini(box,'Fila tranquila por aqui','Nenhum trabalho nesta fila. Use Consultar Olist para verificar novas marcações.');}
function renderRecent(){const box=clear($('recentActivity'));const events=state.events.slice(0,3);for(const event of events){const row=e('div','mini-row');row.append(e('span','mini-icon',event.role==='fila'?'◷':'•'));const info=e('div');info.append(e('strong','',event.message||kindNames[event.kind]||event.kind),e('p','',(roleNames[event.role]||event.role)+' · '+relative(event.at)+(event.sku?' · '+event.sku:'')));row.append(info);box.append(row);}if(!events.length)emptyMini(box,'Ainda não há ações registradas','A instalação e o histórico anterior não serão apresentados como produção fictícia dos quatro agentes.');}
function cell(text,cls){return e('td',cls,text??'—');}
function skuCell(r,subtitle){const td=e('td');const b=e('button','sku-button',r.sku||'Sem SKU');b.addEventListener('click',()=>detail(r));td.append(b);if(subtitle)td.append(e('span','cell-subtitle',subtitle));return td;}
function renderTable(){if(!state)return;const head=clear($('workTableHead')),body=clear($('workTableBody'));let columns,rows;if(table==='history'){columns=['SKU / produto','Fotos','Registro local','Situação','Preço registrado'];rows=state.history;$('tableContext').textContent='Histórico anterior aos quatro agentes. Data é a do registro local, não uma ação de um agente.';}else if(table==='requests'){columns=['SKU / solicitação','Prioridade','Criada em','Espera de 1h','Situação'];const q=$('searchInput').value.trim().toLowerCase();rows=state.requests.filter(r=>(!q||(r.sku+' '+r.instructions).toLowerCase().includes(q))&&(!$('statusFilter').value||(r.effective_status||r.status)===$('statusFilter').value)&&(!$('dateFilter').value||localDay(r.created_at)===$('dateFilter').value)).slice().reverse();$('tableContext').textContent='Solicitações salvas neste painel. A execução começa quando o agente ler e reservar o trabalho.';}else{columns=['SKU','Primeira observação','Liberação prevista','Prioridade','Situação'];rows=sortedQueue();$('tableContext').textContent='A idade começa na primeira observação. O horário real da aplicação da tag não é fornecido pela API.';}const tr=e('tr');for(const title of columns)tr.append(e('th','',title));head.append(tr);for(const r of rows){const row=e('tr');if(table==='history'){row.append(skuCell(r,r.name),cell(num(r.images)),cell(date(r.at)));const td=e('td');td.append(badge(r.status));row.append(td,cell(Number(r.price).toLocaleString('pt-BR',{style:'currency',currency:'BRL'})));}else if(table==='requests'){row.append(skuCell(r,r.instructions));const td=e('td');td.append(badge(r.priority==='urgent'?'urgent':'normal',r.priority==='urgent'?'Urgente':'Normal'));row.append(td,cell(date(r.created_at)),cell(r.skip_wait?'Dispensada pelo solicitante':'Padrão de 1 hora'));const s=e('td');s.append(badge(r.effective_status||r.status));row.append(s);}else{row.append(skuCell(r,r.note),cell(date(r.first_seen)),cell(date(r.eligible_at)));const p=e('td');p.append(badge(r.priority==='urgent'?'urgent':'normal',r.priority==='urgent'?'Urgente':'Normal'));const s=e('td');s.append(badge(r.display_status));row.append(p,s);}body.append(row);}$('queueEmpty').hidden=rows.length>0;$('resultCount').textContent=num(rows.length)+(rows.length===1?' item':' itens');}
function localDay(at){const parts=new Intl.DateTimeFormat('en-CA',{year:'numeric',month:'2-digit',day:'2-digit',timeZone:'America/Sao_Paulo'}).formatToParts(new Date(Number(at||0)*1000));const p=Object.fromEntries(parts.map(x=>[x.type,x.value]));return `${p.year}-${p.month}-${p.day}`;}
function renderTimeline(){const box=clear($('timeline'));if(!state.events.length){emptyMini(box,'Sem eventos para este filtro','As atividades aparecerão com agente, SKU e horário quando houver registros reais.');return;}for(const event of state.events){const row=e('article','timeline-row');row.append(e('span','timeline-dot'));const info=e('div');info.append(e('div','timeline-role',roleNames[event.role]||event.role),e('h3','',(event.sku?event.sku+' · ':'')+(kindNames[event.kind]||event.kind)),e('p','',event.message||'Evento registrado no controle local.'),e('div','timeline-meta',date(event.at)+' · '+(event.source==='runtime'?'registro do agente':'registro da fila')));row.append(info);box.append(row);}}
function field(label,value){const item=e('div','detail-field');item.append(e('small','',label),e('strong','',value??'Não registrado'));return item;}
function plainHTML(text){return String(text||'').replace(/<br\s*\/?\s*>|<\/(?:p|h\d|li|ul)>/gi,'\n').replace(/<[^>]*>/g,'').replace(/&nbsp;/g,' ').replace(/&amp;/g,'&').replace(/&lt;/g,'<').replace(/&gt;/g,'>').replace(/\n{3,}/g,'\n\n').trim();}
function block(box,title,text){const part=e('section','detail-block');part.append(e('h3','',title),e('p','',text||'Não registrado.'));box.append(part);}
function detail(r){lastDetail=r;const box=clear($('detailContent'));$('detailTitle').textContent=r.sku||'Solicitação';$('detailEyebrow').textContent=r.source==='historical'?'HISTÓRICO ANTERIOR AOS AGENTES':r.request_id?'SOLICITAÇÃO MANUAL':'TRABALHO NA FILA';if(r.source==='historical'){box.append(e('p','detail-tagline','Registro anterior à implantação dos quatro agentes. Horário abaixo é o do arquivo local de conferência.'));const grid=e('div','detail-grid');grid.append(field('Produto',r.name),field('Fotos conferidas',r.images),field('Registro local',date(r.at)),field('Categoria',r.category),field('Título',r.title_length+' / 60 caracteres'),field('Preço registrado',Number(r.price).toLocaleString('pt-BR',{style:'currency',currency:'BRL'})),field('Peso líquido / bruto',`${r.weight_net??'—'} / ${r.weight_gross??'—'} kg`),field('Embalagem registrada',`${r.shipping.length??'—'} × ${r.shipping.width??'—'} × ${r.shipping.height??'—'} cm`));box.append(grid);if(Number(r.price)===.01)block(box,'Preço provisório','R$ 0,01 foi usado por autorização. O status de conteúdo pronto não significa que o preço comercial foi revisado.');block(box,'Descrição registrada',plainHTML(r.description));if(r.notes)block(box,'Observações registradas',r.notes);}else if(r.request_id){const grid=e('div','detail-grid');grid.append(field('Solicitação',r.request_id),field('Criada em',date(r.created_at)),field('Prioridade',r.priority==='urgent'?'Urgente':'Normal'),field('Espera de 1h',r.skip_wait?'Dispensada explicitamente':'Padrão mantido'),field('Status',statusNames[r.effective_status||r.status]||r.status));box.append(grid);block(box,'Pedido',r.instructions);if(r.note||r.reason)block(box,'Retorno do agente',r.reason||r.note);}else{const grid=e('div','detail-grid');grid.append(field('Status',statusNames[r.display_status]||r.status),field('Trabalho',r.job_id),field('Primeira observação',date(r.first_seen)),field('Elegível a partir de',date(r.eligible_at)),field('Última observação',date(r.last_seen)),field('Conclusão registrada',r.completed_at?date(r.completed_at):'Ainda não concluído'));box.append(grid);block(box,'Controle de produção','O produto e sua tag devem ser consultados novamente antes da produção. Mudanças do time são preservadas e somente o que faltar será ajustado.');if(r.note)block(box,'Observação atual',r.note);}const events=state.events.filter(x=>x.sku===r.sku).slice(0,12);if(events.length){const part=e('section','detail-block');part.append(e('h3','','Atividades deste SKU'));for(const event of events){const item=e('div','detail-event');item.append(e('small','',date(event.at)+' · '+(roleNames[event.role]||event.role)),e('p','',event.message||kindNames[event.kind]||event.kind));part.append(item);}box.append(part);}else box.append(e('p','detail-empty','Nenhuma atividade nova dos quatro agentes registrada para este SKU.'));$('detailDialog').showModal();}
document.querySelectorAll('[data-view]').forEach(button=>button.addEventListener('click',()=>switchView(button.dataset.view)));
document.querySelectorAll('[data-table]').forEach(button=>button.addEventListener('click',()=>switchTable(button.dataset.table)));
$('showHistoryButton').addEventListener('click',()=>{switchView('queue');switchTable('history');});
$('refreshButton').addEventListener('click',async()=>{
 const button=$('refreshButton');if(button.disabled)return;button.disabled=true;
 try{
  await load();
  if(!state||state.schedule?.mode==='manual'||(!state.counts?.eligible&&!state.jobs?.some(j=>j.status==='needs_reference')))return;
  const r=await fetch('/api/resume',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':state.csrf_token},body:'{}'});
  const data=await r.json();if(!r.ok)throw Error(data.error||'Não foi possível solicitar a retomada.');
  toast(data.message);await load();
 }catch(error){toast(error.message||'Não foi possível solicitar a retomada.');}
 finally{button.disabled=false;}
});
let catalogPreview=null;
const selectedCatalogIds=new Set();
const reuseKitIds=new Set();
function renderRunSummary(){
 const active=state.jobs.find(job=>job.status==='processing');
 const pending=state.jobs.filter(job=>!['done','cancelled','processing'].includes(job.status)&&job.note&&/pendente|referência|concilia/i.test(job.note));
 const run=state.manual_resume||{};
 const laterCompletion=state.events.find(event=>event.kind==='job_done'&&event.at>(run.at||0)&&state.counts.queued===0);
 const inPreparation=run.status==='running'&&state.now-run.at<7200;
 const currentEvent=active&&state.events.find(event=>event.sku===active.sku&&event.message);
 let heading='Nenhuma produção em andamento', badgeText='Parado', tone='waiting';
 let details='O painel está disponível para consultar a Olist e iniciar um lote.';
 let next='Sua próxima ação: consultar a Olist, selecionar os SKUs e autorizar.';
 if(active){heading=`Em produção · ${active.sku}`;badgeText='Em andamento';tone='done';details=currentEvent?.message||'SKU reservado. Aguardando registro da próxima etapa.';next='Nenhuma ação necessária enquanto a produção estiver em andamento.';}
 else if(inPreparation){heading='Preparando execução';badgeText='Solicitado';tone='waiting';details=run.message;next='Aguarde a reserva do primeiro SKU. A tela atualiza automaticamente.';}
 else if(pending.length){const job=pending[0];heading=`${job.sku} precisa de revisão`;badgeText='Pendente';tone='blocked';details=job.note+(pending.length>1?` Há mais ${pending.length-1} SKU(s) com pendência.`:'');next=/referência|versão/i.test(job.note)?'Sua próxima ação: confirme a referência do produto. Uma foto da peça ou da etiqueta ajuda a identificar a versão.':'Sua próxima ação: confira a pendência antes de selecionar este SKU novamente.';}
 else if(['error','blocked'].includes(run.status)){heading='Execução interrompida';badgeText='Atenção';tone='blocked';details=run.message;next='Confira a fila e o último registro antes de autorizar novamente.';}
 else if(run.status==='finished_with_pending'&&laterCompletion){heading=`${laterCompletion.sku} concluído na Olist`;badgeText='Concluído';tone='done';details=laterCompletion.message;}
 else if(run.status==='finished_with_pending'){heading='Execução encerrada com pendências';badgeText='Pendente';tone='blocked';details=run.message;}
 else if(run.status==='finished'){heading='Última execução encerrada';details='Confira os SKUs concluídos e os registros abaixo para ver o resultado.';}
 $('runHeading').textContent=heading;$('runBadge').textContent=badgeText;$('runBadge').className='badge '+tone;
 $('runDetails').textContent=details;$('runNext').textContent=next;
 $('runTime').textContent=run.at?'Último estado da execução · '+date(run.at):'';
 updateCatalogSelection();
}
function updateCatalogSelection(){
 const running=state?.jobs?.some(job=>job.status==='processing')||(state?.manual_resume?.status==='running'&&state.now-state.manual_resume.at<7200);
 const button=$('startSelected');button.disabled=!catalogPreview||selectedCatalogIds.size===0||running;
 button.textContent=selectedCatalogIds.size?`Autorizar e iniciar (${selectedCatalogIds.size})`:'Autorizar e iniciar selecionados';
 $('selectionHint').textContent=running?'Há uma execução em andamento.':!catalogPreview?'Consulte a Olist para ver os SKUs disponíveis.':selectedCatalogIds.size?`${selectedCatalogIds.size} SKU(s) selecionado(s).`:'Marque os SKUs que quer produzir.';
}
async function catalogAction(endpoint,payload){
 if(!state?.csrf_token)throw Error('Aguarde a conexão com o painel.');
 const response=await fetch(endpoint,{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':state.csrf_token},body:JSON.stringify(payload)});
 const result=await response.json();if(!response.ok)throw Error(result.error||'A operação falhou.');return result;
}
for(const [id,endpoint] of Object.entries({testOlistV2:'/api/olist-v2',connectOlistV2:'/api/olist-v2',testOlistV3:'/api/olist-v3',connectOlistV3:'/api/olist-v3-authorize'})){
 $(id).addEventListener('click',async()=>{
  const button=$(id),feedback=$('olistConnectionFeedback'),field=$('olistV2Token');
  const token=id==='connectOlistV2'?field.value.trim():'';
  if(id==='connectOlistV2'&&!token){feedback.textContent='Informe o novo token V2.';field.focus();return;}
  button.disabled=true;feedback.textContent='Verificando…';
  try{
   const result=await catalogAction(endpoint,token?{token}:{});
   if(token)field.value='';
   feedback.textContent=result.message||'';
   if(result.url){
    const link=e('a','','Abrir autorização segura da Olist');link.href=result.url;link.target='_blank';link.rel='noopener noreferrer';feedback.replaceChildren(link);
   }
   await load();
  }catch(error){feedback.textContent=error.message;}
  finally{button.disabled=false;}
 });
}
$('previewOlist').addEventListener('click',async()=>{
 const button=$('previewOlist'),message=$('previewFeedback'),list=$('previewSkuList');
 button.disabled=true;catalogPreview=null;selectedCatalogIds.clear();reuseKitIds.clear();list.replaceChildren();updateCatalogSelection();
 message.textContent='Consultando a Olist…';
 try{
  catalogPreview=await catalogAction('/api/olist-preview',{});
  message.textContent=`${catalogPreview.products.length} SKU(s) na tag · ${date(catalogPreview.at)}`;
  const groups=new Map();
  for(const product of catalogPreview.products){
   const group=product.group||{id:product.id,sku:product.sku,name:product.name,kind:'simple',outside_tag:0};
   if(!groups.has(group.id))groups.set(group.id,{...group,members:[]});
   groups.get(group.id).members.push(product);
  }
  for(const [kind,title] of [['kit','Kits'],['family','Produtos com variações'],['simple','Produtos avulsos']]){
   const section=[...groups.values()].filter(group=>group.kind===kind).sort((a,b)=>a.name.localeCompare(b.name,'pt-BR'));
   if(!section.length)continue;
   list.append(e('h3','preview-group-heading',`${title} · ${section.length}`));
   for(const group of section){
   const row=document.createElement('label');row.className='preview-sku';
   const box=document.createElement('input');box.type='checkbox';
   const label=document.createElement('span');label.append(e('strong','',`${group.sku} · ${group.name}`));
   if(kind!=='simple'){
    label.append(e('small','',`${group.members.length} SKU(s) na fila${group.outside_tag?` · ${group.outside_tag} fora da tag`:''}`));
    for(const member of group.members)if(member.sku!==group.sku)label.append(e('small','preview-child',`${member.sku} · ${member.name}`));
   }
   box.addEventListener('change',()=>{for(const member of group.members){if(box.checked)selectedCatalogIds.add(member.id);else selectedCatalogIds.delete(member.id);}updateCatalogSelection();});
   row.append(box,label);
   if(kind==='kit'){
    const reuse=e('button','text-button','Reaproveitar fotos dos avulsos');
    reuse.type='button';
    function setReuse(enabled){
     if(enabled)reuseKitIds.add(group.id);
     else reuseKitIds.delete(group.id);
     reuse.setAttribute('aria-pressed',String(enabled));
     reuse.textContent=enabled?'Reaproveitamento ativado · desativar':'Reaproveitar fotos dos avulsos';
    }
    setReuse(false);
    reuse.addEventListener('click',()=>{
     const enabled=!reuseKitIds.has(group.id);
     setReuse(enabled);
     if(enabled&&!box.checked){
      box.checked=true;
      box.dispatchEvent(new Event('change'));
     }
    });
    box.addEventListener('change',()=>{if(!box.checked)setReuse(false);});
    const card=e('div');
    card.append(row,reuse);
    list.append(card);
   }else list.append(row);
   }
  }
  await load();
 }catch(error){message.textContent=error.message;}
 finally{button.disabled=false;}
});
$('startSelected').addEventListener('click',async()=>{
 if(!catalogPreview||!selectedCatalogIds.size)return;
 if(!window.confirm(`Autorizar a produção e a gravação na Olist para ${selectedCatalogIds.size} SKU(s) selecionado(s)?`))return;
 const button=$('startSelected');button.disabled=true;$('previewOlist').disabled=true;
 try{
  const result=await catalogAction('/api/resume',{authorize:true,preview_id:catalogPreview.preview_id,selected_ids:[...selectedCatalogIds],reuse_kit_ids:[...reuseKitIds]});
  $('previewFeedback').textContent=result.message;catalogPreview=null;selectedCatalogIds.clear();reuseKitIds.clear();$('previewSkuList').replaceChildren();await load();
 }catch(error){$('previewFeedback').textContent=error.message;}
 finally{$('previewOlist').disabled=false;updateCatalogSelection();}
});
$('searchInput').addEventListener('input',()=>{clearTimeout(debounce);debounce=setTimeout(load,230);});
for(const id of ['statusFilter','dateFilter','roleFilter'])$(id).addEventListener('change',load);
$('clearFilters').addEventListener('click',()=>{$('searchInput').value='';$('statusFilter').value='';$('dateFilter').value='';load();});
$('newTaskButton').addEventListener('click',()=>{$('taskFeedback').textContent='';$('taskDialog').showModal();});
for(const id of ['closeTaskDialog','cancelTaskDialog'])$(id).addEventListener('click',()=>$('taskDialog').close());
$('closeDetailDialog').addEventListener('click',()=>$('detailDialog').close());
$('taskForm').addEventListener('submit',async event=>{event.preventDefault();if(!state)return;const form=new FormData(event.currentTarget);$('submitTaskButton').disabled=true;$('taskFeedback').textContent='';try{const r=await fetch('/api/tasks',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':state.csrf_token},body:JSON.stringify({sku:form.get('sku'),instructions:form.get('instructions'),priority:form.get('priority'),skip_wait:form.get('skip_wait')==='on'})});const data=await r.json();if(!r.ok)throw Error(data.error||'Não foi possível salvar.');$('taskDialog').close();$('taskForm').reset();toast(data.message);switchView('queue');switchTable('requests');await load();}catch(error){$('taskFeedback').textContent=error.message;}finally{$('submitTaskButton').disabled=false;}});
load();setInterval(()=>{if(!document.hidden)load();},5000);document.addEventListener('visibilitychange',()=>{if(!document.hidden)load();});
