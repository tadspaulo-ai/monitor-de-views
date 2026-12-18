"""Monitor de Views: le as estatisticas dos videos e os inscritos dos 7 canais
(Cortes Games, Ouvido Afiado, Sharp Ear Quiz, Ouvinte do Medo, American
Celebrities Story EN e BR e IINV3N) no YouTube e no TikTok, compara
com a rodada anterior e publica um relatorio em tabelas (comentario na issue #1,
que o GitHub manda por e-mail) e, opcionalmente, alertas por WhatsApp (CallMeBot).

Configuracao por variaveis de ambiente (segredos do GitHub Actions):
  YT_API_KEY                         -> chave da API do YouTube (vale para todos os canais)
  YT_CHANNEL                         -> @handle ou ID do canal Cortes Games
  YT_CHANNEL_OUVIDO, YT_CHANNEL_SHARP, YT_CHANNEL_TERROR,
  YT_CHANNEL_CELEB, YT_CHANNEL_CELEB_BR, YT_CHANNEL_IINV3N (opcionais; padrao = handles abaixo)
  TIKTOK_CLIENT_KEY, TIKTOK_CLIENT_SECRET
  TIKTOK_REFRESH_TOKEN               -> conta do TikTok do Cortes Games
  TIKTOK_REFRESH_TOKEN_OUVIDO        -> conta do TikTok do Ouvido Afiado
  TIKTOK_REFRESH_TOKEN_SHARP         -> conta do TikTok do Sharp Ear Quiz
  TIKTOK_REFRESH_TOKEN_TERROR        -> conta do TikTok do Ouvinte do Medo
  TIKTOK_REFRESH_TOKEN_CELEB         -> conta do TikTok do American Celebrities Story
  TIKTOK_REFRESH_TOKEN_CELEB_BR      -> conta do TikTok do American Celebrities Story BR
  TIKTOK_REFRESH_TOKEN_IINV3N        -> conta do TikTok do IINV3N
  GMAIL_USER, GMAIL_APP_PASSWORD, EMAIL_TO (opcional; padrao = GMAIL_USER)
  CALLMEBOT_PHONE, CALLMEBOT_APIKEY (opcional, WhatsApp)
  VIRAL_POR_HORA   (padrao 1000)  -> views ganhas em 1 hora para virar alerta
  MODO_RELATORIO   (padrao "sempre"; "alertas" = so envia quando houver alerta)
"""
import json
import os
import smtplib
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

ESTADO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "estado.json")
BRT = timezone(timedelta(hours=-3))
PLATAFORMAS = ("YouTube", "TikTok")

# Os canais. "yt_env"/"tt_env" = nome do segredo; "yt_padrao" = handle publico.
CANAIS = [
    {"nome": "Cortes Games", "yt_env": "YT_CHANNEL", "yt_padrao": None,
     "tt_env": "TIKTOK_REFRESH_TOKEN"},
    {"nome": "Ouvido Afiado", "yt_env": "YT_CHANNEL_OUVIDO", "yt_padrao": "@OuvidoAfiadoQuiz",
     "tt_env": "TIKTOK_REFRESH_TOKEN_OUVIDO"},
    {"nome": "Sharp Ear Quiz", "yt_env": "YT_CHANNEL_SHARP", "yt_padrao": "@SharpEarQuiz",
     "tt_env": "TIKTOK_REFRESH_TOKEN_SHARP"},
    {"nome": "Ouvinte do Medo", "yt_env": "YT_CHANNEL_TERROR", "yt_padrao": "UCL4PqAioN3IvtUgAnfO2PUQ",
     "tt_env": "TIKTOK_REFRESH_TOKEN_TERROR"},
    {"nome": "American Celebrities Story", "yt_env": "YT_CHANNEL_CELEB", "yt_padrao": "@AmericanCelebritiesStory",
     "tt_env": "TIKTOK_REFRESH_TOKEN_CELEB"},
    {"nome": "American Celebrities Story BR", "yt_env": "YT_CHANNEL_CELEB_BR", "yt_padrao": "@StoryAmericanCelebritiesBR",
     "tt_env": "TIKTOK_REFRESH_TOKEN_CELEB_BR"},
    {"nome": "IINV3N", "yt_env": "YT_CHANNEL_IINV3N", "yt_padrao": "UCizYlG3yLWRNB6yj-jstNbQ",
     "tt_env": "TIKTOK_REFRESH_TOKEN_IINV3N"},
]


