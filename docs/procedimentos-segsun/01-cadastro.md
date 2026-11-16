# Cadastro, atualização, kits e variações

## Entrada

Pedido em português, SKU ou lista de SKUs, tipo desejado, quantidades e referências opcionais. A descrição comercial deve ser texto legível; JSON fica na integração interna. Formulário deve permitir simples, kit, pai com variações e kit com variações, com campos e linhas por componente/filho.

## Procedimento

1. Confirmar conta Olist SegSun final 0160. Consultar SKU exato entre ativos e inativos. Se duplicado, confrontar IDs, estado e vínculos; nunca escolher só a primeira linha.
2. Se existe, oferecer atualização preservando ID, fotos, GTIN correto, fiscal, estoque, componentes e vínculos. Produto inativo permanece inativo salvo escolha explícita de ativação. Se não existe, oferecer criação na área de cadastro.
3. Organizar o texto do usuário em composição concreta. Kit de cinco conjuntos com central, capacitor e controle precisa explicitar cinco de cada componente quando essa composição foi confirmada. SKU de referência não é necessariamente SKU novo. Kit de fábrica vendido como uma unidade pode continuar simples.
4. Consultar cada componente e filho. Faltante pode ser criado no plano autorizado com identificação suficiente; não inventar versão, composição ou aplicação. Conversão de simples já existente em filho exige rota comprovada que preserve o vínculo, não duplicação por conveniência.
5. Preparar plano exato com IDs, campos alterados, preço base, lista, estoque/deposito e referências anexadas. Na precificação, separar aprovação da estratégia da aprovação operacional do plano. Não reaproveitar aprovação depois de mudar o plano.
6. Executar sequencialmente por script/API quando a rota é documentada e suportada. Revisão semântica usa Codex quando necessária. Snapshot e registro de tentativa precedem escrita; erro incerto exige conciliação por leitura.
7. Reler família inteira e conferir que pai não sobrescreveu atributos específicos dos filhos. Nunca desmontar um kit para mudar nome, GTIN ou descrição.

## Campos e limites

Título até 60 caracteres; descrição conforme módulo de catálogo. Preço base novo pode ser R$ 0,01 quando autorizado; atualizações não mudam custo/base sem seleção explícita. Estoque opcional é saldo por depósito quando se usa balanço, não entrada adicional. Referência real/link acompanha SKU e opção até a produção visual.

V3: produto simples/kit usa endpoint de produto; filho existente pode exigir `/produtos/{pai}/variacoes/{filho}`. A documentação de criar novas variações não comprova capacidade de vincular simples existentes. Rotas e payloads devem ser conferidos na versão disponível. V2 pode ser usada quando atende à operação, sem confundir campos fiscais com unidade de venda.

## Saída

Relação organizada SKU principal → componentes/filhos e quantidades; plano, aprovação, antes/depois e recibo de releitura. Tag de encaminhamento para produção: **Descrição e foto**, preservando outros grupos. Não publicar anúncios como efeito colateral do cadastro.
