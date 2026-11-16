# Agente de catálogo SegSun

O painel consulta a tag **Descrição e foto** da Olist. A pessoa seleciona os SKUs e autoriza uma execução local. O Codex revisa as fichas e as galerias, trabalha uma família por vez e confirma a gravação por releitura antes de marcar **Revisão**. As referências visuais do Mobibox ficam em `assets/`.

## Instalação no Windows

1. Instale Python 3.10 ou superior e o Codex CLI. Entre no Codex pela sua conta.
2. Copie esta pasta para `%USERPROFILE%\.codex\skills\segsun-catalogo-olist`. Se já houver uma instalação, preserve o `config.json` e o diretório de estado antes de atualizá-la.
3. Para instalação nova, copie `config.example.json` para `config.json`. Ajuste os caminhos de Python, área de trabalho, referências, estado e credencial para o computador. Crie a pasta de trabalho. Mantenha estado, fotos de trabalho e credenciais fora do Git.
4. Instale as dependências com o Python configurado, usando `python -m pip install -r requirements.txt`.
5. Para configurar a integração, crie a credencial V2 protegida pelo Windows no caminho definido em `credential_file`. No PowerShell, use o comando abaixo e informe a chave no prompt seguro. A proteção é vinculada ao usuário Windows desta instalação.

   ```powershell
   $catalogConfig = Get-Content -Raw -Encoding UTF8 .\config.json | ConvertFrom-Json
   New-Item -ItemType Directory -Force (Split-Path -Parent $catalogConfig.credential_file) | Out-Null
   Read-Host 'Token Olist V2' -AsSecureString |
     ConvertFrom-SecureString |
     Set-Content -LiteralPath $catalogConfig.credential_file
   ```

6. Na pasta instalada, execute `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\open_catalog_dashboard.ps1`. Abra o painel em [127.0.0.1:8766](http://127.0.0.1:8766/?modo=manual).

A página de acesso na Plataforma Pos Venda fica em `/segsun-catalogo/index.html`. O serviço operacional fica no Windows, escuta apenas em `127.0.0.1` e usa a configuração dessa instalação. Para testar sem configuração real, execute `python -B scripts/verificar_catalogo.py` da raiz da entrega. O auxiliar cria configuração/estado temporários e usa mocks, sem consultar cofres ou ERP.