def env(nome, padrao=None):
    valor = os.environ.get(nome, "").strip()
    return valor or padrao


def http_json(url, data=None, headers=None, metodo=None):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=metodo)
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


# ---------------------------------------------------------------- YouTube
def youtube_canal(api_key, canal, limite=500):
    """Devolve (videos, inscritos) de um canal do YouTube."""
    base = "https://www.googleapis.com/youtube/v3/"
    params = {"part": "contentDetails,statistics", "key": api_key}
    if canal.startswith("UC") and len(canal) == 24:
        params["id"] = canal
    else:
        params["forHandle"] = canal if canal.startswith("@") else "@" + canal
    dados = http_json(base + "channels?" + urllib.parse.urlencode(params))
    if not dados.get("items"):
        raise RuntimeError(f"canal nao encontrado: {canal}")
    item = dados["items"][0]
    uploads = item["contentDetails"]["relatedPlaylists"]["uploads"]
    est = item.get("statistics", {})
    inscritos = None if est.get("hiddenSubscriberCount") else int(est.get("subscriberCount", 0))

    ids, pagina = [], None
    while len(ids) < limite:
        p = {"part": "contentDetails", "playlistId": uploads, "maxResults": 50, "key": api_key}
        if pagina:
            p["pageToken"] = pagina
        try:
            resp = http_json(base + "playlistItems?" + urllib.parse.urlencode(p))
        except urllib.error.HTTPError as e:
            if e.code == 404 and not ids:  # canal sem nenhum video ainda
                break
            raise
        ids += [i["contentDetails"]["videoId"] for i in resp.get("items", [])]
        pagina = resp.get("nextPageToken")
        if not pagina:
            break

    videos = {}
    for i in range(0, len(ids), 50):
        p = {"part": "snippet,statistics", "id": ",".join(ids[i:i + 50]), "key": api_key}
        for v in http_json(base + "videos?" + urllib.parse.urlencode(p)).get("items", []):
            s = v.get("statistics", {})
            videos["yt:" + v["id"]] = {
                "plataforma": "YouTube",
                "titulo": v["snippet"]["title"],
                "url": f"https://youtu.be/{v['id']}",
                "views": int(s.get("viewCount", 0)),
                "curtidas": int(s.get("likeCount", 0)),
                "comentarios": int(s.get("commentCount", 0)),
            }
    return videos, inscritos


# ---------------------------------------------------------------- TikTok
def tiktok_access_token(client_key, client_secret, refresh_token):
    corpo = urllib.parse.urlencode({
        "client_key": client_key,
        "client_secret": client_secret,
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
    }).encode()
    resp = http_json("https://open.tiktokapis.com/v2/oauth/token/", data=corpo,
                     headers={"Content-Type": "application/x-www-form-urlencoded"})
    if "access_token" not in resp:
        raise RuntimeError(f"recusou o refresh token: {resp.get('error_description') or resp}")
    if resp.get("refresh_token") and resp["refresh_token"] != refresh_token:
        print("AVISO: o TikTok emitiu um novo refresh token; rode configurar.ps1 de novo se o TikTok parar.")
    return resp["access_token"]


def tiktok_checar(resp):
    erro = resp.get("error", {})
    if erro.get("code") not in (None, "ok"):
        raise RuntimeError(erro.get("message") or erro)
    return resp.get("data", {})


