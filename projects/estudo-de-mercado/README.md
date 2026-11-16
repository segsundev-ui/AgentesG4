# Motor e painel de precificação

Veja o [início rápido](../../docs/INICIO-RAPIDO.md) e a [documentação dos cálculos](../../docs/CALCULOS.md).

- `engine/pricing_spreadsheet.py`: cálculo atual e compatibilidade histórica.
- `engine/pricing_strategy.py`: ganho, margem, piso e sensibilidade.
- `calculate.py`: validação de produto e evidências; CLI sem rede e sem escrita ERP.
- `panel/`: interface local, pesquisa por API, propostas e operação Olist com revisão/autorização/releitura quando conectada.

Python 3.10 ou superior. Na raiz desta pasta, testes isolados:

```console
python -B -m unittest discover -s . -p "test_*.py"
python -B -m unittest discover -s panel -p "test_*.py"
```

Novos estudos: `commercial_default_pricing(channel)`, com ajuste direto zero e desconto previsto de 40% editável. Histórico: XLSX original e `motor_original.py` preservados. Não usar o divisor histórico /0,4 como preço comercial.

Os testes usam temporários e mocks de integração. Passar nos testes não comprova conexão atual, tarifas atuais, execução de agentes ou autorização para gravar na Olist.
