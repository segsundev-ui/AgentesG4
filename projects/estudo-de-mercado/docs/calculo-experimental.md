# Cálculo experimental de contribuição

## Escopo e travas

Modelo **independente**, em `engine/study_experimental.py`, sem importar ou substituir `motor_original.py`. Não altera `calculate.py`, `panel/*`, UI, dados, skill ou tabelas históricas. Biblioteca padrão apenas; nenhuma instalação, acesso de rede, Olist ou credencial. As fixtures são **hipóteses sintéticas**, inclusive fontes e URLs (hosts reais usados apenas como fixtures sintáticas, sem consulta); não comprovam tarifas, custos de ERP ou páginas reais.

O resultado mantém SEMPRE:

- `version = "study-experimental/v2"`
- `recommended_price = null`
- `economics_validated = false`
- `approval_ready = false`
- `write_enabled = false`
- `confidence = "baixa"`: declarações de fonte não equivalem à autenticação externa.

`status="scenario"` indica apenas ponto de equilíbrio aritmeticamente calculável; caso contrário, `pending`. Sugestão é um **intervalo para estudo**, não preço recomendado, aprovação ou integração automática. Este módulo não faz I/O e não modifica entradas.

### Mudança explícita de versão

A versão **v2** muda a semântica do v1: preços necessários usam CEILING, limites de compra usam FLOOR; identidades nome↔ID são unidas conservadoramente; host/rótulo precisam ser coerentes; ofertas exigem idade de até 48h, agregados exigem datas e auditoria de vendedores; saída inclui `source_ages` e divergência de composição em `assumptions`. Não é homologação da integração do chamador.

## Contradição histórica 0,4 versus 0,6

Inspeção read-only de `engine/motor_original.py`:

1. A docstring de `_preco_ml` descreve `MAX válidos / 0.6`, menciona `B12=0.4 => 1-0.4=0.6` e repete divisor `0.6`.
2. O comentário perto do cálculo afirma `PREÇO PROMOCIONAL = MAX(validados) / CÁLCULO!B12 (=0.4)`.
3. A expressão executada termina em `if False else bruto_valido / 0.4`. Portanto, o caminho efetivo usa **0,4**, não 0,6. `desconto_promo` não altera esse caminho.
4. Shopee possui cálculo separado que efetivamente usa divisor **0,6**.

Isso é uma divergência entre comentários e código, **não prova de qual fórmula está na planilha**. A inspeção não encontrou `.xlsx` no projeto nem nos anexos desta sessão. A alegação histórica de réplica exata no próprio motor não foi comprovada por um arquivo de planilha. Nenhum novo divisor foi escolhido; o modelo abaixo não usa nem 0,4 nem 0,6 como divisor histórico fixo.

## API pública exata

```python
validate_study_input(study: dict | None) -> dict | None
evaluate_study(item: dict, channel: str, market_reference: dict,
               reference_at: datetime | None) -> dict
seller_identity_keys(offers: list) -> list[str | None]
classify_offer_channel(offer: dict) -> str | None
```

Importação:

```python
from engine.study_experimental import (validate_study_input, evaluate_study,
                                       seller_identity_keys, classify_offer_channel)
```

`validate_study_input` retorna um novo dicionário normalizado (números em `Decimal`, datas em ISO com fuso), ou `None`. Não inventa valores para campos ausentes. `evaluate_study` retorna somente tipos compatíveis com JSON estrito. Valores malformados levantam `ValueError` com mensagem estática de campo, sem ecoar valores, URLs ou payloads. Dados simplesmente incompletos são aceitos como rascunho e listados em `missing`.

`reference_at` é fornecido pelo chamador como `datetime` com fuso. `None` não vira agora: sem referência temporal, despesas/composição não passam verificação documental. A função não consulta o relógio. As datas de `study` aceitam `datetime` com fuso ou texto ISO com fuso.

### Custo do item