def tiktok_inscritos(access_token):
    url = "https://open.tiktokapis.com/v2/user/info/?fields=follower_count"
    dados = tiktok_checar(http_json(url, headers={"Authorization": "Bearer " + access_token}))
    return int(dados.get("user", {}).get("follower_count", 0))


def tiktok_videos(access_token, limite=500):
    campos = "id,title,video_description,share_url,view_count,like_count,comment_count,share_count"
    url = "https://open.tiktokapis.com/v2/video/list/?fields=" + campos
    videos, cursor = {}, None
    while len(videos) < limite:
        corpo = {"max_count": 20}
        if cursor:
            corpo["cursor"] = cursor
        dados = tiktok_checar(http_json(url, data=json.dumps(corpo).encode(), metodo="POST", headers={
            "Authorization": "Bearer " + access_token,
            "Content-Type": "application/json",
        }))
        for v in dados.get("videos", []):
            titulo = v.get("title") or v.get("video_description") or "(sem titulo)"
            videos["tt:" + v["id"]] = {
                "plataforma": "TikTok",
                "titulo": titulo.strip().splitlines()[0][:90],
                "url": v.get("share_url", ""),
                "views": int(v.get("view_count", 0)),
                "curtidas": int(v.get("like_count", 0)),
                "comentarios": int(v.get("comment_count", 0)),
                "compartilhamentos": int(v.get("share_count", 0)),
            }
        if not dados.get("has_more"):
            break
        cursor = dados.get("cursor")
    return videos


# ---------------------------------------------------------------- Coleta
def coletar():
    """Le todos os canais. Devolve (videos, inscritos, situacao, erros).
    situacao[(canal, plataforma)] = "ok" | "nao configurado" | "erro"."""
    videos, inscritos, situacao, erros = {}, {}, {}, []
    yt_key = env("YT_API_KEY")
    for c in CANAIS:
        nome = c["nome"]
        # YouTube
        canal_yt = env(c["yt_env"], c["yt_padrao"])
        if yt_key and canal_yt:
            try:
                vs, insc = youtube_canal(yt_key, canal_yt)
                for v in vs.values():
                    v["canal"] = nome
                videos.update(vs)
                inscritos[(nome, "YouTube")] = insc
                situacao[(nome, "YouTube")] = "ok"
            except Exception as e:  # noqa: BLE001
                situacao[(nome, "YouTube")] = "erro"
                erros.append(f"{nome} / YouTube: {e}")
        else:
            situacao[(nome, "YouTube")] = "nao configurado"
        # TikTok
        refresh = env(c["tt_env"])
        if refresh and env("TIKTOK_CLIENT_KEY") and env("TIKTOK_CLIENT_SECRET"):
            try:
                token = tiktok_access_token(env("TIKTOK_CLIENT_KEY"), env("TIKTOK_CLIENT_SECRET"), refresh)
                vs = tiktok_videos(token)
                for v in vs.values():
                    v["canal"] = nome
                videos.update(vs)
                situacao[(nome, "TikTok")] = "ok"
                try:
                    inscritos[(nome, "TikTok")] = tiktok_inscritos(token)
                except Exception as e:  # noqa: BLE001
                    erros.append(f"{nome} / TikTok (inscritos): {e}")
            except Exception as e:  # noqa: BLE001
                situacao[(nome, "TikTok")] = "erro"
                erros.append(f"{nome} / TikTok: {e}")
        else:
            situacao[(nome, "TikTok")] = "nao configurado"
    return videos, inscritos, situacao, erros


# ---------------------------------------------------------------- Historico de inscritos
def atualizar_historico_inscritos(historico, inscritos, hoje):
    """Guarda 1 numero por dia (o ultimo do dia) para cada canal/plataforma.
    historico = {"Canal|Plataforma": {"AAAA-MM-DD": n}}. Mantem ~13 meses."""
    dia = hoje.strftime("%Y-%m-%d")
    for (canal, plat), n in inscritos.items():
        if n is None:
            continue
        serie = historico.setdefault(f"{canal}|{plat}", {})
        serie[dia] = n
        for velho in sorted(serie)[:-400]:
            del serie[velho]
    return historico


