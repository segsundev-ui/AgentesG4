# Mercado Livre, Olist V2 e Olist V3

Guia de instalação sem credenciais. Endpoints e configurações conferidos com o código entregue e documentação oficial consultada em 16/11/2026. Disponibilidade de módulo, permissões e limites dependem da conta.

| Integração | Autenticação | Uso no nosso fluxo |
|---|---|---|
| Mercado Livre | Aplicativo OAuth, access/refresh token, PKCE no auxiliar local | Pesquisa por API, catálogo, ofertas e conferência da identidade do vendedor |
| Olist V2 | Token API da conta | Catálogo assistido: consultas, tags, fotos e campos de cadastro pelas rotas suportadas |
| Olist V3 | Aplicativo próprio, OAuth, access/refresh token | Consulta/ajuste/criação de produto suportados, variações e listas de preço no fluxo revisado |

Listas comerciais exatas: MELI CLASSICO e MELI PREMIUM. Escrever preço cheio aprovado, preservando os demais SKUs e exceções. Alterar preço base do produto não comprova alteração da lista. A possibilidade de fazer uma ação pela interface não comprova que a mesma rota API a aceite.

## Criar aplicativo Mercado Livre

Na área de desenvolvedores, criar ou reutilizar o aplicativo da integração, preencher os dados solicitados e cadastrar o Redirect URI HTTPS exato. Configurar somente os acessos necessários. Guardar App ID e Client Secret por meio seguro. Autorizar com a conta do vendedor pretendido, trocar o código no backend e conferir `/users/me`. Renovar tokens com o fluxo de refresh e persistir o novo refresh token.

