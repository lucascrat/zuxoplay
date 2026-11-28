# 🎬 Cortes Studio

Programa que roda no seu computador. Você coloca o corte do filme e ele devolve o vídeo
pronto para o Reels/Shorts/TikTok, com:

- formato vertical 1080×1920 (fundo desfocado, tela cheia ou barras pretas);
- legenda automática animada, com a palavra falada destacada;
- narrador com voz de IA em português, ou o seu próprio áudio gravado;
- som original e música de fundo baixos (20%), que abaixam sozinhos quando o narrador fala;
- título/gancho no topo, marca d'água com seu @, barra de progresso, zoom lento, cor cinematográfica;
- **opcional:** botão "✨ Escrever com IA". O Claude olha a cena, escreve a narração, o título e a
  legenda do post com hashtags. Também traduz as falas para legenda em português.

---

## Instalação (só na primeira vez)

### Windows
1. Instale o **Python 3.12**: https://www.python.org/downloads/release/python-3128/
   → baixe "Windows installer (64-bit)" e, na instalação, **marque "Add python.exe to PATH"**.
2. Extraia a pasta `cortes-studio` onde quiser (ex.: Documentos).
3. Dê dois cliques em **`INICIAR-WINDOWS.bat`**.
   Na primeira vez ele instala tudo sozinho (5 a 10 minutos). Nas próximas, abre em segundos.

### Mac / Linux
1. Instale o Python 3.12.
2. No Terminal, dentro da pasta: `./iniciar-mac-linux.sh`

O programa abre sozinho no navegador (http://127.0.0.1:7860). **Deixe a janela preta aberta**
enquanto usa, porque é ela que faz o trabalho. Para fechar o programa, feche essa janela.

> O FFmpeg (editor de vídeo) já vem junto. Não precisa instalar nada além do Python.

---

## Como usar

1. **Arraste o vídeo** para a área "Vídeo". Se quiser só um trecho, dê play, pause no ponto e
   clique no ⏱ de "Início" e de "Fim".
2. **Narração**
   - *Voz IA*: escreva o texto (ou clique em **✨ Escrever com IA**), escolha a voz e clique em ▶ Ouvir.
   - *Meu áudio*: envie um MP3/WAV gravado no celular.
3. **Áudio**: o som original já vem em 20%. Para usar música, clique em 🎵 e escolha um arquivo
   (YouTube Audio Library, Pixabay Music e Uppbeat têm músicas livres).
4. **Estilo**: ajuste legenda, título, @ e efeitos. A prévia no celular mostra como vai ficar.
   Clique em **💾 Salvar estilo como padrão** para não precisar configurar de novo.
5. Clique em **🎬 GERAR VÍDEO**. Quando terminar, aparece o vídeo pronto com os botões Baixar e Abrir pasta.

Os vídeos ficam na pasta **`VIDEOS-PRONTOS`**, dentro da pasta do programa.

---

## IA do Claude (opcional)

Para usar "Escrever com IA" e "Traduzir falas":
1. Crie uma conta em https://console.anthropic.com, adicione créditos e crie uma **API Key**.
2. No programa, clique em **⚙️ Configurações**, cole a chave e salve.

O custo é baixo, de alguns centavos por vídeo. A chave fica salva apenas no seu computador
(`dados/config.json`).

Sem a chave, tudo funciona normalmente: você só escreve o texto da narração por conta própria.

---

## Dúvidas comuns

- **A primeira legenda demora:** na primeira vez, o programa baixa o modelo de reconhecimento de voz
  (cerca de 460 MB no modo "Boa"). Depois fica rápido.
- **A voz não funciona:** a voz IA precisa de internet. Se a voz da Microsoft falhar, o programa usa
  uma voz reserva do Google automaticamente.
- **A narração ficou maior que o corte:** o programa congela o último quadro até a narração acabar.
  Se preferir, ative "Terminar o vídeo junto com a narração".
- **O vídeo ficou pesado ou a geração está lenta:** em Estilo → Exportar, escolha a qualidade "Rápida".
- **Deu erro:** clique em **Detalhes** na barra de baixo e me mande o texto.

## Aviso sobre direitos autorais
A música livre resolve só a parte da trilha. As **cenas dos filmes continuam tendo dono**.
Narração e comentário deixam o vídeo mais "transformativo", mas o Instagram ainda pode silenciar ou
remover o post. Use por sua conta e risco.

---
Fonte usada nas legendas: Anton (SIL Open Font License, veja `fonts/OFL-Anton.txt`).