- `item.cost`: custo informado, positivo, por **unidade comercial vendida**. Sempre prevalece.
- `item.erp_cost`: comparação opcional explícita. Não é obtido nem autenticado por este módulo.
- Datas opcionais explícitas `item.cost_recorded_at` e `item.erp_cost_observed_at` alimentam `source_ages`; nunca se usa a data do item como fallback do custo. Proveniência externa/ERP pertence ao chamador.
- `costs.manager` espelha `item.cost` (nome contratual, não autenticação da autoria do custo).
- `costs.erp` recebe somente `item.erp_cost`; ausência permanece `null`.
- Composição completa continua comparativa. Nunca substitui custo informado nem preenche `item.cost` ausente.
- `units_per_pack` não transforma custos; não há conversão implícita de unidade, caixa ou kit.

### Campo opcional `item.study`

| Campo | Formato e regra |
|---|---|
| `desired_margin` | Fração decimal, `0 <= valor < 1`; 0,20 significa 20% sobre receita, não markup. Ausência não assume 5%, 20% etc. |
| `positioning` | Texto opcional; necessário, não vazio, para liberar intervalo de estudo. É justificativa, não comando automático de selecionar mínimo/mediana/máximo. |
| `expenses` | Até 30 registros; campos abaixo. |
| `components` | Até 30 `{sku,title,quantity,unit_cost,source,observed_at}`. Quantidade positiva; custo unitário zero é incompleto, não custo zero comprovado. |
| `additional_costs` | Até 30 `{label,value,source,observed_at}`. `[]` declara explicitamente nenhum adicional; ausência não declara zero. |
| `net_weight_kg`, `shipping_weight_kg` | Positivos quando fornecidos; ausentes ficam desconhecidos. |
| `weight_source`, `weight_observed_at` | Proveniência declarada, sem autenticação. |
| `package_dimensions_cm` | Dicionário opcional `{height,width,length}`, positivos quando fornecidos. Componentes ausentes permanecem ausentes. |
| `dimensions_source`, `dimensions_observed_at` | Proveniência declarada, sem autenticação. |

Números aceitos: `int`, `float`, `Decimal`, **não bool nem texto numérico**; finitos, não negativos, no máximo `10^12`, até 18 casas decimais na representação (limites defensivos, sem truncamento silencioso). Quantidades/pesos/dimensões/custos de item exigem valor positivo. Textos até 500 caracteres; canal até 80. Listas maiores e tipos inválidos são rejeitados. Campos desconhecidos são ignorados pela whitelist: por exemplo, `bands` nunca vira tarifa. A validação não modifica o dicionário original.

### Despesas obrigatórias para economia

Sete códigos **únicos**:

`commission`, `taxes`, `ads`, `affiliates`, `packaging`, `seller_shipping`, `fixed_fee`.

Cada registro tem:

```python
{
    "code": "commission",
    "basis": "percent",   # ou "fixed"
    "value": 0.20,
    "source": "Hipótese sintética explicitamente declarada, não tarifa real",
    "observed_at": "2026-10-30T12:00:00+00:00",
    "valid_from": "2026-10-01T00:00:00+00:00",
    "valid_until": "2026-11-30T23:59:59+00:00",
    "hypothesis": True
}
```

- Zero só conta quando **explicitamente informado com documentação completa**.
- `basis` é `percent` ou `fixed`. Percentuais individuais `>=1` são rejeitados; soma de percentuais pode inviabilizar a fórmula e bloquear seus resultados.
- Frete vendedor `seller_shipping` **não pode ser percentual**; não há cálculo por faixa de preço/peso neste modelo.
- Fonte não vazia, observação, início/fim de vigência e hipótese bool explícita são necessários. Vigência inclui os extremos. Datas invertidas são inválidas; fontes/datas ausentes, observação futura ou vigência expirada bloqueiam métricas econômicas, mesmo em hipóteses.
- `hypothesis=True` com documentação completa permite cenário **rotulado não validado**. `False` não confere autenticação nem muda travas.
- Sem todas as sete despesas completas: `break_even_price`, `target_margin_price`, `suggested_study_range` e `max_purchase_cost_range` são `null`.
- Sem margem: apenas ponto de equilíbrio é possível; preço alvo, compra máxima e sugestão ficam `null`.

