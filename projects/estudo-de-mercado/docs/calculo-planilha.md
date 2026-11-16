# Contrato de cálculo entregue

Leia [Fórmulas de precificação SegSun](../../../docs/CALCULOS.md).

API canônica: `validate_pricing`, `evaluate_pricing`, `commercial_default_pricing` e `promotion_discount` em `engine/pricing_spreadsheet.py`. Resultado em `spreadsheet_pricing`.

Novos perfis incluem `promotion_discount_pct` entre 0 e menos de 100 e `adjustment_pct=0`. A validação recusa um desconto comercial combinado com ajuste direto diferente de zero. O perfil literal permanece `spreadsheet-d12/v1` por compatibilidade; a versão da implementação é `spreadsheet-finalizada/v2-commercial`.

Taxas: seis chaves explícitas `commission`, `taxes`, `profit`, `ads`, `affiliates`, `packaging`. Percentuais em pontos percentuais no JSON (12 significa 12%), não frações. Números finitos, sem booleanos. Taxas desativadas continuam validadas e são normalizadas para zero. Cópias independentes, sem alteração do input.

Frete: `shipping_mode=manual` exige `manual_shipping` não negativo e `manual_shipping_source`. Tabela exige `weight_kg` positivo e `weight_source`. `free_shipping` é booleano. `fixed_fee` é em reais e não negativo. Confira fontes, faixas e arredondamento no guia principal.

Campos comerciais: `calculated_price` é final, `commercial_list_price` é cheio, `calculated_gain` é ganho e `calculated_margin_pct` é a meta no cálculo bruto. `base_price` é saída histórica de comparação; não é preço base operacional Olist. Nunca encaminhá-lo automaticamente ao cadastro.

Compatibilidade: `default_pricing` e `adjusted_price` preservam testes e estudos históricos. Nunca confundir sua multiplicação direta com promoção. `recommended_price=null`, `economics_validated=false`, `approval_ready=false`, `write_enabled=false` continuam sinalizando que simulação não é aprovação operacional.
