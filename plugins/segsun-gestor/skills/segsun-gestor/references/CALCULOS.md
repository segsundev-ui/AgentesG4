# Fórmulas de precificação SegSun

## Os três valores

**Custo** é o custo total da unidade comercial vendida. Para kit, é o conjunto completo, sem divisão silenciosa.

**Preço final** é o valor de venda após a promoção, antes de descontar as taxas e o frete do vendedor. É a base usada para calcular ganho e comparar com preços finais dos concorrentes.

**Preço cheio** é o valor de lista preparado para a promoção. Com desconto previsto `d`, em fração: `cheio = final/(1−d)`. O cliente paga `cheio×(1−d)`. Esta recomposição não adiciona lucro nem subsídio.

| Final desejado | Desconto | Cheio matemático | Final após desconto |
|---:|---:|---:|---:|
| R$ 300,00 | 0% | R$ 300,00 | R$ 300,00 |
| R$ 300,00 | 30% | R$ 428,5714… | R$ 300,00 antes do arredondamento |
| R$ 300,00 | 40% | R$ 500,00 | R$ 300,00 |

Somar 40% a R$ 300,00 produz R$ 420,00. Retirar 40% de R$ 420,00 produz R$ 252,00. Para retirar 40% e voltar a R$ 300,00, o aumento necessário é 66,6667%, obtido pela divisão por 0,60.

## Preço final e lucro

Se `C` é aquisição, `T` taxa fixa, `F` frete do vendedor, `e` soma das despesas percentuais e `m` lucro desejado como fração da venda:

```text
final = (C + T + F)/(1 − e − m)
ganho = final×(1 − e) − C − T − F
margem = ganho/final
equilíbrio com esse frete = (C + T + F)/(1 − e)
cheio = final/(1 − desconto/100)
```

Lucro desejado é meta, não uma despesa paga. Markup sobre custo é diferente de margem sobre venda. Comissão, impostos, anúncios, afiliados e embalagem são despesas percentuais neste modelo. Taxa fixa é em reais. Confira se embalagem não foi incluída também no custo.

Exemplo isolado: custo 100, frete manual 20, despesas 30%, lucro 5%. Final bruto = 120/0,65 = 184,615384…; final exibido R$ 184,62; ganho bruto R$ 9,230769…; margem 5%. Com promoção de 40%, cheio bruto R$ 307,692307…; cheio de lista com corte em centavos R$ 307,69.

## Por que aparecia −11%

O XLSX original possui `CÁLCULO!N14=11%` e `N15=D12×(1−N14)`: uma simulação histórica de desconto direto, independente do preço cheio `C12=D12/0,6`. O motor importou esse desconto como `adjustment_pct=-11`. O painel passou a exibir o mesmo campo como desconto de promoção, embora outras rotas continuassem multiplicando o preço por `(1+ajuste/100)`.

Na entrega revisada os campos são separados: `adjustment_pct=0` e `promotion_discount_pct=40`, editável. Novos estudos usam `commercial_default_pricing(channel)`. Perfis históricos continuam legíveis; a UI pede revisão antes de salvar o contrato comercial novo. Não trocar o sinal de −11 para +40 e chamar isso de recomposição.

## Frete de simulação

A implementação canônica desta entrega é `engine/pricing_spreadsheet.py`, versão `spreadsheet-finalizada/v2-commercial`. A tabela tem 30 faixas de peso e oito de preço. Limites inferiores de preço: 0, 19, 49, 79, 100, 120, 150 e 200 reais.

Peso embalado em kg: até 0,300 usa a primeira linha; acima de 0,300 a segunda; acima de 0,500 a terceira, seguindo os limites da tabela. A última faixa começa acima de 150 kg. Não confundir peso estimado com medição física.

Preço abaixo de R$ 19: frete = menor entre metade do preço e a primeira tarifa da linha. Se o frete grátis estiver marcado e o preço for menor que R$ 79, usa-se a quarta tarifa da linha. Nos demais casos usa-se a faixa do preço. Frete manual declarado substitui a tabela e dispensa peso. No modo tabela, frete manual vazio é permitido; peso embalado positivo é necessário.

O preço começa com `(C+T)/(1−e−m)`, e o motor estima frete e recalcula o preço três vezes. A planilha revisada mostra essas três iterações. É a regra implementada, não um algoritmo de convergência garantida. Tarifas e elegibilidade devem ser conferidas na operação real. Não se pesquisaram tarifas atuais nesta revisão.

## Arredondamento e uso comercial

Python usa Decimal. Cálculos intermediários mantêm precisão; final, ganho e margem são apresentados com duas casas e arredondamento half-up. A lista usa corte para baixo em dois centavos decimais (`ROUND_DOWN`/`ROUNDDOWN`). A planilha calcula com a precisão numérica do Excel e remove resíduos binários arredondando o preço cheio a dez casas antes do corte em centavos. Isso evita, por exemplo, cortar um resultado matemático de R$ 4.520,00 para R$ 4.519,99 por uma fração residual de ponto flutuante. O valor efetivamente pago depois de aplicar o desconto à lista arredondada pode diferir em um centavo; a planilha exibe esse valor e a diferença. Conferir os centavos no plano exato antes da escrita.

Não aplicar promoção novamente a um preço que já veio cheio. Ganho não é calculado sobre o cheio. O preço base de cadastro e o preço comercial da lista são campos distintos.

## Arquivos de referência

- `planilhas/Precificacao-SegSun.xlsx`: calculadora comercial nova, com fórmulas, exemplo editável e tabela do motor entregue.
- `references/planilha-original.xlsx`: original histórico, incluído por autorização do gestor, com seus exemplos de produtos/custos. Possui desconto direto de 11% e divisores diferentes entre abas. O hash está em `references/PROVENIENCIA.md`. Usar a revisada para novos cálculos.
- `engine/motor_original.py`: motor histórico imutável, mantido para rastreabilidade e testes. Não é o preço comercial principal.
- A planilha chamada `Calculadora Finalizada.xlsx` é citada no código recebido, mas não estava nos arquivos versionados. A nova planilha reproduz o motor disponível; não foi alegada validação contra um arquivo ausente.

## Validações

Custo positivo, taxas individuais de 0 a menos de 100%, despesas+lucro abaixo de 100%, desconto de 0 a menos de 100%, frete e taxa fixa não negativos. Tabela requer peso positivo e fonte; frete manual requer fonte. Simulação não autoriza cadastrar, comprar, atualizar lista ou publicar anúncio.
