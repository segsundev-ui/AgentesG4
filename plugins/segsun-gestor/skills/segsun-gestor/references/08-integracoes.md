# Integrações e instalação

Olist V2 e V3 são conexões distintas. Validar identidade final 0160 antes de escrever. V3 usa OAuth; credenciais/tokens protegidos no computador e renovação sob controle de concorrência. Botão de conectar/reconectar deve mostrar estado real e permitir ao usuário concluir login. Não registrar segredo, callback com code ou token no Git. Callback configurado deve coincidir exatamente com o aplicativo.

Mercado Livre tem autorizações pessoais e SegSun: distinguir por identidade do vendedor retornada pela API, não apenas pelo Client ID. App correto não garante conta correta. Conta SegSun observada: seller_id 325213568, nickname SEGSUN. Não transferir autorização pessoal silenciosamente.

API-first para pesquisa e escrita suportada. Só fallback de navegador se autorizado/aplicável; o agente de preço foi orientado a informar falha API em vez de pesquisar páginas. Produção image_gen usa ferramenta integrada da conta, não consome automaticamente uma API externa paga. Codex CLI instalado e autenticado não garante que toda ferramenta integrada de imagem esteja disponível nele.

## Portabilidade

Repositório contém código e referências, não credenciais e estado operacional privado. Em outro PC: instalar dependências, configurar caminhos/portas, autorizar Olist/ML e validar conta antes de operar. DPAPI do Windows é vinculada ao usuário/máquina, não um segredo portável para servidor.

Painel hospedado em Render/Sites e banco Supabase não executam por si só Codex local. Ponte requer PC ligado, acordado e executor real autenticado. Instalação VPS/CLI depende de sessão, armazenamento, ferramentas e políticas de execução; não prometer funcionamento com computador desligado sem executor remoto comprovado.

Vídeos: distinguir link de vídeo do cadastro Olist, vídeo aceito por integração Shopee e Clips/galeria ML. Não supor que um campo será transmitido aos dois canais. Vídeo institucional genérico não deve ser anexado indiscriminadamente como demonstração de produto. Preservar cor/original na conversão e conferir requisitos atuais da plataforma antes de envio; publicação é ação separada autorizada.