Fontes: [criação de aplicativo](https://developers.mercadolivre.com.br/pt_br/api-docs-pt-br/crie-uma-aplicacao-no-mercado-livre) e [OAuth](https://developers.mercadolivre.com.br/pt_br/autenticacao-e-autorizacao).

### Auxiliar local desta entrega

`scripts/ml_oauth_local.py` recebe callback em `127.0.0.1:50687` e prepara uma origem HTTPS `.trycloudflare.com`, com caminho `/oauth/callback`. O código atual restringe a esse tipo de túnel. Ele não instala nem inicia o túnel. Outra hospedagem/callback exige adaptar o auxiliar e o aplicativo juntos; não basta trocar a URL em um JSON.

Configurar o cofre por prompt seguro:

```console
python -B scripts/configurar_app_oauth.py mercado-livre
python -B scripts/ml_oauth_local.py
```

Com o callback local ativo e o túnel HTTPS próprio configurado, preparar a sessão em outro terminal:

```console
python -B scripts/ml_oauth_local.py --configure-public https://SEU-TUNEL.trycloudflare.com
```

Cadastrar exatamente o Redirect URI retornado e concluir a autorização na conta correta. A URL da sessão contém estado de autorização: não colocá-la no Git. Túnel temporário pode expirar; gerar nova sessão se necessário. Login/autorização não escreve anúncios.

Conta pessoal, conta SegSun e aplicativo são identidades distintas. O aplicativo correto não comprova que o usuário autorizou a conta certa. A consulta pode retornar 403 mesmo com token válido, por permissão do recurso. Não contornar com scraping e não transformar preço de catálogo em oferta equivalente confirmada.

## Configurar Olist V2

Na conta ERP, instalar/habilitar a extensão Token API e localizar o token nas configurações de e-commerce. V2 utiliza o parâmetro `token` nas chamadas; não é o mesmo segredo de OAuth V3. A [documentação oficial de geração do token](https://api-docs.erp.olist.com/api-v2/gerar-token) explica o caminho atual.

Nesta entrega, a skill `.agents/skills/segsun-catalogo-olist` contém `config.example.json`. Copiar para `config.json` na instalação local e ajustar caminhos de Python, trabalho, estado e cofre. O token fica em arquivo DPAPI próprio do usuário Windows, fora do repositório. As instruções de proteção estão no README da skill. `scripts/run_olist.ps1 doctor`, dentro da skill instalada, confere a conexão sem imprimir a credencial. Não copiar o cofre de outro computador.

O código V2 trabalha com rotas como `produto.obter.php` e `produto.alterar.php`, conforme o adaptador `catalog.py`. Atualização pode propagar campos para filhos; snapshot e releitura da família são obrigatórios. Payload e nomes de campos V2 não são intercambiáveis com V3.

## Criar aplicativo Olist V3

Na conta ERP, abrir Configurações → Geral → Aplicativos e criar ou reutilizar o aplicativo. Definir nome, URL de redirecionamento e permissões necessárias, incluindo Produtos, Informações da Conta e Listas de Preço quando aplicáveis. Obter Client ID e Client Secret após salvar. Concluir OAuth com usuário autorizado na conta. Alteração de permissões pode exigir nova autorização. Consulte [criação do aplicativo](https://api-docs.erp.olist.com/documentacao/comecando/criando-um-aplicativo) e [configuração no ERP](https://ajuda.olist.com/pt_BR/hubs-e-plataformas-via-api/aplicativos-api-v3-configuracoes-e-utilizacao).

### Auxiliar local desta entrega

```console
python -B scripts/configurar_app_oauth.py olist-v3
python -B scripts/olist_v3_oauth_local.py
```

O auxiliar atual usa `http://127.0.0.1:8787/callback`. Esse endereço precisa estar cadastrado e aceito no aplicativo; se a conta exigir outro callback, o código e a configuração precisam mudar juntos. O processo prepara a autorização, protege os tokens e aguarda o retorno. Também é possível usar o botão de autorização no painel depois do cofre configurado.

Base de API usada no adaptador: `https://api.tiny.com.br/public-api/v3`. O OAuth usa `https://accounts.tiny.com.br/realms/tiny/protocol/openid-connect/`. O adaptador renova o token sob trava de concorrência e verifica `/info`. A verificação está configurada para a conta SegSun; outro negócio exige mudar a identidade esperada deliberadamente, sem remover a guarda.

Módulos principais: `panel/olist_api.py`, `olist_execution.py` e `olist_list_price.py`. O fluxo de lista consulta `/listas-precos`, encontra nome e ID, prepara alteração e confere o resultado. O escritor usa o contrato de rota disponível; não presumir suporte a produto inexistente ou conversão de simples em filho. Novo cadastro, preço, tag e lista precisam ser conferidos separadamente.

## Configurações e segredos

O formulário de referência está em `configuracoes/integracoes.example.json`. É um mapa de campos para a instalação, não é lido automaticamente pelos adaptadores. Os prompts de `configurar_app_oauth.py` alimentam os cofres corretos. Nenhum segredo deve ser inserido no exemplo versionado.

| Item | Local desta implementação Windows |
|---|---|
| App/tokens ML protegidos | `%LOCALAPPDATA%/SegSun/MercadoLivre/` |
| App/tokens V3 protegidos | `%LOCALAPPDATA%/SegSun/OlistV3/` |
| Token V2 protegido | Caminho `credential_file` da skill instalada |
| Dados e diários operacionais | Diretórios locais ignorados pelo Git |

DPAPI depende do usuário Windows. Linux/nuvem exigem outro cofre/adaptador; não exportar segredos para tornar um clone pronto para produção. A conexão deve ser feita por cada instalação. Não colocar token, secret, código OAuth, URL de callback com código, logs de autenticação ou dumps de produtos nos pacotes.

## Confirmar conexão e diagnosticar

Confirmar conta e horário em resposta real, depois fazer leitura inócua. Página inicial com HTTP 200 não comprova API autenticada. Token salvo não comprova permissão de produto/lista. Erro 401 exige revisar sessão/credencial/permissão; 403 exige revisar conta e acesso ao recurso; 429 exige respeitar o limite. Nenhuma dessas respostas autoriza repetir escrita incerta.

Separar leitura, preparação, revisão, autorização e execução. Não criar produto real para testar conexão. Após aprovação do plano exato, um escritor executa e o conferente relê. Publicação de anúncio continua fora desse fluxo.
