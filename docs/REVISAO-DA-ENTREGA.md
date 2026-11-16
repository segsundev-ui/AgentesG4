# Revisão da entrega — segunda conferência em 16/11/2026

## Escopo

Cópia selecionada do repositório SegSun preparada em pasta independente para envio pelo gestor. Inclui código de precificação/painel local, agentes, duas skills, nove plugins com fontes e ZIPs v1.0.1, padrões de operação, configurações de exemplo, guia de APIs e oito fotos reais de exemplo. Não houve upload GitHub, publicação de site ou atualização de plugins instalados nas contas.

O original XLSX foi incluído por autorização expressa do gestor, inclusive seus exemplos de produtos e custos. Seu SHA256 foi comparado com o original. A calculadora comercial revisada está separada em planilhas/. O histórico Git anterior, estados de operação, cofres, tokens, credenciais, caches e dependências instaladas não foram copiados.

## Problemas encontrados e tratamento

1. O ajuste histórico −11% era aplicado diretamente ao preço, enquanto a regra comercial atual pede recompor um preço cheio para depois retirar o desconto. Novo perfil comercial usa `adjustment_pct=0` e `promotion_discount_pct=40`, editável. Ganho e receita são calculados sobre o final; desconto monta apenas a lista. Compatibilidade histórica foi preservada e identificada.
2. O motor local tem tabela e regra de frete diferentes da versão antiga de nuvem. A paridade anterior falhou: num cenário sintético, local R$ 69,31 versus nuvem R$ 59,62. A aplicação antiga de nuvem foi excluída desta entrega; não foi apresentada como equivalente nem republicada.
3. A documentação antiga descrevia seleção MAX de candidatos, mas o motor atual implementa três estimativas sucessivas de frete. O guia e a planilha nova mostram a implementação efetiva. O arquivo denominado Calculadora Finalizada.xlsx não estava versionado, portanto não se alegou comparação com esse arquivo ausente.
4. O empacotador não incluía calculate.py nos auxiliares dos plugins. Ele foi acrescentado, junto dos suportes locais necessários. Arquivos de desenvolvimento sem utilidade no runtime foram retirados.
5. Caminhos absolutos de testes, manifesto de ZIP e referências antigas confundiam portabilidade. A entrega usa caminhos relativos e interpretador corrente nos testes afetados. O painel usa porta 50686 e começa sem estudos reais.
6. Os plugins foram reconstruídos com fontes atuais, caminhos relativos, hashes e data ZIP determinística. Cada um recebeu os guias de cálculos, padrões, APIs e galeria completa de oito fotos.
7. Por instrução explícita atual do gestor, foi documentado e implementado um preparador de numeração sintética para campo vazio no ERP. Há inventário, controle de duplicidade local, registro estável por SKU e origem não verificada; isso não atribui GTIN GS1 nem publica/valida anúncios. O escritor separado mantém prévia, autorização, diário e releitura. Não houve execução em produção.

## Correções da segunda conferência

- A planilha exigia peso mesmo no modo manual e frete manual mesmo no modo tabela. A validação foi corrigida para exigir apenas o dado da modalidade ativa, mantendo os demais campos obrigatórios.
- Um caso de ponto flutuante transformava o cheio matemático R$ 4.520,00 em R$ 4.519,99 ao cortar centavos. O XLSX remove o resíduo a dez casas antes do corte. O arquivo exportado foi reaberto e recalculado para confirmar a correção.
- Três caminhos de análise sem perfil salvo ainda usavam o default histórico de −11%. Eles agora usam o perfil comercial (ajuste zero e desconto previsto de 40%). Perfis antigos explicitamente salvos continuam preservados. Foi acrescentada uma regressão para estudo sem perfil.
- O README interno e parte do contrato da API apontavam a porta 8765 e o fluxo do G4. Foram atualizados para a entrega na porta 50686; o HTML legado sem referências foi retirado.
- A interface e o prompt afirmavam que toda credencial ML era pessoal. Agora exigem conferência da identidade da conta OAuth da instalação, sem atribuí-la à SegSun ou a uma pessoa por suposição.
- O verificador passou a conferir CRC, entradas duplicadas e correspondência completa de arquivos fonte/ZIP. Também rejeita o retorno do default histórico como fallback operacional. Arquivos intermediários de inspeção XLSX foram excluídos e incluídos no gitignore.

