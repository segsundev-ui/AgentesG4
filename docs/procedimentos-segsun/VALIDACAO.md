# Validação da consolidação — 13/11/2026

- Catálogo: `python -m unittest discover -s scripts -q` na skill de catálogo: 86 testes, OK.
- Painel de precificação: `python -m unittest discover -s panel -q` no projeto de estudo: 213 testes, OK, um ignorado pela suíte.
- Total: 299 testes executados pelas suítes; um caso ignorado. Não houve teste de escrita real no ERP durante esta consolidação.
- Links locais dos documentos modulares conferidos; `git diff --check` sem erros.
- Arquivos alterados verificados para padrões literais de chaves/tokens. Configurações locais, dados de operação, credenciais e snapshots não incluídos no commit.
- Sincronização não migra a instalação local nem publica plugins. As referências de produção e as capacidades assistidas estão separadas dos recursos já disponíveis no painel.

Reproduzir com Python e dependências instaladas. O teste do catálogo neste computador utilizou configuração local ignorada pelo Git; outro computador precisa de configuração própria. Não copiar cofre DPAPI nem interpretar esta execução como validação da conta e dos fluxos de todos os futuros usuários.