### Peso não é frete

Ausência de peso, fonte de peso ou dimensões é sinalizada em `missing`, mas **não impede a aritmética se frete vendedor fixo está explicitamente documentado e vigente**, inclusive zero explícito. Não se inventa frete grátis, peso-padrão, frete por tabela ou peso volumétrico. Informar peso sozinho jamais substitui a despesa `seller_shipping`. A fonte de peso pode continuar desconhecida mesmo que o cenário aritmético seja calculável; nenhum resultado é validado operacionalmente.

### Composição de custo

`components_total = sum(quantity * unit_cost)`; `additional_total = sum(value)`; `computed_cost` é a soma dos dois **apenas se completa**.

Composição completa requer ao menos um componente, todos os componentes com SKU, título, quantidade/custo positivo, fonte e observação não futura; adicionais explicitamente informados (`[]` é aceito) e documentados quando existem. Não há subtotal inventado para registros incompletos: o total daquela seção fica `null`, não zero. Adicionais explicitamente zerados e documentados são aceitos. Ausência de composição é apenas limitação comparativa, não bloqueio do custo informado.

Exemplo sintético: `2 * 10,76 + 3,16 = 24,68`; custo informado 30 continua 30, mesmo com `units_per_pack=12`. Custo gestor 350 continua 350 frente a ERP sintético 398,75. Quando a composição **completa** diverge do gestor, gera assumption explícita, comparando valores Decimal antes do arredondamento descritivo. Nunca inventa extras para fechar a diferença; composição incompleta não gera uma divergência presumida.

### Idades financeiras e datas futuras

`source_ages` é um mapa por campo: custo gestor/ERP, peso/dimensões e observação de cada despesa, componente e adicional. Cada registro tem `observed_at`, `age_hours` (fracionária, negativa se futura), `state` (`observed`, `future`, `invalid`, `missing` ou `reference_missing`) e `refresh_policy=null`. Não consulta relógio, rede ou fonte externa.

**Não há política de atualização financeira definida**: idade antiga é informação, não vencimento inventado. Uma despesa observada há 900 dias ainda permite cenário se a fonte, a observação não futura e `valid_from/valid_until` cobrirem a referência; isso não autentica nem declara automaticamente inválida uma taxa legal antiga. Custo e componentes antigos são sinalizados pela idade, não invalidados por um limite arbitrário de 48h. A janela de 48h é exclusiva do mercado.

Despesas/componentes/adicionais futuros continuam documentalmente incompletos pelas regras anteriores. Datas futuras ou inválidas de custo/peso/dimensões são sinalizadas em `missing` e `assumptions`. As datas opcionais do custo não substituem o valor do gestor nem bloqueiam por si só sua aritmética hipotética; não há afirmação de custo temporalmente validado. Datas ausentes permanecem ausentes no mapa, sem fallback ou política automática.

## Contrato da referência de mercado para integração

**Nunca** usa `bands`, snippet, mediana global histórica ou estatística sem identificação de canal. Consome `market_reference['channel_groups']` quando presente; se não presente, só aceita grupo único explicitamente `channel == channel` atual.

Formato preferido com ofertas:

```python
{
  "channel_groups": {
    "ML_CLASSICO": {
      "offers": [
        {"seller": "A", "price": 100, "marketplace": "Mercado Livre",
         "title": "Produto sintético", "match_reason": "Mesma unidade comercial sintética",
         "url": "https://produto.mercadolivre.com.br/oferta-sintetica",
         "source_type": "pagina", "matched": True, "comparable": True,
         "available": True, "conditional": False,
         "observed_at": "2026-10-30T12:00:00+00:00"},
        # Segunda oferta de vendedor independente obrigatório para intervalo.
      ]
    }
  }
}
```