def referencia_mes_anterior(historico, hoje):
    """Para cada canal/plataforma: (numero, data) do ultimo registro do mes anterior.
    Enquanto ainda nao existe registro do mes passado, usa o registro mais antigo
    que houver (a data vai junto, para o relatorio mostrar de quando e)."""
    inicio_mes = hoje.strftime("%Y-%m-01")
    refs = {}
    for chave, serie in historico.items():
        canal, plat = chave.split("|", 1)
        antes = [d for d in sorted(serie) if d < inicio_mes]
        dia = antes[-1] if antes else min(serie)
        refs[(canal, plat)] = (serie[dia], dia)
    return refs


def variacao(antes, agora):
    """Devolve (texto, sinal) da variacao percentual. sinal: 1 subiu, -1 caiu, 0 igual/sem base."""
    if antes is None or agora is None:
        return "—", 0
    if antes == 0:
        return ("—", 0) if agora == 0 else (f"+{fmt(agora)} (base 0)", 1)
    pct = (agora - antes) / antes * 100
    texto = ("0%" if pct == 0 else f"{pct:+.1f}%").replace(".", ",")
    return texto, (1 if pct > 0 else -1 if pct < 0 else 0)


def data_br(iso):
    return f"{iso[8:10]}/{iso[5:7]}/{iso[0:4]}"


# ---------------------------------------------------------------- Relatorio
def fmt(n):
    return "—" if n is None else f"{n:,}".replace(",", ".")


def celula(texto):
    return str(texto).replace("|", "\\|").replace("\n", " ")


