# Contratos de operação dos plugins

Os nomes de ferramentas abaixo descrevem responsabilidades e contratos; não afirmam que existe um servidor MCP com essas ações. Os pacotes de skills estão em plugins/. Reaproveitar os adaptadores existentes antes de criar outra integração.

## Leitura comum

Entrada: conta esperada, SKU/ID, escopo. Saída: conta verificada, estado atual, timestamp e fontes, sem tokens. Ferramentas futuras: consultar_produto, consultar_familia, consultar_lista, consultar_categoria, consultar_status_anuncio. Consulta não autoriza escrita.

## Planejamento

Entrada: pedido em texto, snapshot, campos desejados, fotos/links, estratégia de kit e perfil de preço. Saída: plano versionado com diferenças, IDs e vínculos, dados confirmados/estimados, pendências, imagens previstas, operações sequenciais e hash. Ferramentas futuras separadas: preparar_cadastro, preparar_preco_lista, planejar_catalogo, planejar_galeria. Descrições retornadas em texto/HTML legível, não JSON exposto ao operador.

## Produção

Entrada: plano aprovado, referência real exata e layout. Saída: arquivos individuais, prompts, proveniência, QA, hashes e posição. Funções distintas: gerar_arte, reutilizar_arte, revisar_galeria. Não contar cópia como nova geração. Otimização exige opção do gestor por família.

## Execução

Entrada: ID/hash do plano aprovado e controle de versão. Um escritor por família. Snapshot e journal de tentativa duráveis. Saída por operação: iniciado, aplicado, conciliado, divergente ou bloqueado, com releitura. Ferramentas futuras: executar_cadastro, executar_preco_lista, importar_galeria, conciliar_tentativa. Não incluir publicação de anúncios implicitamente.

## Auditoria

Entrada: plano e leituras depois da escrita. Saída: diferenças por campo, proteção de vínculos, GTIN duplicado, hashes/ordem, situação por canal e transição de tag permitida. Não confundir estimação logística com medição física. Relatório humano e payload técnico são saídas distintas.

## Idempotência e permissões

Chave lógica por conta + tarefa + SKU/família + revisão + operação. Plano alterado invalida aceite anterior. Solicitação remota identifica autor e permissão; URL pública do painel não é autorização para escrever no ERP. Segredos ficam no adaptador autenticado local/servidor, nunca nos parâmetros exibidos ou pacote do plugin. Testes de plugin usam mocks/sandbox antes de execução real autorizada.