Também aceita `strong_offers` em lugar de `offers`, e lista de grupos com `channel`; grupos duplicados na lista bloqueiam. Campo opcional `channel` na oferta não pode divergir do canal atual. Um grupo sob chave de canal é uma declaração explícita de escopo feita pelo integrador; não se reinterpreta loja varejista como ML.

- `ML_CLASSICO`/`ML_PREMIUM` aceitam rótulo coerente `Mercado Livre`, `mercado_livre`, `mercadolivre` ou `ML`, **e** host exatamente `mercadolivre.com.br` ou subdomínio genuíno desse domínio. Substring enganosa, domínio terminado em outro sufixo, host Amazon com rótulo ML e host ML com rótulo Shopee são rejeitados. Não são inferidos domínios estrangeiros Mercadolibre.
- `SHOPEE_V2` aceita `Shopee` com host `shopee.com.br`/subdomínio; Amazon nunca vira Shopee. Não há distinção sintática de tipo de anúncio entre ML clássico/premium: é uma limitação comparativa, não tarifa inferida.
- Para outro canal, marketplace da oferta deve coincidir com `group.marketplace` quando declarado, ou com o próprio nome do canal normalizado. Assim, `VAREJISTA` não admite preços ML.
- Fonte `pagina`, disponibilidade, incondicionalidade, match e comparabilidade precisam ser explícitos. HTTPS sem credenciais, título, justificativa e observação com fuso são obrigatórios, com `0 <= reference_at - observed_at <= 48h` (extremos inclusivos). Sem referência temporal, não há mercado, inclusive no uso direto de `evaluate_study`. URL não é consultada; a verificação real pertence ao coletor.
- `seller_identity_keys(offers)` retorna uma lista de chaves `str|None` **alinhada à lista original**, sem alterar entradas. `seller_id`, quando a chave está presente, só é válido como string não vazia de até 500 caracteres; int/bool/lista/None/vazio/excesso retornam `None`, sem fallback para nome. Ausência da chave permite nome válido; ID válido sem nome também identifica vendedor.
- A normalização usa Unicode NFKC, espaços compactados e casefold (incluindo IDs, conservadoramente). Um grafo une nomes↔IDs transitivamente: ID 1 com nome X e nome X sem ID têm **um** voto; nomes compartilhados por IDs diferentes são tratados como ambíguos e unidos, jamais como prova de independência. Chaves prefixadas `id:`/`name:` são determinísticas e locais ao conjunto; não são IDs jurídicos globais. O chamador deve usar o mesmo conjunto de ofertas por grupo para evitar mudança de escopo/namespace.
- No mínimo dois componentes de identidade distintos para mercado. Verificação de independência jurídica, lojas com nomes distintos e unidade comercial comparável cabe ao coletor: nomes diferentes **não provam** independência legal.
- Um voto por vendedor: mediana de seus anúncios; mínimo, máximo e mediana são calculados sobre esses votos. Frete comprador não é somado nem confundido com frete vendedor.

### Classificador público compartilhado com o chamador

`classify_offer_channel(offer)` retorna apenas `mercado_livre`, `outras_plataformas`, `lojas_proprias` ou `None`. Rejeita HTTPS inválido/credenciais e conflito entre host e rótulo, inclusive host de plataforma reconhecida com rótulo de outra plataforma/loja. Reconhece hosts genuínos Mercado Livre, Shopee, Amazon (`amazon.com.br`/`amazon.com`) e Magalu (`magazineluiza.com.br`/`magalu.com`). Plataformas com host desconhecido e rótulo específico reconhecido são rejeitadas. Rótulos genéricos `outras plataformas`/`marketplace` em host não reconhecido permanecem outras plataformas; demais rótulos não vazios em host não reconhecido são lojas próprias, sem autenticação.