def montar_relatorio(atuais, anteriores, inscritos, situacao, por_hora, erros, refs=None):
    refs = refs or {}
    agora = datetime.now(BRT).strftime("%d/%m/%Y %H:%M")
    for chave, v in atuais.items():
        antes = anteriores.get(chave, {}).get("views")
        v["ganho"] = v["views"] - antes if antes is not None else None

    subindo = sorted([v for v in atuais.values() if v["ganho"] and v["ganho"] >= por_hora],
                     key=lambda v: v["ganho"], reverse=True)

    aviso_sit = {"nao configurado": "_não configurado_", "erro": "_erro (veja abaixo)_"}
    linhas = [f"_Atualizado em {agora} (horário de Brasília)_", ""]

    for c in CANAIS:
        nome = c["nome"]
        linhas += [f"### Monitor de Views - {nome}", "",
                   "| Plataforma | # Vídeos (Quantidade) | View última hora | View total |",
                   "|:---:|:---:|:---:|:---:|"]
        destaques = []
        for plat in PLATAFORMAS:
            sit = situacao.get((nome, plat))
            if sit != "ok":
                linhas.append(f"| {plat} | {aviso_sit.get(sit, '—')} | — | — |")
                continue
            vs = [v for v in atuais.values() if v["canal"] == nome and v["plataforma"] == plat]
            ganhos = [v["ganho"] for v in vs if v["ganho"] is not None]
            ganho = sum(ganhos) if ganhos else None
            linhas.append(f"| {plat} | {fmt(len(vs))} | {fmt(ganho)} | {fmt(sum(v['views'] for v in vs))} |")
            if vs:
                # destaque = o que mais ganhou views na ultima hora (empate/sem dado: o mais visto)
                destaques.append(max(vs, key=lambda v: (v["ganho"] or 0, v["views"])))
        linhas.append("")
        if destaques:
            linhas += ["| Plataforma | Título vídeo | View última hora | View total | Likes |",
                       "|:---:|:---|:---:|:---:|:---:|"]
            for v in destaques:
                titulo = f"[{celula(v['titulo'])}]({v['url']})" if v["url"] else celula(v["titulo"])
                linhas.append(f"| {v['plataforma']} | {titulo} | {fmt(v['ganho'])} | "
                              f"{fmt(v['views'])} | {fmt(v['curtidas'])} |")
            linhas.append("")

    linhas += ["### Inscritos", "", "| Canal | Plataforma | Inscritos |", "|:---:|:---:|:---:|"]
    for c in CANAIS:
        for plat in PLATAFORMAS:
            chave = (c["nome"], plat)
            valor = fmt(inscritos[chave]) if chave in inscritos else aviso_sit.get(situacao.get(chave), "—")
            linhas.append(f"| {c['nome']} | {plat} | {valor} |")
    linhas.append("")

    linhas += ["### Inscritos - mês anterior x hoje", "",
               "| Canal | Plataforma | Mês anterior | Hoje | Variação |", "|:---:|:---:|:---:|:---:|:---:|"]
    for c in CANAIS:
        for plat in PLATAFORMAS:
            chave = (c["nome"], plat)
            antes, dia = refs.get(chave, (None, None))
            agora = inscritos.get(chave)
            txt, _ = variacao(antes, agora)
            antes_txt = f"{fmt(antes)} ({data_br(dia)})" if dia else "—"
            linhas.append(f"| {c['nome']} | {plat} | {antes_txt} | {fmt(agora)} | {txt} |")
    linhas.append("")

    if subindo:
        linhas.append(f"### 🔥 Viralizando agora (+{fmt(por_hora)} views/hora ou mais)")
        for v in subindo:
            linhas.append(f"- **{v['canal']} / {v['plataforma']}**: +{fmt(v['ganho'])}/h, "
                          f"{fmt(v['views'])} views — [{celula(v['titulo'])}]({v['url']})")
        linhas.append("")

    if any(v["ganho"] is None for v in atuais.values()):
        linhas.append("_— na coluna \"View última hora\" = vídeo novo no monitor; "
                      "a comparação aparece a partir da próxima hora._")
        linhas.append("")
    for e in erros:
        linhas.append(f"⚠️ **Problema:** {celula(e)}")

    assunto = f"🔥 {len(subindo)} vídeo(s) viralizando" if subindo else "Relatório de views"
    resumo_whats = None
    if subindo:
        partes = [f"[{v['canal']} / {v['plataforma']}] +{fmt(v['ganho'])}/h - {v['titulo'][:50]}"
                  for v in subindo[:5]]
        resumo_whats = "Monitor de Views: viralizando agora!\n" + "\n".join(partes)
    return assunto, "\n".join(linhas), bool(subindo), resumo_whats


# Visual do e-mail (estilos inline, que o Gmail respeita), no modelo da planilha do Paulo
AZUL_ESCURO, AZUL, BORDA = "#5b9bd5", "#9dc3e6", "#7f7f7f"
TD = f"border:1px solid {BORDA};padding:4px 10px;font-size:13px;"
TH = TD + f"background:{AZUL};font-weight:bold;text-align:center;"
TITULO = TD + f"background:{AZUL_ESCURO};font-weight:bold;text-align:center;font-size:14px;"
TABELA = "border-collapse:collapse;font-family:Arial,Helvetica,sans-serif;color:#000;margin:0 0 6px 0;"


def esc(texto):
    import html
    return html.escape(str(texto))


def tabela_html(titulo, cabecalho, linhas, larguras=None):
    n = len(cabecalho)
    partes = [f'<table style="{TABELA}" cellpadding="0" cellspacing="0">']
    if titulo:
        partes.append(f'<tr><td colspan="{n}" style="{TITULO}">{esc(titulo)}</td></tr>')
    partes.append("<tr>" + "".join(
        f'<td style="{TH}{("width:" + larguras[i] + ";") if larguras else ""}">{esc(c)}</td>'
        for i, c in enumerate(cabecalho)) + "</tr>")
    for linha in linhas:
        celulas = []
        for valor, alinhar in linha:
            celulas.append(f'<td style="{TD}text-align:{alinhar};">{valor}</td>')
        partes.append("<tr>" + "".join(celulas) + "</tr>")
    partes.append("</table>")
    return "".join(partes)


