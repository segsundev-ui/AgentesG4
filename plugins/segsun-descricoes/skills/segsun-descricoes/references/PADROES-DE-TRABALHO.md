# Padrões de trabalho SegSun

Regras para outra pessoa ou IA executar nosso fluxo. Leia também [a galeria de oito fotos](EXEMPLO-OITO-FOTOS.md), [os cálculos](CALCULOS.md) e os procedimentos por módulo.

## Títulos e descrições

Título com até 60 caracteres, incluindo espaços. Estrutura de simples: tipo + marca + modelo + característica decisiva. Estrutura de kit: Kit + quantidade + tipo + marca + modelo/característica. Exemplo de estrutura: `Kit 3 Disjuntores Monopolares JNG Curva C Trilho DIN`. Corrente específica só quando corresponde à opção vendida; pai de variações não promete uma corrente única.

Usar unidades como `16 A`, `275 V` e `35 mm`. Separar marca de modelo. Manter avulsos/títulos aprovados quando o pedido for apenas corrigir pais ou descrições. Descrição comercial com nove seções: título; apresentação; benefícios; especificações; aplicações; compatibilidade e informações importantes; conteúdo da embalagem; perguntas frequentes; finalização comercial. Benefícios em linhas/parágrafos sem marcadores. Fontes, estimativas e dúvidas ficam no parecer interno.

## Medidas e peso

Produto físico e embalagem são medidas diferentes. Para campos logísticos inteiros em cm, arredondar embalagem para cima: 16,7 cm vira 17 cm. Não arredondar a ficha técnica do fabricante para inventar medida física. Registrar altura, largura e comprimento com unidade e fonte.

Peso líquido: produto. Peso bruto: produto mais embalagem. Armazenar kg; converter g/1000. Exemplo: 300 g = 0,300 kg. Para kit, somar componentes e quantidades e acrescentar a tara e acondicionamento próprios; não multiplicar cegamente dimensões. O padrão de pacote de 300 g é uma simulação autorizada e identificada, não medição. Estimativas só internas, nunca como dimensão confirmada na arte/descrição.

## GTIN, número interno e script

Instrução atual do gestor em 16/11/2026: quando não houver código recuperável, preparar por script uma numeração sintética para preencher o ERP. Essa instrução substitui a proibição histórica de gerar qualquer número, apenas neste fluxo interno. Não substituir um GTIN existente correto, copiar código de outro item/quantidade ou declarar o número gerado como oficialmente atribuído.

Primeiro pesquisar código real na embalagem, fabricante, documentos e cadastro exato. Se não houver, `scripts/gerar_identificador_erp.py` prepara EAN-13 com dígito matemático e origem `generated_internal_unverified`. Ele consulta o inventário CSV fornecido (ativos e inativos), mantém registro estável por SKU, evita colisão local e não escreve ERP. A consulta GS1 e a unicidade global não são garantidas pelo script.

```console
python -B scripts/gerar_identificador_erp.py C:/Lotes/faltantes.csv --inventory C:/Lotes/inventario.csv --registry C:/Lotes/registro-interno.json --output C:/Lotes/preparados.csv --ack-unverified
python -B scripts/olist_gtin_lote.py C:/Lotes/preparados.csv --journal C:/Lotes/gtin-journals/lote-01
```

Os CSVs de entrada usam `sku;gtin`, como texto. Inventário precisa ser atual e cobrir todos os ativos/inativos relevantes. Revise o plano exato e a origem antes de aplicar com `--apply`. O escritor usa a conta confirmada, consulta o SKU, preserva preenchidos por padrão, registra a tentativa e relê o campo. Resposta incerta exige `--reconcile`. Guardar CSVs, inventário, registro e journal fora do Git. Nada foi gerado ou escrito em produção na revisão desta entrega.

Esse preenchimento interno não valida o anúncio. A [documentação do Mercado Livre](https://developers.mercadolivre.com.br/pt_br/envio-de-produto/identificadores-de-produtos) também prevê motivo de ausência de GTIN conforme os atributos da categoria. A [GS1 Brasil](https://www.gs1br.org/como-gerar-codigo-de-barras) distingue emissão oficial da simples geração gráfica/matemática. Portanto, não prometer que qualquer número remove o bloqueio nem publicar automaticamente; conferir a regra real do canal e a identificação oficial quando exigida.

## NCM quando estiver vazio

Pesquisar primeiro no cadastro e documentos técnicos/fiscais existentes. Pode usar como referência outro item já cadastrado com mesma função fiscal, material, natureza e aplicação relevantes. Não escolher apenas pelo nome ou aparência. Registrar SKU/ID de origem, NCM encontrado, diferenças e justificativa. NCM não determina sozinho origem fiscal; não copiar a origem junto automaticamente.

Exemplo de critério: uma placa de acabamento não recebe automaticamente o NCM de um mecanismo de tomada. Um interruptor não recebe automaticamente o NCM de um DPS. Se a equivalência não estiver demonstrada, registrar a lacuna e encaminhar a classificação para validação fiscal, sem inventar o código. Escrita só no plano revisado e autorizado, seguida de releitura. A consulta `lookup-fiscal-reference` auxilia a busca; comandos legados de um lote específico não são regra geral para outros produtos.

## Arte e imagens

Cada nova arte deve usar a ferramenta image_gen integrada, referência real do SKU e referência de estilo separadas. Não transformar o exemplo em ficha técnica de outro produto. Capa branca, produto inteiro e quantidade correta, sem preço ou texto promocional. Secundárias: títulos azul-marinho, destaques vermelho/roxo, cartões claros, curvas e assinatura SegSun fiel. Texto legível, composição limpa e português revisado. Arquivos separados, normalmente JPEG RGB 1200×1200 sem EXIF.

Conferir oito posições úteis, recortes, rótulos, bornes, cor, inscrições e acessórios. A assinatura aparece nas secundárias; não inventar uma marca parecida. Preservar artes corretas. Prompts, fontes e hashes ficam no registro da produção; contar novas artes e posições reutilizadas separadamente.

## Otimização de kits que já têm fotos

Inventariar avulso, pai e filhos antes de gerar. Com escolha do gestor, reaproveitar detalhes, instalação e técnicas compatíveis com a mesma versão. Capa e conteúdo precisam refletir a quantidade vendida. Uma arte que diz `1 unidade` não serve intacta a kit de três. Não usar arte 45 kA em produto 20 kA, nem mono em bipolar, nem corrente diferente. Não borrar o rótulo para esconder incompatibilidade.

Preparar matriz posição → origem → compatibilidade → reutilizar/gerar. Exemplo: seis técnicas corretas por modelo mais capa e conteúdo específicos por quantidade completam oito posições. Dez kits podem exigir dez capas e duas artes de conteúdo, reutilizando as técnicas por modelo, em vez de oitenta gerações. Isso depende de compatibilidade real, não é obrigação de sempre reutilizar.

## Revisão e conclusão

Consultar a situação de novo antes de executar; outro colaborador pode ter corrigido o produto. Preservar IDs, componentes, filhos, fotos e campos fora do escopo. Fazer plano, revisão e autorização aplicáveis. Um escritor por família; snapshot antes e releitura depois. Concluir catálogo na tag Revisão após a conferência; publicar anúncios é uma operação separada.