**Shopee e Amazon retornam ambas `outras_plataformas`**, mas a função não modifica nem elimina os respectivos rótulos e hosts de origem: o pai precisa separar **Shopee dentro desse grupo**, pelo par rótulo/host genuíno, antes de fornecer `SHOPEE_V2`. Nunca deve usar todo `outras_plataformas` como mercado Shopee. O filtro direto também confere o rótulo Shopee. O pai deve usar `seller_identity_keys` no conjunto de ofertas original para derivar um voto por vendedor, não `seller_id or seller` isolado. Nenhum ajuste em `calculate.py` é feito por este módulo.

### Agregados atestados

Alternativa agregada para o integrador, que **deve garantir** os mesmos filtros, sem mistura de varejistas ou canais:

```python
{
  "channel_groups": {
    "ML_CLASSICO": {
      "strong": True, "comparable": True, "corroborated": True,
      "observed_at": "2026-10-30T12:00:00+00:00",
      "ref_time": "2026-10-31T21:25:00+00:00",
      "seller_audit": [{"seller_id": "id-A", "seller": "A"}, {"seller": "B"}],
      "item_price_only": {
        "min_price": 100, "max_price": 120, "median_price": 110,
        "distinct_sellers": 2
      }
    }
  }
}
```

Todas as três afirmações são obrigatórias; contagem de vendedores inteira `>=2`, valores positivos e `min <= median <= max`. `observed_at` é a observação **mais antiga** das ofertas elegíveis representadas no agregado, com fuso e dentro de 48h; `ref_time` com fuso deve coincidir com o `reference_at` fornecido ao avaliar. Sem essas datas válidas não se habilita mercado. `seller_audit` é uma lista não vazia de registros de identidade (`seller_id`/`seller`), referente aos vendedores usados nos votos agregados: todos precisam produzir chave válida, e a contagem distinta após união nome↔ID deve ser exatamente a declarada. Nome com e sem ID não corrobora sozinho. Auditoria ausente ou identidade inválida bloqueia, mesmo com flags true. O chamador atesta a origem/idade do resumo e os filtros de comparabilidade; identidades declaradas não são autenticação e o módulo não reconstrói preços ausentes. `distinct_sellers_strong` no grupo é alternativa à contagem em `item_price_only`. A referência antiga, sem `max_price` ou essas afirmações explícitas, **não libera** o cenário de mercado. Agregados são atestações do integrador, não nova autenticação neste módulo.

Sem mercado suficiente: faixa `{min:null,max:null,median:null,distinct_sellers:0 ou 1,channel:...}`; equilíbrio/alvo ainda podem ser calculados com despesas suficientes, mas sugestão/compra máxima não.

## Fórmulas e diagnóstico

Todas as operações econômicas usam `Decimal` (contextos internos de 80 dígitos nos cálculos); taxas são frações sobre preço de venda. Seja `C=item.cost`, `F=soma despesas fixed`, `T=soma despesas percent`, `M=desired_margin`:

```text
ponto_equilíbrio = (C + F) / (1 - T)
preço_alvo      = (C + F) / (1 - T - M)
compra_máxima(p)= p * (1 - T - M) - F
```

Sem divisor positivo não há preço calculável. Compra máxima negativa é **preservada**, sem clamp; limites são ordenados mesmo quando o coeficiente é negativo. Denominador de equilíbrio não positivo produz `taxas_inviabilizam_ponto_equilibrio`; denominador alvo não positivo produz `margem_nao_atendida_no_cenario` e alvo `null`.

Se preço alvo excede máximo de mercado: `diagnosis="margem_nao_atendida_no_cenario"`, sugestão `null`, sem sentença definitiva de não vender. Compra máxima permanece um limite do cenário quando calculável.

Só existe sugestão com custo + despesas completas + margem explícita + mercado forte do canal com dois vendedores + posicionamento não vazio. O intervalo econômico bruto é `[max(preço_alvo, mercado.min), mercado.max]`: não escolhe um preço, estratégia ou posicionamento.