def montar_html(atuais, inscritos, situacao, por_hora, erros, refs=None):
    refs = refs or {}
    """Mesmo conteudo do relatorio em texto, em tabelas formatadas para o e-mail.
    Usa o campo "ganho" que montar_relatorio ja calculou em cada video."""
    agora = datetime.now(BRT).strftime("%d/%m/%Y %H:%M")
    aviso = {"nao configurado": "<i>não configurado</i>", "erro": "<i>erro (veja abaixo)</i>"}
    C, E = "center", "left"
    blocos = [f'<p style="font-family:Arial,Helvetica,sans-serif;font-size:12px;color:#555;">'
              f'Atualizado em {agora} (horário de Brasília)</p>']

    for c in CANAIS:
        nome = c["nome"]
        resumo, destaques = [], []
        for plat in PLATAFORMAS:
            sit = situacao.get((nome, plat))
            if sit != "ok":
                resumo.append([(plat, C), (aviso.get(sit, "—"), C), ("—", C), ("—", C)])
                continue
            vs = [v for v in atuais.values() if v["canal"] == nome and v["plataforma"] == plat]
            ganhos = [v["ganho"] for v in vs if v["ganho"] is not None]
            resumo.append([(plat, C), (fmt(len(vs)), C), (fmt(sum(ganhos) if ganhos else None), C),
                           (fmt(sum(v["views"] for v in vs)), C)])
            if vs:
                destaques.append(max(vs, key=lambda v: (v["ganho"] or 0, v["views"])))
        blocos.append(tabela_html(f"Monitor de Views - {nome}",
                                  ["Plataforma", "# Vídeos (Quantidade)", "View última hora", "View total"],
                                  resumo, ["110px", "200px", "130px", "110px"]))
        if destaques:
            linhas = []
            for v in destaques:
                titulo = esc(v["titulo"])
                if v["url"]:
                    titulo = f'<a href="{esc(v["url"])}" style="color:#000;text-decoration:none;">{titulo}</a>'
                linhas.append([(v["plataforma"], C), (titulo, E), (fmt(v["ganho"]), C),
                               (fmt(v["views"]), C), (fmt(v["curtidas"]), C)])
            blocos.append(tabela_html(None, ["Plataforma", "Título vídeo", "View última hora",
                                             "View total", "Likes"], linhas,
                                      ["110px", "420px", "130px", "110px", "60px"]))
        blocos.append("<br>")

    linhas = []
    for c in CANAIS:
        for plat in PLATAFORMAS:
            chave = (c["nome"], plat)
            valor = fmt(inscritos[chave]) if chave in inscritos else aviso.get(situacao.get(chave), "—")
            linhas.append([(esc(c["nome"]), C), (plat, C), (valor, C)])
    blocos.append(tabela_html(None, ["Canal", "Plataforma", "INSCRITO"], linhas,
                              ["160px", "160px", "110px"]))
    blocos.append("<br>")

    cores = {1: "#1e7b34", -1: "#c00000", 0: "#000"}
    fundos = {1: "#e2efda", -1: "#fbe2e2", 0: "#fff"}
    linhas = []
    for c in CANAIS:
        for plat in PLATAFORMAS:
            chave = (c["nome"], plat)
            antes, dia = refs.get(chave, (None, None))
            agora = inscritos.get(chave)
            txt, sinal = variacao(antes, agora)
            antes_txt = (f'{fmt(antes)} <span style="color:#777;font-size:11px;">({data_br(dia)})</span>'
                         if dia else "—")
            var_txt = (f'<span style="color:{cores[sinal]};font-weight:bold;">{esc(txt)}</span>'
                       if sinal else esc(txt))
            linhas.append([(esc(c["nome"]), C), (plat, C), (antes_txt, C), (fmt(agora), C),
                           (var_txt, C + f';background:{fundos[sinal]}')])
    blocos.append(tabela_html("Inscritos - mês anterior x hoje",
                              ["Canal", "Plataforma", "Mês anterior", "Hoje", "Variação %"], linhas,
                              ["160px", "110px", "150px", "80px", "110px"]))
    if any(dia and dia >= datetime.now(BRT).strftime("%Y-%m-01") for _, dia in refs.values()):
        blocos.append('<p style="font-family:Arial,Helvetica,sans-serif;color:#555;font-size:12px;'
                      'margin:2px 0 0 0;">O monitor começou a guardar os inscritos em 29/11/2026. '
                      'Até existir o registro do mês anterior, a comparação é com a data entre parênteses.</p>')

    subindo = sorted([v for v in atuais.values() if v["ganho"] and v["ganho"] >= por_hora],
                     key=lambda v: v["ganho"], reverse=True)
    rodape = []
    if subindo:
        itens = "".join(f'<li><b>{esc(v["canal"])} / {v["plataforma"]}</b>: +{fmt(v["ganho"])}/h, '
                        f'{fmt(v["views"])} views — <a href="{esc(v["url"])}">{esc(v["titulo"])}</a></li>'
                        for v in subindo)
        rodape.append(f"<p><b>🔥 Viralizando agora (+{fmt(por_hora)} views/hora ou mais)</b></p><ul>{itens}</ul>")
    if any(v["ganho"] is None for v in atuais.values()):
        rodape.append('<p style="color:#555;font-size:12px;">— na coluna "View última hora" = vídeo novo '
                      "no monitor; a comparação aparece a partir da próxima hora.</p>")
    for e in erros:
        rodape.append(f'<p style="color:#c00;">⚠️ <b>Problema:</b> {esc(e)}</p>')
    if rodape:
        blocos.append('<div style="font-family:Arial,Helvetica,sans-serif;font-size:13px;">'
                      + "".join(rodape) + "</div>")
    return '<div style="font-family:Arial,Helvetica,sans-serif;">' + "".join(blocos) + "</div>"