## Validações

| Conferência | Resultado |
|---|---|
| Motor, evidências e integração de cálculo | 160 testes Python aprovados |
| Painel e fluxo Olist com mocks/temporários | 214 testes: 213 aprovados e 1 ignorado por depender de acervo externo |
| Catálogo com configuração e estado temporários | 86 testes aprovados |
| Scripts GTIN e numeração interna | 8 testes aprovados |
| Interface, cartões, preço cheio e apresentação estratégica | 2 verificações Node aprovadas |
| Planilha revisada | 156 cenários do arquivo exportado/reaberto comparados ao motor Python; preços finais, cheios e ganhos coincidiram em centavos |
| Entradas inválidas na planilha | 10 casos inválidos bloqueados; frete manual sem peso e tabela sem frete manual aceitos |
| Fórmulas e visual da planilha | Sem erros na varredura de fórmulas; três abas renderizadas e inspecionadas |
| Plugins | 9 ZIPs validados: manifest, YAML, links, assets e fontes |
| Seleção de arquivos | Sintaxe Python, links locais, nomes privados e padrões conhecidos de credenciais conferidos pelo verificador |
| Original XLSX e motor histórico | Arquivos preservados; hashes de referência mantidos |

Total Python na segunda conferência: 468 testes executados em uma cópia limpa em outra pasta, 467 aprovados e 1 ignorado. Testes não usaram contas reais, cofres ou produtos de produção.

## Arquivos que irão para o GitHub

Foi feita uma seleção com um repositório Git temporário, sem criar .git ou alterar a pasta original. Os 542 arquivos da entrega estão elegíveis, incluindo as pastas ocultas .agents e .codex. Nove exemplos de arquivos privados/intermediários foram confirmados como ignorados pelo Git. A cópia usada nos testes foi formada exatamente por essa seleção.

Os nove ZIPs passaram por leitura completa e CRC. Os quatro runtimes de APIs importaram seus módulos e calcularam o exemplo comercial. Onze imagens únicas foram abertas e verificadas; não foi encontrado metadado GPS. Os dois XLSX não contêm macros nem vínculos externos de workbook. O maior arquivo tem aproximadamente 5,26 MB. A análise de sintaxe PowerShell e as verificações Node passaram.

A pasta original permanece sem alterações Git. Nenhum produto, preço, anúncio, credencial ou aplicativo real foi alterado nesta conferência. Os testes usam mocks e temporários. Os resultados da planilha são do motor de recálculo da ferramenta, não de uma sessão do Excel nativo.

## Reproduzir

Python 3.10+; PyYAML para validar pacotes. Executar na raiz da entrega:

```console
python -B -m unittest discover -s projects/estudo-de-mercado -p "test_*.py"
python -B -m unittest discover -s projects/estudo-de-mercado/panel -p "test_*.py"
python -B scripts/verificar_catalogo.py
python -B -m unittest discover -s scripts -p "test_*.py"
node scripts/test-panel-ui.cjs
node scripts/test-strategy-presentation.cjs
python -B scripts/validar_plugins_segsun.py
python -B scripts/verificar_entrega.py
```

Os testes da planilha foram feitos no motor de recálculo da ferramenta de planilhas, confrontados com Python, e não no Microsoft Excel nativo. Tarifas atuais não foram autenticadas. O guia de APIs foi conferido nas fontes oficiais, mas não foram criados aplicativos ou logins de produção nesta revisão. Importar os plugins em outro ambiente, disponibilizar image_gen e configurar credenciais próprias continuam sendo etapas da instalação.

A varredura de credenciais verifica padrões conhecidos e seleção de arquivos; não é uma garantia universal sobre qualquer texto futuro adicionado. Antes de compartilhar novos arquivos operacionais, respeitar .gitignore e revisar seu conteúdo.