- `break_even_price`, `target_margin_price` e `suggested_study_range.min`: `ROUND_CEILING` ao centavo (preços necessários nunca abaixo do valor calculado).
- Ambos os limites de `max_purchase_cost_range`: `ROUND_FLOOR` ao centavo, **inclusive negativos** (nunca compra acima do teto calculado).
- `suggested_study_range.max`: FLOOR do limite de mercado, para não propor preço acima dele. Se não houver preço em centavos no intervalo (`min > max` após direções conservadoras), não há sugestão.
- Valores **descritivos** (`effective_cost`, `costs`, composição e `market_range`) preservam `ROUND_HALF_UP`. Não devem ser reutilizados como piso/teto aritmético. A aritmética usa Decimals exatos antes da apresentação.
- Saída JSON numérica continua em floats. Em magnitudes extremas sem resolução de centavo, a conversão de preço/teto é ajustada ao próximo float conservador se a serialização decimal cair do lado inseguro; não se promete resolução de centavo em floats enormes. No domínio usual, o arredondamento é ao centavo. Valores descritivos não recebem esse ajuste direcional.

Exemplos manuais sintéticos:

| Caso | Resultado |
|---|---|
| C=50; T=0,20; F=10; M=0,20; mercado 100–120 | Equilíbrio 75; alvo 100; compra máxima 50–62; estudo 100–120. |
| C=350 (ERP=398,75); T=0,20; F=10; M=0,20; mercado 500–700 | Equilíbrio 450; alvo 600; estudo 600–700; ERP não prevalece. |
| C=10; T=0,20; F=100; M=0,20; mercado 100–120 | Alvo 183,34; margem não atendida; compra máxima -40 a -28; sem sugestão. |
| C=10,004; T=0; F=0; M=0; mercado 10,004–10,05 | Equilíbrio/alvo/mínimo de estudo 10,01; custo e mínimo descritivo 10,00. |
| T=0; F=0; M=0,50; mercado 10,01–10,05 | Compra exata 5,005–5,025; teto conservador 5,00–5,02. |
| T=0; F=10; M=0,50; mercado 10,01–10,05 | Compra exata -4,995 a -4,975; FLOOR -5,00 a -4,98. |

## Resultado estável

Chaves: `version`, `status`, `effective_cost`, `cost_composition` (`components`, `components_total`, `additional_total`, `computed_cost`, `complete`, `source_note`), `costs` (`manager`, `erp`, `composition`), `break_even_price`, `target_margin_price`, `market_range` (`min`,`max`,`median`,`distinct_sellers`,`channel`), `suggested_study_range`, `max_purchase_cost_range`, `desired_margin`, `source_ages`, `assumptions`, `missing`, `confidence`, `diagnosis`, `expenses` e as quatro travas iniciais.

`missing` distingue lacunas documentais/econômicas das lacunas comparativas/logísticas; não significa que toda lacuna bloqueie toda métrica. `assumptions` explica hipóteses, prioridade do custo informado e condição de frete fixo. Não há demanda, previsão de vendas, lucro real, recomendação de compra ou persistência automática.

## Verificação

```bash
python -B -m unittest test_study_experimental -v
```

A suíte inclui os casos anteriores e as fronteiras Decimal 10,004→10,01, 5,005→5,00, 5,025→5,02 e tetos negativos; propriedades conservadoras em grade de custos/taxas/margens/fixos; intervalo sem centavo possível; serialização direcional para preço muito grande; união transitiva nome↔ID e IDs inválidos; hosts genuínos/conflitantes, separação Shopee/Amazon; limite inclusivo de 48h no uso direto; datas e auditoria obrigatórias no agregado; fontes financeiras antigas com vigência válida, datas futuras e divergência exata de composição. As travas, fórmulas manuais, ausência de mutação e JSON estrito continuam testados.

A contagem e os resultados **realmente executados**, bem como hashes antes/depois e limites de integração concorrente, ficam no relatório da sessão de correção. Não se homologa aqui o código editado por outros agentes. Executar com `-B` evita criar caches no projeto.
