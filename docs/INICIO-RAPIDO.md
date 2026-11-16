# Como usar esta entrega

## Para calcular na planilha

Abra `planilhas/Precificacao-SegSun.xlsx`. As células azuis com fundo claro são entradas. Informe o custo da unidade comercial inteira, taxas, lucro e desconto previsto. Escolha frete manual ou tabela. Os dados iniciais são um exemplo, não um produto real.

A saída mostra final da venda, preço cheio da lista, ganho estimado e margem. A aba Frete contém as premissas da simulação, não uma garantia de tarifas atuais. Veja [as fórmulas](CALCULOS.md).

## Para usar os plugins

Veja [plugins/README.md](../plugins/README.md). Os ZIPs de `plugins/pacotes/` contêm um plugin cada. Use a importação de pacotes disponível no seu ambiente. Links privados da conta original não fazem parte do processo de instalação desta entrega.

Escolha Gestor para um lote, ou o módulo da tarefa. Os nove módulos cobrem descrições, fotos, kits, cadastro, preços, mercado, auditoria, conexões e gestão. Leia as capacidades reais do ambiente: os auxiliares de API precisam de Python, dependências e autenticação própria. Fotos novas dependem da ferramenta image_gen integrada.

## Para usar o painel local

Instale Python 3.10+. Na raiz desta pasta, execute:

```console
python -B projects/estudo-de-mercado/panel/launch.py --open
```

No Windows também é possível abrir `Abrir-Precificacao.cmd`. Esta entrega usa `http://127.0.0.1:50686/` para não reutilizar acidentalmente o painel de trabalho original. O servidor deve ficar ligado. Um clone novo começa sem estudos reais.

O modelo de configuração do painel é `panel/config.example.json`. Copie para `config.json` só na instalação local quando for habilitar as integrações; esse arquivo privado fica fora do Git. O [guia de APIs](CONFIGURAR-APIS.md) explica aplicativos e autorização.

As dependências opcionais das integrações estão nos arquivos `requirements.txt`. Autorizações Olist V2, Olist V3 e Mercado Livre são independentes e locais; consulte [integrações](procedimentos-segsun/08-integracoes.md). O cálculo em Python usa biblioteca padrão.

## Para compartilhar no GitHub

Crie um repositório e envie o conteúdo desta pasta a partir da raiz, incluindo `.agents`, `.codex`, `.gitignore`, fontes e ZIPs de plugins. Não envie `panel/data/`, configurações privadas, credenciais ou ambientes instalados. Não há `.git` da conta original nesta entrega.

Arquivos de trabalho criados depois devem seguir `.gitignore`. Configurar acesso ao GitHub não configura acesso aos plugins, contas ERP ou Mercado Livre. Esta entrega foi preparada localmente; nenhum upload foi feito.
