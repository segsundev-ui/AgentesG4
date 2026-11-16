# Resolução automática — orientação do gestor em 11/11/2026

O catálogo deve pesquisar, corrigir e continuar sem devolver ao gestor os campos vazios que pode resolver com a Olist ou com fontes públicas. Falta de vínculo com Mercado Livre, vídeo, Clip, GTIN ou medição no anúncio não bloqueia a produção do cadastro e das imagens. Essa verificação do canal continua registrada separadamente, sem alegar que foi concluída.

## Identificação e versão

Cruzar nome, marca, código do fabricante, tensão, modelo e composição com outros cadastros ativos e inativos, fotos e descrições da Olist, pastas locais e fontes oficiais. O SKU interno não precisa aparecer na internet. Quando os primeiros resultados forem insuficientes, ampliar a pesquisa pelo nome comercial, código e equivalentes. Preferir a versão mais recente comprovadamente correspondente ao produto identificado. Não substituir estoque de versão desconhecida por outra potência, Speed, Turbo ou outra carcaça apenas porque é nova.

Uma foto própria do estoque não é requisito quando a fonte pública do produto correto comprova a versão. Referências insuficientes não autorizam inventar a aparência; nesse caso continuar todas as correções independentes e descrever a contradição material específica.

## Dados fiscais vazios

O gestor autoriza copiar NCM e origem de um cadastro fiscalmente equivalente. Considerar função e tipo de mercadoria, não apenas marca ou categoria ampla. Preservar valores existentes. Se os primeiros similares estiverem vazios, ampliar a consulta. Nunca adotar um NCM universal para produtos diferentes.

Salvar o produto de referência lido na Olist em JSON. O plano deve conter `fiscal_reference` com `source: olist`, `authorized: true`, `sku`, `product_id`, `snapshot_file`, `sha256` dos bytes do snapshot e `equivalence_reason`. O valor preenchido precisa corresponder ao snapshot. A referência integra o hash da revisão e não depende de uma lista fixa de SKUs.

## Logística, descrição e garantia

Conferir peso líquido e bruto, embalagem e dimensões por SKU. Usar dados do fabricante, de equivalentes e dos componentes. Para kits, calcular as quantidades e o acondicionamento. Estimativas coerentes ficam nos campos logísticos, com memória de cálculo e origem registradas internamente. Não incluir estimativas nem avisos de aferição na descrição ou nas artes.

Aplicar a descrição completa de nove seções do padrão JoomPulse/SegSun. Benefícios em linhas próprias, aplicações explicadas, FAQ uniforme e conteúdo exato do conjunto. Títulos claros de até 60 caracteres, preservando os já aprovados quando corretos.

Consultar a garantia do fabricante. Usar o prazo confirmado e preservar garantias maiores comprovadas. Sem informação confirmada, a orientação comercial do gestor é 12 meses; não atribuir esse prazo à fábrica sem fonte. Campo de garantia e descrição devem concordar.

GTIN real existente deve ser preservado e pesquisado para a versão exata quando ausente. Código aleatório interno não é prova de atribuição de GTIN. Sua ausência não paralisa cadastro, logística ou imagens; registrar separadamente o requisito do canal.

## Oito fotos com reaproveitamento

Antes de gerar para kits, conferir as galerias dos avulsos e dos filhos correspondentes. Reutilizar artes técnicas que sejam da mesma versão e não afirmem quantidade incorreta. Excluir artes que prometam uma unidade quando o kit contém mais. Completar oito posições com capa adequada ao kit e demais artes compatíveis, sem gerar oito novas fotos por filho por rotina.

Kits pequenos: respeitar quantidade exata na capa. Capas representativas compartilhadas para grandes quantidades apenas conforme aprovação da família. A aparência do produto precisa ser real e comprovada, ainda que a composição seja gerada por IA. Preservar o layout SegSun aprovado. Novas artes usam image_gen com referência real.

## Continuação e conclusão

Não repetir o mesmo parecer e as mesmas buscas em três tentativas sem incorporar novas evidências. A próxima tentativa deve ler as anotações recentes e resolver a causa identificada. Uma etapa incompleta não apaga as etapas válidas já executadas. Não classificar uma gravação preparada como efetivamente enviada.

Terminar após revisão, gravação na Olist e releitura dos dados e imagens. Vínculos, IDs, SKUs, componentes, grades, preços e estoques permanecem preservados. Destino padrão: Revisão. Não publicar anúncios nesse fluxo.
