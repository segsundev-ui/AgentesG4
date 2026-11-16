# Inserção reutilizável de GTIN via Olist V3

Script: `scripts/olist_gtin_lote.py`. Usa o transporte autenticado existente, com credenciais protegidas fora do repositório. Não contém códigos dos lotes anteriores, IDs fixos ou geração de GTINs. Não publica anúncios nem modifica tags, preços, descrições, estoque ou composição de kits. Preserva inativos; suporta rota específica de filho quando `produtoPai` está identificado.

CSV UTF-8 com cabeçalhos `sku;gtin` (ou vírgula), valores como texto. Priorizar códigos atribuídos aos produtos. Por instrução explícita de 16/11/2026, campo vazio pode receber numeração sintética preparada por `scripts/gerar_identificador_erp.py`, com inventário e registro privado; registrar origem interna não verificada. Esse preenchimento ERP não valida atribuição GS1 nem publica anúncio. Faça uma cópia privada da relação SKU/GTIN original antes de operar. O script valida comprimento/dígito e repetições dentro do CSV, não comprova titularidade GS1 nem pesquisa automaticamente duplicatas no catálogo inteiro. Conferência de atribuição e colisões externas ao lote permanece na revisão.

## Uso no PowerShell

Executar a partir da raiz do repositório com Python configurado. Os caminhos abaixo são exemplos de arquivos privados que o operador fornecerá, não inclusos no Git.

```powershell
python scripts/olist_gtin_lote.py C:/Lotes/itens.csv --journal C:/Lotes/gtin-journals/lote-01
```

Esse primeiro comando consulta a conta SegSun, busca ativos e inativos e salva `plan.json`, sem gravar no ERP. Confira relação SKU → ID → GTIN e situação. Para trocar um GTIN preenchido por outro, a preparação exige `--replace-existing`; não apaga o existente silenciosamente.

Após aprovação do plano exato:

```powershell
python scripts/olist_gtin_lote.py C:/Lotes/itens.csv --journal C:/Lotes/gtin-journals/lote-01 --apply
```

Se houve interrupção ou resposta incerta, reutilize o mesmo diretório, sem apagar o journal:

```powershell
python scripts/olist_gtin_lote.py C:/Lotes/itens.csv --journal C:/Lotes/gtin-journals/lote-01 --reconcile
```

Conciliação só lê. Se a escrita chegou, confirma sem repetir. Se uma tentativa anterior não atingiu o valor esperado, interrompe para revisão em vez de reenviar. O plano não aceita CSV diferente na retomada. Trava de processo evita duas execuções simultâneas do mesmo lote. Alterações concorrentes em campos protegidos interrompem a operação. Em divergência, confira a família e resolva antes de prosseguir.

Guarde `plan.json`, `*-attempt.json`, respostas, releituras e `result.json` fora do Git: contêm dados do cadastro. Os testes de `scripts/test_olist_gtin_lote.py` usam transporte fictício, nunca a Olist real.
