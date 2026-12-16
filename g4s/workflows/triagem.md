# Triagem e retomada no G4S

Resumo adaptado de duas rotinas do workspace SegSun. Serve para estudar o comportamento do fluxo. As conexões, o agendador e os executores privados ficam no ambiente de origem.

## Como funcionaram os testes

1. **Triagem por tags.** A rotina horária consultou a Olist e separou os itens por etapa. Comparou a fila com a leitura anterior e apontou conflitos. A rotina de leitura não alterou fichas nem publicou anúncios.
2. **Fila de pedidos.** Em outra rotina, a conversa do workspace consultou o Supabase para reservar um pedido. Sem pedido disponível, a orientação era encerrar sem mensagem. Uma reserva continha a identificação do pedido e o escopo autorizado.
3. **Execução.** A sessão usou ferramentas da SegSun para realizar a ação solicitada. Nos testes de alteração isolada, conferiu se os demais campos foram preservados.
4. **Conferência.** A sessão releu o registro de destino e devolveu o resultado. O recibo da fila e a atualização visível para o usuário são verificações distintas. Em caso de dúvida após a escrita, consultar o destino antes de repetir.

## Onde a G4 pode reaproveitar o padrão

| Situação de exemplo | Comportamento a testar |
|---|---|
| Proposta próxima do vencimento | Verificar validade, responsável e situação antes de avisar. |
| Duas rotinas encontram a mesma proposta | Registrar um único aviso por proposta, revisão e prazo. |
| Vendedor encerra a negociação | Preservar o desfecho e cancelar alertas pendentes. |
| Visita muda de horário | Localizar e editar o compromisso existente após autorização. |
| A conexão cai após a alteração | Consultar o registro original antes de tentar novamente. |

Esses cenários comerciais são sugestões para o piloto. A G4 pode escolher a implementação mais adequada.

[Voltar ao resumo](../README.md)
