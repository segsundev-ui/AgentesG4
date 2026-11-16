"""Start one bounded, manually requested Codex catalog run, with a process lock."""
import argparse, json, os, re, shutil, subprocess, sys, time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
CONFIG=json.loads(Path(os.environ.get('SEGSUN_CATALOG_CONFIG',ROOT/'config.json')).read_text(encoding='utf-8-sig'))
STATE=Path(CONFIG['state_root'])
CHANNEL_REVIEW=(
    ' Antes de liberar para plataforma, execute a seção Conferência para o Mercado Livre da habilidade. '
    'Registre separadamente categoria do ERP, categoria e atributos obrigatórios do canal, '
    'peso líquido e bruto e dimensões da embalagem por SKU, incluindo variações e kits. '
    'Releia os dados gravados no ERP e só confirme o peso no anúncio com evidência do canal. '
    'Grave e releia o link de vídeo fornecido para o SKU na Olist. Registre o Clip do Mercado Livre separadamente por anúncio MLB. '
    'Registre no parecer e no painel as verificações do canal que dependem de envio posterior. '
    'Produto ainda sem anúncio não exige ID MLB nem vínculo para concluir catálogo e mover para Revisão. '
    'Ausência de vídeo, Clip ou medição no anúncio também não bloqueia cadastro ou produção das artes. '
    'Não declare o canal validado sem leitura dele e não publique anúncios.'
)
AUTO_RESOLVE=(
 ' Regra do gestor de 11/11/2026: resolva automaticamente dados recuperáveis antes de pedir intervenção. '
 'Não exija que o SKU interno da Olist apareça na internet: identifique o produto pelo nome, marca, modelo, tensão e composição. '
 'Consulte os outros produtos da Olist, incluindo ativos e inativos, descrições, fotos, códigos de fabricante, componentes e anexos locais. '
 'Pesquise fabricante, manual e fontes comerciais identificadas; não encerre a pesquisa em dois anúncios genéricos. '
 'Busque a versão atual nas fontes oficiais e use a mais recente compatível com o item identificado. Não troque um modelo por Speed, Turbo ou outra potência só por ser mais novo. '
 'A falta de foto própria do estoque não é impedimento se uma referência pública comprovar o produto. '
 'Para peso e embalagem, use ficha do fabricante e dados de equivalentes; estime conservadoramente o acondicionamento quando necessário, registrando a base só internamente. '
 'Em conjuntos de motor e cremalheira, considere também os metros de cremalheira declarados; não adicione controles ou acessórios não informados. '
 'O gestor autoriza preencher NCM e origem vazios por cópia de um cadastro fiscalmente equivalente, sem alterar valores existentes. '
 'Se os primeiros similares estiverem vazios, amplie a busca por função e tipo de mercadoria. Não use marca ou categoria ampla como única equivalência. '
 'Para essa cópia, salve o produto de referência em JSON e inclua no registro do plano fiscal_reference={source:olist,authorized:true,sku,product_id,snapshot_file,sha256,equivalence_reason}; '
 'use os valores exatos do snapshot. O validador aceita essa evidência para preencher campos vazios, sem lista fixa de SKUs. '
 'Preserve o GTIN atual e não invente GTIN ou certificação. Não use falta de GTIN, vínculo ML ou dados opcionais como impedimento para produzir artes e corrigir informações independentes. '
 'Antes de marcar needs_reference, detalhe a contradição material que restou, as fontes consultadas e as etapas independentes efetivamente concluídas. '
 'Um campo vazio é tarefa de pesquisa e preenchimento; não é, sozinho, motivo para parar sem produção. '
 'Padrão consolidado do gestor: descrição comercial completa nas nove seções de references/padrao-joompulse.md, sem linguagem JSON nem estimativas expostas ao comprador. '
 'Garantia: consulte o fabricante e use o prazo confirmado; sem prazo confirmado, a orientação comercial do gestor é 12 meses, sem chamar de garantia de fábrica sem evidência. '
 'Preserve garantias superiores comprovadas. Registre o prazo no campo garantia e de forma coerente na descrição. '
 'Complete peso líquido, peso bruto com acondicionamento e largura/altura/comprimento em cm de cada SKU vendável, multiplicando componentes e quantidades dos kits. '
 'Nos kits, examine os avulsos e filhos correspondentes antes de gerar: mantenha as artes técnicas corretas, troque mensagens de unidade quando incompatíveis com kit e complete oito posições. '
 'A autorização atual do gestor permite esse reaproveitamento quando a versão e as características forem as mesmas; mantenha composições e quantidades corretas e não gere oito artes por filho desnecessariamente. '
 'Use capas com produto real e layout já aprovado; quantidade exata para kits pequenos, capa representativa compartilhada para grandes somente quando aprovada para a família. '
 'GTIN ausente: pesquise fabricante e embalagem da versão; código interno de teste não é GTIN confirmado. Não bloqueie imagens ou logística por falta de GTIN. '
 'Mantenha IDs, SKUs, preços, estoque, estrutura de kits e grades. Uma tarefa só fica concluída após gravação e releitura real do ERP. '
)
PROMPT='''O gestor solicitou retomada manual do catálogo SegSun agora. Leia e siga a habilidade
segsun-catalogo-olist, inclusive os comandos e critérios. A agenda apenas define disparos
automáticos: itens já elegíveis podem continuar agora. Não dispense a espera mínima de uma hora.
Use os quatro papéis reais, no máximo três subagentes, e um único escritor. Consulte a fila e
use claim atômico; se outro trabalho estiver ativo ou houver necessidade de conciliação, pare.
Pesquise automaticamente na internet imagens reais e documentação do fabricante e compare
modelo, cor, versão, composição e conexões. Reavalie também os itens em needs_reference;
confira fotos existentes em todos os SKUs e variações, preservando as corretas. Se faltarem
fotos ou referência suficiente, pesquise várias fontes para o SKU antes de marcar pendência.
Se faltar tempo ou cota, registre progresso
e continue os itens restantes na próxima execução. Não fique ativo entre execuções.
revisor produz parecer e usa reconcile antes de devolvê-los à fila. Fonte pública da versão
correta pode ser referência sem foto de estoque se a identidade estiver comprovada.
Reconsulte produto e tag; produza, revise, grave e releia na mesma execução sem esperar outra
janela. Fotos novas exigem ferramenta image_gen integrada e fotografia real. Se ferramenta,
referência, autenticação ou cota faltar, registre pendência; não invente produção ou gravação.
Trabalhe por até 55 minutos, termine a conciliação segura de uma família iniciada, salve o
estado e encerre. Não permaneça ativo para vigiar a fila; não altere produtos fora da fila.'''