def enviar_email(usuario, senha, para, assunto, texto, html=None):
    if html:
        msg = MIMEMultipart("alternative")
        msg.attach(MIMEText(texto, "plain", "utf-8"))
        msg.attach(MIMEText(html, "html", "utf-8"))
    else:
        msg = MIMEText(texto, "plain", "utf-8")
    msg["Subject"], msg["From"], msg["To"] = assunto, usuario, para
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=60) as s:
        s.ehlo()
        # usa so AUTH PLAIN: o login() padrao tenta outro metodo depois de uma recusa,
        # o Gmail derruba a conexao e o motivo real (ex.: senha errada) se perde
        s.user, s.password = usuario, senha
        s.auth("PLAIN", s.auth_plain)
        s.sendmail(usuario, [para], msg.as_string())


def publicar_no_github(token, repo, dono, assunto, texto):
    """Publica o relatorio como comentario numa issue fixa do repositorio.
    O GitHub manda um e-mail ao dono a cada comentario novo (sem senha de Gmail)."""
    api = f"https://api.github.com/repos/{repo}/issues"
    cab = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
           "Content-Type": "application/json", "User-Agent": "monitor-de-views"}
    abertas = http_json(api + "?state=open&labels=relatorio&per_page=1", headers=cab)
    if abertas:
        numero = abertas[0]["number"]
    else:
        nova = http_json(api, metodo="POST", headers=cab, data=json.dumps({
            "title": "📊 Relatório de views",
            "labels": ["relatorio"],
            "body": f"@{dono} os relatórios do Monitor de Views chegam aqui, como comentários, toda hora.",
        }).encode())
        numero = nova["number"]
    corpo = f"@{dono} **{assunto}**\n\n{texto}"
    http_json(f"{api}/{numero}/comments", metodo="POST", headers=cab,
              data=json.dumps({"body": corpo}).encode())
    return numero


