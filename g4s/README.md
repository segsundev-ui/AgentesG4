# O que já exploramos no G4S

**SegSun · 16 de dezembro de 2026 · Material para a conversa de 18/12**

O trabalho atual prioriza Elétrica e Solar. Um ponto de partida é ajudar o vendedor a acompanhar uma proposta até o desfecho e a equipe técnica a organizar a visita ou instalação. A [skill de agenda e e-mail](skills/segsun-solar-agenda-email/SKILL.md) já existe no workspace. A construção e a validação das entregas do cronograma ficam com a equipe da G4. Estes exemplos são opcionais.

## Exemplo para Elétrica e Solar

Uma proposta com validade de dois dias precisa de responsável, aviso antes do vencimento e registro do desfecho. O padrão de [triagem e retomada](workflows/triagem.md) pode ajudar a evitar avisos duplicados. A skill de agenda e e-mail pode apoiar a etapa seguinte, como localizar uma visita já marcada antes de sugerir outro horário. O acompanhamento de propostas ainda é uma ideia para a G4 avaliar.

## O que os testes demonstraram

Resumo dos registros da conversa de trabalho no G4S, com horários de Brasília. Os identificadores de conta, recibos, conversas e arquivos de clientes ficaram fora do repositório. As linhas abaixo relatam o estado observado na época.

| Data | Resultado registrado no G4S | Limite da evidência |
|---|---|---|
| 02/12 | Um kit existente recebeu categoria e oito imagens. A releitura da Olist confirmou a ordem e a etapa Revisão. | A descrição existente foi preservada. A publicação ficou fora do teste. |
| 02/12 | Um item simples de teste foi criado e relido. Em ações separadas, alteramos só o preço de uma lista e só a descrição. | Houve recibo no Supabase. A exibição do retorno no painel ficou sem conferência. |
| 02/12 | Em um kit de teste, a releitura confirmou composição, descrição e categoria. Após bloqueios e retomada, confirmou oito anexos e Revisão. | Houve intervenção durante o processo. |
| 12/12, 22h34 | A revisão de um cadastro de teste registrou nove seções de descrição, oito fotos e a tag Revisão. | Texto pelo padrão SegSun, sem JoomPulse. Havia estimativas logísticas e código interno sem comprovação GS1. |
| 15/12 | A triagem consultou as tags da Olist e comparou o resultado com a leitura anterior. | Essa rotina é de consulta. |

As sessões combinaram o G4S com ferramentas e executores autorizados da SegSun. Esses registros não comprovam que um Galt isolado executou o fluxo inteiro em nuvem. A produção externa de outros lotes foi excluída desta análise.

## Histórico do agendador

Contagem acumulada no histórico local consultado em 16/12. A frequência indicada corresponde à configuração encontrada nessa data.

| Rotina | Frequência configurada | Sucessos | Bloqueios | Erros | Total |
|---|---|---:|---:|---:|---:|
| Triagem Olist | Horária | 29 | 30 | 2 | 61 |
| Fila de pedidos | Dias úteis às 8h | 11 | 16 | 1 | 28 |
| Total | | 40 | 46 | 3 | 89 |

Um sucesso do agendador pode ser uma consulta sem trabalho disponível. Os três últimos registros da fila estavam bloqueados. A causa de cada bloqueio precisa ser investigada antes de reutilizar a rotina.

## O que vale validar com a G4

- Reaproveitar a [triagem e a retomada](workflows/triagem.md) para propostas, instalações e prazos. Testar duas execuções simultâneas e uma falha após gravar.
- Verificar execução com o computador desligado e registrar onde cada etapa rodou. Medir consumo por tarefa concluída e por consulta vazia.
- Testar acesso por colaborador, distribuição por setor e registro de quem recebeu cada aviso.
- Se marketplace voltar à pauta, validar separadamente publicação, vídeo, estoque e atendimento. Esses resultados ainda não foram demonstrados de ponta a ponta no G4S.

## Para analisar com uma IA

> Leia somente a pasta g4s. Identifique o que já foi observado e o que é hipótese. Para Elétrica e Solar, proponha o menor piloto de acompanhamento de propostas e visitas. Liste as conexões disponíveis que precisam ser verificadas, as permissões por perfil e os critérios de aceite. Considere uma proposta aberta, uma já encerrada e uma visita reagendada. Explique como evitar avisos em duplicidade. Não conecte contas, crie rotinas ou envie mensagens nesta análise.

[Voltar ao índice](../README.md)