def executable():
    found=shutil.which('codex')
    if found:return found
    base=Path(os.environ.get('LOCALAPPDATA',''))/'OpenAI/Codex/bin'
    files=sorted(base.glob('*/codex.exe'),key=lambda p:p.stat().st_mtime,reverse=True)
    return str(files[0]) if files else None

def save_status(status, message, **extra):
    STATE.mkdir(parents=True,exist_ok=True)
    p=STATE/'manual-resume-status.json';tmp=p.with_suffix('.tmp')
    tmp.write_text(json.dumps(dict(status=status,message=message,at=int(time.time()),**extra),ensure_ascii=False),encoding='utf-8')
    os.replace(tmp,p)

def run(request_id=None):
    STATE.mkdir(parents=True,exist_ok=True)
    lock=(STATE/'manual-resume.lock').open('a+b')
    lock.seek(0,2)
    if lock.tell()==0:lock.write(b'0');lock.flush()
    try:
        lock.seek(0)
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError:
        return 0  # An existing manual run owns the lock.
    try:
        from queue_store import QueueStore
        queue=QueueStore(STATE/'queue.db').summary(int(time.time()))
        if queue.get('active_job') or queue.get('claim_blocked') or queue.get('needs_reconciliation'):
            save_status('blocked','Há trabalho ativo ou conciliação pendente; não iniciamos outra produção.')
            return 1
        if not request_id and not queue.get('eligible_count') and not (queue.get('counts') or {}).get('needs_reference',0):
            save_status('idle','Nenhum produto elegível ou pendente de referência para reavaliar.')
            return 0
        exe=executable()
        if not exe:
            save_status('error','Codex local não encontrado; não houve produção.')
            return 1
        save_status('running','Retomada solicitada; aguardando confirmação de atividade dos agentes.',pid=os.getpid())
        cmd=[exe,'exec','--skip-git-repo-check','--sandbox','danger-full-access','-c','approval_policy="never"',
             '-C',str(Path(CONFIG['workspace'])),'-']
        env={k:v for k,v in os.environ.items() if k.upper() not in {'OPENAI_API_KEY','CODEX_API_KEY'} and not k.upper().startswith(('OLIST_','TINY_'))}
        prompt=PROMPT
        if request_id:
            if not re.fullmatch(r'[0-9a-f]{32}',request_id):raise ValueError('Solicitação inválida')
            request=json.loads((STATE/'dashboard-runs'/f'{request_id}.json').read_text(encoding='utf-8'))
            ids=request['ids']
            if time.time()-request['at']>300 or not ids or not all(re.fullmatch(r'\d+',pid) for pid in ids):raise ValueError('Seleção inválida ou expirada')
            env['SEGSUN_CATALOG_PREVIEW_IDS']=','.join(ids)
            prompt=('O gestor autorizou pelo painel produzir somente os IDs Olist: '+','.join(ids)+'. '
                    'Use a habilidade segsun-catalogo-olist e a integração protegida. Comece por scan --manual-start, releia a tag, '
                    'reserve apenas os IDs autorizados e preserve familiares fora da seleção. Execute snapshot com limite de pelo menos 10 minutos. '
                    'Aguarde o snapshot terminar. Se a leitura falhar temporariamente, tente novamente antes de liberar a tarefa. '
                    'Resolva pendências recuperáveis e continue os outros SKUs autorizados. Confira cada imagem existente '
                    'contra o produto real e o padrão SegSun, mesmo que já haja oito fotos. Sem foto fornecida, busque '
                    'referências públicas do fabricante e fontes confiáveis pelo título, modelo, código e cor. Compare '
                    'com as fotos atuais. Em kits, consulte os avulsos vinculados e use suas fotos quando a versão estiver comprovada. '
                    'Se faltarem fotos adequadas, busque fontes públicas pelo código, modelo e versão, priorizando o fabricante. '
                    'Uma imagem pública de outro rótulo não invalida a versão do avulso que o gestor confirmou como sendo a do estoque. '
                    'Uma imagem oficial de catálogo ou imagem comercial vinculada ao código exato '
                    'pode servir de referência física quando a versão, geometria, cor e inscrições estiverem comprovadas. '
                    'Não bloqueie só por parecer render oficial; não extrapole vistas ocultas. Leia as evidências já salvas '
                    'na pasta da tarefa antes de repetir a pesquisa. Reaproveite artes e pareceres locais da mesma versão quando continuarem válidos. '
                    'Valide a ficha antes de gerar imagens e reúna os resultados em um parecer por família. EAN é indício complementar e não bloqueia imagens quando a versão está '
                    'comprovada; preserve o atual e não grave número aleatório como GTIN. Use Mobibox como layout e '
                    'image_gen integrado para a capa e as demais artes novas, sempre com foto real da versão exata. '
                    'Se a ferramenta não estiver disponível, preserve a galeria '
                    'e registre a pendência das artes. Continue preparando as correções independentes do cadastro. '
                    'Peso ou dimensões zerados são correções de cadastro, não bloqueios de produção de artes. '
                    'Com a identidade comprovada, revise as referências e produza as artes enquanto apura a logística. '
                    'Calcule o peso dos kits pelos componentes e quantidades confirmados. Para medidas de embalagem faltantes, use fonte ou estimativa interna coerente e documente a base. '
                    'Leia as notas e os arquivos de trabalho já salvos na pasta do job. Um parecer parcial sozinho não encerra a tarefa. '
                    'Se um dado ou uma ferramenta continuar indisponível, conclua as etapas independentes e registre o impedimento específico. '
                    'Estimativas de peso e embalagem e avisos de falta de aferição ficam só nos campos logísticos e nas '
                    'observações internas ou parecer local. Remova esses dados da descrição pública e das artes. '
                    'Antes de gerar artes, confira unidade e origem fiscal exigidas pela V2. São campos distintos do NCM. '
                    'Quando o NCM estiver vazio, busque cadastro fiscalmente equivalente e registre o SKU de referência; '
                    'não aplique o mesmo código a produtos de função diferente. Faça revisão manual sem subagentes, '
                    'grave apenas fichas completas e releia. Destino padrão Revisão. '
                    'Avance sem horário e encerre quando terminar a seleção ou restarem bloqueios concretos.')
            reuse_ids=request.get('reuse_ids',[])
            if not isinstance(reuse_ids,list) or not all(isinstance(pid,str) and pid in ids for pid in reuse_ids):
                raise ValueError('Seleção de reaproveitamento inválida')
            if reuse_ids:
                prompt+=(' O gestor ativou o reaproveitamento de fotos dos avulsos exclusivamente para os IDs Olist: '
                         +','.join(reuse_ids)+'. Reconfirme que pertencem aos kits selecionados e aplique a regra de '
                         'capa e tabela compartilhadas em references/operacao.md. Use o fluxo padrão nos demais IDs.')
        prompt+=CHANNEL_REVIEW+AUTO_RESOLVE
        flags=getattr(subprocess,'CREATE_NO_WINDOW',0)
        store=QueueStore(STATE/'queue.db')
        previous_progress=None
        stalled_attempts=0
        while True:
            completed=subprocess.run(cmd,input=prompt,text=True,encoding='utf-8',stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL,env=env,creationflags=flags,timeout=7200)
            if not request_id:
                if completed.returncode:
                    save_status('error','O Codex encerrou sem conclusão. Confira a atividade e pendências da fila.',exit_code=completed.returncode)
                    return 1
                break

            latest={}
            for job in store.list_jobs(limit=1000):
                pid=str(job['product_id'])
                if pid in ids and (pid not in latest or job['job_id']>latest[pid]['job_id']):
                    latest[pid]=job
            finished=[job['sku'] for job in latest.values() if job['status']=='done']
            if len(finished)==len(ids):
                break

            pending=[latest[pid]['sku'] if pid in latest else pid for pid in ids
                     if pid not in latest or latest[pid]['status']!='done']
            progress=frozenset(pid for pid,job in latest.items() if job['status']=='done')
            stalled_attempts=stalled_attempts+1 if progress==previous_progress else 1
            previous_progress=progress
            summary=store.summary(int(time.time()))
            if summary.get('active_job') or summary.get('claim_blocked') or summary.get('needs_reconciliation'):
                reason='Há tarefa ativa ou gravação a conciliar antes de retomar.'
            elif stalled_attempts>=3:
                reason='Três tentativas seguidas sem concluir novos SKUs. Confira o motivo na fila.'
            else:
                save_status('running',f'Retomando os SKUs pendentes. {len(finished)} de {len(ids)} concluídos.',
                            pid=os.getpid(),completed=finished,pending=pending)
                time.sleep(5)
                continue
            save_status('finished_with_pending',f'{len(finished)} de {len(ids)} SKU(s) concluídos. {reason}',
                        completed=finished,pending=pending)
            return 0
        save_status('finished','Produção concluída e conferida na Olist.')
        return 0
    except Exception:
        save_status('error','Não foi possível concluir a retomada. Confira a fila antes de tentar novamente.')
        return 1
    finally:
        lock.close()

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--request-id');sys.exit(run(parser.parse_args().request_id))
