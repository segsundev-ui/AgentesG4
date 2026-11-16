# Controle, fila e auditoria

Operação sob demanda: abrir painel não significa autorizar escrita; consultar Olist, escolher SKUs e iniciar lote explicitamente. Não depender dos antigos horários 8/13/17 nem de carência de uma ou três horas. Rotina recorrente fica desabilitada por padrão. Não reativar agentes antigos ao revisar fila.

Dashboard deve apresentar última leitura real Olist, conta, validade da conexão, tarefa/família atual, etapa, último heartbeat, próximos itens, urgências e erros acionáveis. Distinguir processo vivo, atividade recente e tarefa concluída. Contabilizar SKUs, famílias, artes novas, posições reutilizadas e gravações verificadas, sem atribuir produção histórica aos agentes atuais. Dados técnicos JSON devem ter apresentação humana.

Antes de produzir, reler SKU e tag para aproveitar trabalho do time. Reservar família e terminar/restaurar família iniciada antes de trocar. Priorizar urgências sem interromper escrita de família. Não reinicializar todos como pendentes ao abrir. Retomar etapa comprovada, não repetir trabalho pronto.

## Escrita segura e conclusão

Plano → revisão real → autorização aplicável → snapshot → registro de tentativa → escrita única → releitura. Em timeout/erro incerto, comparar estado atual com o plano antes de repetir. Uma resposta 200 não substitui conferência dos campos e hashes. Revisor pode ser verificação manual explícita no trabalho direto; não inventar auditor independente.

Conferir ID, SKU, estado ativo/inativo, componentes, quantidades, pai/filhos, GTIN, títulos, descrições, garantia, logística, fiscal, preços, estoque e galeria conforme escopo. Campo faltante recuperável deve ser pesquisado, não travar automaticamente toda produção. Divergência não resolvida fica concreta por SKU, avançando nos independentes.

Tag padrão de catálogo: Descrição e foto → Revisão. Subir pra plataforma somente por instrução aplicável. Preservar outros grupos e os 106 registros históricos; não retroagir tags só para padronizar. Conteúdo pronto não significa anúncio publicado ou mapeamento validado.

## Diagnóstico Mercado Livre — lição dos tripolares

Consultar identidade SegSun, anúncios antigos e novos, datas de criação, GTIN por opção, SKU, user_product_id, status e motivos de moderação. Pausado por out_of_stock não é bloqueio por cadastro. under_review/forbidden é distinto de deleted/closed. Duplicidade EXACT_DUPLICATE_INTRA_UP não prova que só GTIN causou a restrição.

Na revisão de 13/11/2026 foram encontrados 32 anúncios novos dos kits de 2/16/32/48: 20 ativos, 12 sem estoque, nenhum bloqueado. Sete antigos ainda bloqueados por duplicidade. É evidência datada, não estado permanente; consultar novamente antes de informar. Não excluir/recriar anúncios como reação automática e não editar atributos compartilhados sem avaliar propagação.
