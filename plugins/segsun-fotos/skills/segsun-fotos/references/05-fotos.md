# Oito fotos por IA com produto real

Entrada: SKU exato, referência do estoque, foto atual ou fonte pública identificada, modelo/cor/versão e layout aprovado. EAN isolado não comprova imagem correta. Preservar geometria, bornes, cores, rótulo e acessórios. Inspecionar antes de gerar.

Cada arte nova usa image_gen integrada e referência real; um arquivo por imagem. Não trocar por desenhos/collages em código ou provedor externo sem pedido. Galeria normal: oito imagens; exceção de nove somente quando configurada, como a arte adicional de garantia solicitada para Wallbox. Preservar galerias IA já corretas, salvo substituição pedida.

## Layout SegSun

Capa: fundo branco, produto inteiro e frontal ou vista comprovada, sem escrita promocional sobreposta, preço, faixa, selo ou logo externo ao produto. Secundárias: branco, títulos azul-marinho, destaque vermelho/roxo, cartões cinza-claro e curvas inferiores com logo SegSun fiel. Referências Mobibox estão em `.agents/skills/segsun-catalogo-olist/assets/`; usar só o estilo, nunca copiar equipamento ou dados do Mobibox para outro produto.

Planejar identidade/capa, especificações, detalhes, aplicação, compatibilidade, instalação/segurança, benefícios e conteúdo. Ajustar temas ao produto; não desenhar faces desconhecidas. Não inserir medidas estimadas de embalagem na arte do produto. Inscrições físicas devem permanecer corretas, sem borrões que ocultem erro.

## Entrega e API

Inspecionar português, quantidade, rótulo, cor, recorte e conteúdo. Guardar prompt, referência, arquivo nativo, exportação e hash. Exportação JPEG RGB sem dados privados; exemplo existente usa 1200 × 1200. API de imagens Olist exige URLs acessíveis: hospedar somente artes autorizadas, importar e conferir URLs internas e bytes. Arquivo JSON é manifesto/plano, não a imagem; fotos são PNG/JPEG.

Escrever galeria em ordem; reler oito arquivos e comparar hashes. Preservar originais e conteúdo de componentes. Cota indisponível gera pendência concreta e permite avançar trabalhos independentes; não alegar geração concluída.