def enviar_whatsapp(telefone, apikey, texto):
    telefone = "+" + "".join(c for c in telefone if c.isdigit())
    url = "https://api.callmebot.com/whatsapp.php?" + urllib.parse.urlencode(
        {"phone": telefone, "text": texto, "apikey": apikey})
    urllib.request.urlopen(url, timeout=60).read()


# ---------------------------------------------------------------- Main
def main():
    estado = {}
    if os.path.exists(ESTADO):
        with open(ESTADO, encoding="utf-8") as f:
            estado = json.load(f)
    anteriores = estado.get("videos", {})

    atuais, inscritos, situacao, erros = coletar()
    agora_brt = datetime.now(BRT)
    historico = atualizar_historico_inscritos(estado.get("inscritos", {}), inscritos, agora_brt)
    refs = referencia_mes_anterior(historico, agora_brt)
    assunto, texto, tem_alerta, whats = montar_relatorio(
        atuais, anteriores, inscritos, situacao, int(env("VIRAL_POR_HORA", "1000")), erros, refs)
    print(texto)

    # guarda so os numeros necessarios para a proxima comparacao (antes de enviar,
    # para que uma falha no envio nao apague o historico)
    salvar = {k: {"views": v["views"]} for k, v in atuais.items()}
    for k, v in anteriores.items():  # nao perde o historico se uma plataforma falhar
        salvar.setdefault(k, v)
    with open(ESTADO, "w", encoding="utf-8") as f:
        json.dump({"atualizado": datetime.now(timezone.utc).isoformat(), "videos": salvar,
                   "inscritos": historico}, f, indent=1)

    falhou = not atuais and bool(erros)
    if env("MODO_RELATORIO", "sempre") == "sempre" or tem_alerta or erros:
        # 1o: e-mail formatado pelo Gmail. Se nao estiver configurado ou falhar,
        # cai no plano B: comentario na issue (o GitHub manda o e-mail, sem formatacao).
        email_ok = False
        if env("GMAIL_USER") and env("GMAIL_APP_PASSWORD"):
            try:
                html = montar_html(atuais, inscritos, situacao, int(env("VIRAL_POR_HORA", "1000")), erros, refs)
                enviar_email(env("GMAIL_USER"), env("GMAIL_APP_PASSWORD"),
                             env("EMAIL_TO", env("GMAIL_USER")), "📊 " + assunto, texto, html)
                print("E-mail formatado enviado pelo Gmail.")
                email_ok = True
            except Exception as e:  # noqa: BLE001
                print(f"ERRO NO E-MAIL: o Gmail recusou ({type(e).__name__}: {e}). "
                      "Confira se GMAIL_USER e o endereco completo e se GMAIL_APP_PASSWORD e uma senha de app.")
                erros.append(f"o e-mail do Gmail falhou ({type(e).__name__}); este aviso veio pelo GitHub.")
                texto += f"\n\n⚠️ **Problema:** {erros[-1]}"
        if not email_ok and env("GITHUB_TOKEN") and env("GITHUB_REPOSITORY"):
            try:
                n = publicar_no_github(env("GITHUB_TOKEN"), env("GITHUB_REPOSITORY"),
                                       env("GITHUB_REPOSITORY_OWNER", ""), assunto, texto)
                print(f"Relatorio publicado na issue #{n} (o GitHub envia o e-mail).")
            except Exception as e:  # noqa: BLE001
                print(f"ERRO AO PUBLICAR NO GITHUB: {e}")
                falhou = True
    if whats and env("CALLMEBOT_PHONE") and env("CALLMEBOT_APIKEY"):
        try:
            enviar_whatsapp(env("CALLMEBOT_PHONE"), env("CALLMEBOT_APIKEY"), whats)
            print("WhatsApp enviado.")
        except Exception as e:  # noqa: BLE001
            print(f"ERRO NO WHATSAPP: {e}")

    if falhou:
        sys.exit(1)


if __name__ == "__main__":
    main()
