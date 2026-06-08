"""
bot/bot.py -- Bot Telegram NexiBot v4
=======================================
Correcoes:
- Busca inteligente: limpa texto antes de buscar, tenta multiplos termos
- Bloqueia venda quando estoque e negativo/zero antes de pedir confirmacao
- Fluxo de venda em etapas robusto
"""

import logging
import re
from datetime import datetime

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    CallbackQueryHandler, filters, ContextTypes,
)
from telegram.constants import ParseMode

from config import TELEGRAM_TOKEN, BOT_NAME, BOT_VERSION, BOT_AUTHOR, FALLBACK_MESSAGE
from estoque import estoque_service
from ia.interpretador import interpretar_mensagem, Intent

# -----------------------------------------------------------------------------
# LOGGING
# -----------------------------------------------------------------------------

logging.basicConfig(
    format="%(asctime)s | %(levelname)-8s | %(name)s -> %(message)s",
    level=logging.INFO,
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


# -----------------------------------------------------------------------------
# ESTADO DE CONVERSA POR USUARIO
# etapas: "selecao" | "quantidade" | "confirmacao"
# -----------------------------------------------------------------------------

_estado: dict = {}


# -----------------------------------------------------------------------------
# HELPERS
# -----------------------------------------------------------------------------

def _nome_limpo(nome_completo: str) -> str:
    """Remove codigo PRD e sufixo (UN)/(KG)/etc do nome."""
    if " - " in nome_completo:
        nome = nome_completo.split(" - ", 1)[1]
    else:
        nome = nome_completo
    nome = re.sub(r'\s*\([^)]*\)\s*$', '', nome).strip()
    return nome.title()


def _qtd(valor: float) -> str:
    return str(int(valor)) if valor == int(valor) else str(valor)


def _sim(texto: str) -> bool:
    return texto.lower().strip() in ("sim", "s", "yes", "y", "ok", "confirmar", "confirma", "1")


def _nao(texto: str) -> bool:
    return texto.lower().strip() in ("nao", "não", "n", "no", "cancelar", "cancela", "0")


# Palavras que devem ser ignoradas na busca (stopwords)
_STOPWORDS = {
    "vendi", "vendeu", "vendemos", "saiu", "sairam", "foi", "fomos",
    "registrar", "registra", "baixar", "venda", "de", "do", "da",
    "para", "pro", "pra", "um", "uma", "uns", "umas", "o", "a", "os", "as",
    "e", "em", "com", "sem", "por", "que", "no", "na", "nos", "nas",
}

# Sufixos a remover do texto antes de buscar
_SUFIXOS = re.compile(r'\s*\(un\.?\)\s*$|\s*\(kg\.?\)\s*$|\s*\(ml\.?\)\s*$', re.IGNORECASE)


def _limpar_termo_busca(texto: str) -> str:
    """
    Limpa o texto para busca:
    - Remove sufixos como (UN.), (KG)
    - Remove stopwords
    - Remove pontuacao extra
    """
    texto = _SUFIXOS.sub('', texto).strip()
    texto = re.sub(r'[^\w\s]', ' ', texto)  # remove pontuacao
    palavras = [p for p in texto.split() if p.lower() not in _STOPWORDS and len(p) > 1]
    return " ".join(palavras)


def _termos_de_busca(texto: str) -> list[str]:
    """
    Gera lista de termos de busca em ordem de especificidade:
    texto original limpo -> sem a primeira palavra -> sem a ultima -> primeira palavra sozinha
    Isso permite que "agua mineral com gas 1,5L" encontre resultados mesmo sem match exato.
    """
    limpo = _limpar_termo_busca(texto)
    if not limpo:
        return [texto]

    palavras = limpo.split()
    termos = [limpo]  # termo completo

    # Progressivamente remove palavras do final
    for i in range(len(palavras) - 1, 0, -1):
        parcial = " ".join(palavras[:i])
        if parcial not in termos:
            termos.append(parcial)

    return termos


async def _buscar_produto(termo: str) -> list:
    """
    Busca produto tentando termos progressivamente mais simples.
    Retorna lista de resultados do primeiro termo que encontrar algo.
    """
    from banco.queries import buscar_produto_por_nome

    for t in _termos_de_busca(termo):
        resultados = buscar_produto_por_nome(t)
        if resultados:
            logger.info(f"Busca '{termo}' -> encontrou com termo '{t}'")
            return resultados

    logger.info(f"Busca '{termo}' -> nenhum resultado")
    return []


# -----------------------------------------------------------------------------
# FORMATADORES
# -----------------------------------------------------------------------------

def _fmt_alerta_compacto(p: dict) -> str:
    icone = "🔴" if p["atual"] < 0 else "⚠️"
    nome  = _nome_limpo(p["produto"])
    return f"{icone} {nome}: {_qtd(p['atual'])} / mín {_qtd(p['minimo'])}"


def _fmt_produto(info: dict) -> str:
    nome = _nome_limpo(info["nome"])
    qtd  = info["quantidade"]
    mn   = info["minimo"]

    if qtd <= 0:
        status = "🔴 *Fora de estoque*"
    elif info.get("abaixo_minimo"):
        status = f"⚠️ *Abaixo do mínimo* (mín: {_qtd(mn)})"
    else:
        status = "✅ *Em estoque*"

    return (
        f"🏷️ *{nome}*\n"
        f"Status: {status}\n"
        f"Quantidade: {_qtd(qtd)}"
    )


def _fmt_lista_produtos(produtos: list, acao: str) -> str:
    linhas = [f"🔍 Encontrei *{len(produtos)}* produto(s). Qual você quer {acao}?\n"]
    for i, p in enumerate(produtos, 1):
        nome = _nome_limpo(p["nome"])
        qtd  = _qtd(p["quantidade"])
        icone = "🔴" if p["quantidade"] <= 0 else ("⚠️" if p["quantidade"] < p["minimo"] else "✅")
        linhas.append(f"*{i}.* {icone} {nome} — {qtd} un.")
    linhas.append("\n_Digite o número ou escreva outro produto para nova busca._")
    return "\n".join(linhas)


def _fmt_resumo_venda(produto: dict, quantidade: int, cliente: str) -> str:
    nome = _nome_limpo(produto["nome"])
    cli  = cliente or "Não informado"
    return (
        f"📋 *Confirmar venda?*\n\n"
        f"🏷️ Produto: *{nome}*\n"
        f"📦 Quantidade: *{quantidade}*\n"
        f"👤 Cliente: *{cli}*\n\n"
        f"Responda *sim* para confirmar ou *não* para cancelar."
    )


def _fmt_venda_sucesso(resultado: dict, cliente: str) -> str:
    nome = _nome_limpo(resultado["produto"])
    return (
        f"✅ *Venda registrada!*\n\n"
        f"🛍️ Produto: *{nome}*\n"
        f"📦 Quantidade: *{resultado['quantidade']}*\n"
        f"👤 Cliente: *{cliente or 'Não informado'}*\n"
        f"📊 Estoque restante: {_qtd(resultado['estoque_restante'])}"
    )


def _teclado_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("⚠️ Alertas de Estoque", callback_data="estoque"),
            InlineKeyboardButton("🔴 Críticos",           callback_data="criticos"),
        ],
        [
            InlineKeyboardButton("❓ Ajuda", callback_data="ajuda"),
            InlineKeyboardButton("ℹ️ Sobre", callback_data="sobre"),
        ],
    ])


# -----------------------------------------------------------------------------
# FLUXO DE VENDA
# -----------------------------------------------------------------------------

async def _iniciar_venda(update: Update, termo: str, cliente: str) -> None:
    """Etapa 1: busca produto e inicia fluxo."""
    user_id    = update.effective_user.id
    resultados = await _buscar_produto(termo)

    if not resultados:
        _estado.pop(user_id, None)
        await update.message.reply_text(
            f"❌ Nenhum produto encontrado para *'{_limpar_termo_busca(termo)}'*.\n\n"
            f"💡 Tente parte do nome, ex: _'heineken'_, _'água mineral'_, _'doritos'_",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    if len(resultados) == 1:
        await _pedir_quantidade(update, resultados[0], cliente)
        return

    _estado[user_id] = {"etapa": "selecao", "produtos": resultados, "cliente": cliente}
    await update.message.reply_text(
        _fmt_lista_produtos(resultados, "vender"),
        parse_mode=ParseMode.MARKDOWN,
    )


async def _pedir_quantidade(update: Update, produto: dict, cliente: str) -> None:
    """Etapa 2: produto escolhido, pede quantidade."""
    user_id = update.effective_user.id
    nome    = _nome_limpo(produto["nome"])
    qtd_disp = produto["quantidade"]

    _estado[user_id] = {"etapa": "quantidade", "produto": produto, "cliente": cliente}

    # Avisa se estoque ja esta zerado/negativo mas nao bloqueia ainda
    aviso = ""
    if qtd_disp <= 0:
        aviso = f"\n⚠️ _Atenção: estoque atual é {_qtd(qtd_disp)} (zerado/negativo)._"

    await update.message.reply_text(
        f"🏷️ *{nome}*\n"
        f"📦 Em estoque: {_qtd(qtd_disp)}{aviso}\n\n"
        f"Quantas unidades foram vendidas?",
        parse_mode=ParseMode.MARKDOWN,
    )


async def _pedir_confirmacao(update: Update, produto: dict, quantidade: int, cliente: str) -> None:
    """Etapa 3: verifica estoque e pede confirmacao."""
    user_id  = update.effective_user.id
    qtd_disp = produto["quantidade"]

    # Bloqueia se estoque insuficiente
    if qtd_disp < quantidade:
        nome = _nome_limpo(produto["nome"])
        _estado.pop(user_id, None)
        await update.message.reply_text(
            f"⚠️ *Estoque insuficiente!*\n\n"
            f"Produto: *{nome}*\n"
            f"Disponível: *{_qtd(qtd_disp)}* unidades\n"
            f"Solicitado: *{quantidade}* unidades\n\n"
            f"Venda cancelada. Corrija o estoque ou a quantidade.",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    _estado[user_id] = {
        "etapa":      "confirmacao",
        "produto":    produto,
        "quantidade": quantidade,
        "cliente":    cliente,
    }
    await update.message.reply_text(
        _fmt_resumo_venda(produto, quantidade, cliente),
        parse_mode=ParseMode.MARKDOWN,
    )


async def _confirmar_venda(update: Update) -> None:
    """Etapa 4: registra a venda."""
    user_id   = update.effective_user.id
    estado    = _estado.pop(user_id, {})
    produto   = estado["produto"]
    quantidade = estado["quantidade"]
    cliente   = estado.get("cliente") or "Não informado"
    data      = datetime.now().strftime("%d/%m/%Y %H:%M")

    result = estoque_service.registrar_venda(cliente, produto["codigo"], quantidade, data)

    if result["sucesso"]:
        await update.message.reply_text(
            _fmt_venda_sucesso(result, cliente),
            parse_mode=ParseMode.MARKDOWN,
        )
    else:
        erro = result.get("erro", "")
        if erro == "estoque_insuficiente":
            nome = _nome_limpo(produto["nome"])
            await update.message.reply_text(
                f"⚠️ *Estoque insuficiente!*\n\n"
                f"Produto: *{nome}*\n"
                f"Disponível: *{_qtd(result.get('disponivel', 0))}* unidades",
                parse_mode=ParseMode.MARKDOWN,
            )
        else:
            await update.message.reply_text("❌ Erro ao registrar venda. Tente novamente.")


# -----------------------------------------------------------------------------
# GERENCIADOR DE ESTADO
# -----------------------------------------------------------------------------

async def _handle_estado(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    user_id = update.effective_user.id
    estado  = _estado.get(user_id)
    if not estado:
        return False

    texto = update.message.text.strip()
    etapa = estado["etapa"]

    # -- Selecao de produto --------------------------------------------------
    if etapa == "selecao":
        produtos = estado["produtos"]
        cliente  = estado.get("cliente")

        if texto.isdigit():
            idx = int(texto) - 1
            if 0 <= idx < len(produtos):
                _estado.pop(user_id)
                await _pedir_quantidade(update, produtos[idx], cliente)
            else:
                await update.message.reply_text(
                    f"⚠️ Opção inválida. Digite um número entre 1 e {len(produtos)}."
                )
            return True

        # Texto -> nova busca com termo limpo
        termo_limpo = _limpar_termo_busca(texto)
        if not termo_limpo:
            await update.message.reply_text(
                "⚠️ Não entendi. Digite o *número* da opção ou o *nome* do produto.",
                parse_mode=ParseMode.MARKDOWN,
            )
            return True

        _estado.pop(user_id)
        await update.message.reply_text(
            f"🔄 Buscando por _'{termo_limpo}'_...",
            parse_mode=ParseMode.MARKDOWN,
        )
        await _iniciar_venda(update, termo_limpo, cliente)
        return True

    # -- Quantidade ----------------------------------------------------------
    if etapa == "quantidade":
        produto = estado["produto"]
        cliente = estado.get("cliente")

        numeros = re.findall(r'\b(\d+)\b', texto)
        if not numeros:
            mapa = {
                "um": 1, "uma": 1, "dois": 2, "duas": 2,
                "tres": 3, "três": 3, "quatro": 4, "cinco": 5,
                "seis": 6, "sete": 7, "oito": 8, "nove": 9, "dez": 10,
            }
            qtd = next((v for k, v in mapa.items() if k in texto.lower()), None)
            if not qtd:
                await update.message.reply_text(
                    "⚠️ Não entendi. Digite um número, ex: *3*",
                    parse_mode=ParseMode.MARKDOWN,
                )
                return True
        else:
            qtd = int(numeros[0])

        if qtd <= 0:
            await update.message.reply_text("⚠️ A quantidade deve ser maior que zero.")
            return True

        _estado.pop(user_id)
        await _pedir_confirmacao(update, produto, qtd, cliente)
        return True

    # -- Confirmacao ---------------------------------------------------------
    if etapa == "confirmacao":
        if _sim(texto):
            await _confirmar_venda(update)
        elif _nao(texto):
            _estado.pop(user_id)
            await update.message.reply_text("❌ Venda cancelada.")
        else:
            await update.message.reply_text(
                "Responda *sim* para confirmar ou *não* para cancelar.",
                parse_mode=ParseMode.MARKDOWN,
            )
        return True

    return False


# -----------------------------------------------------------------------------
# CONSULTA DE PRODUTO (sem fluxo de venda)
# -----------------------------------------------------------------------------

async def _consultar_produto(update: Update, termo: str) -> None:
    resultados = await _buscar_produto(termo)

    if not resultados:
        await update.message.reply_text(
            f"❌ Nenhum produto encontrado para *'{_limpar_termo_busca(termo)}'*.\n\n"
            f"💡 Tente parte do nome, ex: _'heineken'_, _'água'_, _'doritos'_",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    if len(resultados) == 1:
        p    = resultados[0]
        info = {
            "encontrado":    True,
            "nome":          p["nome"],
            "quantidade":    p["quantidade"],
            "minimo":        p["minimo"],
            "abaixo_minimo": p["quantidade"] < p["minimo"],
        }
        await update.message.reply_text(_fmt_produto(info), parse_mode=ParseMode.MARKDOWN)
        return

    linhas = [f"🔍 Encontrei *{len(resultados)}* produto(s):\n"]
    for p in resultados:
        nome  = _nome_limpo(p["nome"])
        qtd   = _qtd(p["quantidade"])
        icone = "🔴" if p["quantidade"] <= 0 else ("⚠️" if p["quantidade"] < p["minimo"] else "✅")
        linhas.append(f"{icone} *{nome}*: {qtd} un.")
    await update.message.reply_text("\n".join(linhas), parse_mode=ParseMode.MARKDOWN)


# -----------------------------------------------------------------------------
# PROCESSAMENTO DE INTENT
# -----------------------------------------------------------------------------

async def _processar_intent(intent: Intent, update: Update) -> None:

    if intent.acao in ("listar_estoque", "alerta_estoque"):
        alertas  = estoque_service.alertas_estoque()
        if not alertas:
            await update.message.reply_text("✅ Tudo ok! Nenhum produto abaixo do mínimo.")
            return
        criticos = [p for p in alertas if p["atual"] < 0]
        baixos   = [p for p in alertas if 0 <= p["atual"] < p["minimo"]]
        linhas   = [f"⚠️ *ALERTAS DE ESTOQUE* ({len(alertas)} produtos)\n"]
        if criticos:
            linhas.append(f"*🔴 Zerados/Negativos ({len(criticos)}):*")
            for p in criticos[:15]:
                linhas.append(_fmt_alerta_compacto(p))
            if len(criticos) > 15:
                linhas.append(f"_...e mais {len(criticos) - 15}_")
        if baixos:
            linhas.append(f"\n*⚠️ Abaixo do mínimo ({len(baixos)}):*")
            for p in baixos[:10]:
                linhas.append(_fmt_alerta_compacto(p))
            if len(baixos) > 10:
                linhas.append(f"_...e mais {len(baixos) - 10}_")
        await update.message.reply_text("\n".join(linhas), parse_mode=ParseMode.MARKDOWN)
        return

    if intent.acao == "consultar_estoque":
        if not intent.produto:
            await update.message.reply_text(
                "🔍 Qual produto você quer consultar?\nEx: _'tem heineken?'_",
                parse_mode=ParseMode.MARKDOWN,
            )
            return
        await _consultar_produto(update, intent.produto)
        return

    if intent.acao == "registrar_venda":
        if not intent.produto:
            await update.message.reply_text(
                "🛍️ Não identifiquei o produto.\n\nEx: _'vendi heineken para João'_",
                parse_mode=ParseMode.MARKDOWN,
            )
            return
        await _iniciar_venda(update, intent.produto, intent.cliente)
        return

    if intent.acao == "historico_cliente":
        if not intent.cliente:
            await update.message.reply_text(
                "👤 Qual cliente?\nEx: _'histórico do João'_",
                parse_mode=ParseMode.MARKDOWN,
            )
            return
        historico = estoque_service.historico_cliente(intent.cliente)
        if not historico:
            await update.message.reply_text(
                f"📋 Nenhuma compra encontrada para *{intent.cliente}*.",
                parse_mode=ParseMode.MARKDOWN,
            )
            return
        linhas = [f"📋 *Histórico de {intent.cliente}*\n"]
        for v in historico:
            linhas.append(f"- {_nome_limpo(v['produto'])} x{v['quantidade']} em {v['data']}")
        await update.message.reply_text("\n".join(linhas), parse_mode=ParseMode.MARKDOWN)
        return

    if intent.acao == "consultar_fornecedor":
        if not intent.produto:
            await update.message.reply_text("🏭 Qual produto você quer consultar o fornecedor?")
            return
        info = estoque_service.consultar_fornecedor(intent.produto)
        if info.get("encontrado"):
            await update.message.reply_text(
                f"🏭 Fornecedor de *{intent.produto}*:\n{info['fornecedor']} | {info['contato']}",
                parse_mode=ParseMode.MARKDOWN,
            )
        else:
            await update.message.reply_text(
                f"❌ Fornecedor de *'{intent.produto}'* não encontrado.",
                parse_mode=ParseMode.MARKDOWN,
            )
        return

    if intent.acao == "ajuda":
        await update.message.reply_text(
            "❓ *Como usar o NexiBot:*\n\n"
            "*📌 Comandos:*\n"
            "/start — Menu principal\n"
            "/estoque — Alertas de estoque\n"
            "/ajuda — Esta mensagem\n\n"
            "*💬 Linguagem natural:*\n"
            "- _'tem heineken?'_ → consulta produto\n"
            "- _'vendi heineken para João'_ → inicia venda\n"
            "- _'o que está acabando?'_ → alertas\n"
            "- _'histórico do Pedro'_ → compras do cliente\n\n"
            "Durante uma venda, o bot pergunta a quantidade\n"
            "e pede confirmação antes de registrar.",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    await update.message.reply_text(FALLBACK_MESSAGE)


# -----------------------------------------------------------------------------
# HANDLERS
# -----------------------------------------------------------------------------

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    nome = update.effective_user.first_name or "usuário"
    await update.message.reply_text(
        f"👋 Olá, *{nome}*! Bem-vindo ao *{BOT_NAME}*!\n\n"
        "Exemplos:\n"
        "• _'tem heineken?'_ → consulta estoque\n"
        "• _'vendi heineken para João'_ → registra venda\n"
        "• _'o que está acabando?'_ → alertas\n\n"
        "Ou use o menu 👇",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=_teclado_menu(),
    )


async def cmd_estoque(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _processar_intent(Intent(acao="listar_estoque"), update)


async def cmd_ajuda(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _processar_intent(Intent(acao="ajuda"), update)


async def cmd_sobre(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        f"ℹ️ *{BOT_NAME} v{BOT_VERSION}*\n👨‍💻 {BOT_AUTHOR}\nStack: Python + Telegram + GPT-4o + Neo4j",
        parse_mode=ParseMode.MARKDOWN,
    )


async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    if query.data == "estoque":
        alertas  = estoque_service.alertas_estoque()
        criticos = [p for p in alertas if p["atual"] < 0]
        baixos   = [p for p in alertas if 0 <= p["atual"] < p["minimo"]]
        if not alertas:
            await query.message.reply_text("✅ Tudo ok!")
            return
        linhas = [f"⚠️ *ALERTAS* ({len(alertas)} produtos)\n"]
        if criticos:
            linhas.append(f"*🔴 Zerados ({len(criticos)}):*")
            for p in criticos[:15]:
                linhas.append(_fmt_alerta_compacto(p))
        if baixos:
            linhas.append(f"\n*⚠️ Baixo estoque ({len(baixos)}):*")
            for p in baixos[:10]:
                linhas.append(_fmt_alerta_compacto(p))
        await query.message.reply_text("\n".join(linhas), parse_mode=ParseMode.MARKDOWN)

    elif query.data == "criticos":
        alertas  = estoque_service.alertas_estoque()
        criticos = [p for p in alertas if p["atual"] < 0]
        if not criticos:
            await query.message.reply_text("✅ Nenhum produto zerado ou negativo!")
            return
        linhas = [f"🔴 *ZERADOS/NEGATIVOS ({len(criticos)})*\n"]
        for p in criticos:
            linhas.append(_fmt_alerta_compacto(p))
        await query.message.reply_text("\n".join(linhas), parse_mode=ParseMode.MARKDOWN)

    elif query.data == "ajuda":
        await query.message.reply_text(
            "❓ *Como usar:*\n\n"
            "• _'tem heineken?'_ → consultar\n"
            "• _'vendi heineken para João'_ → venda\n"
            "• _'o que está acabando?'_ → alertas\n\n"
            "Use /ajuda para mais detalhes.",
            parse_mode=ParseMode.MARKDOWN,
        )

    elif query.data == "sobre":
        await query.message.reply_text(
            f"ℹ️ *{BOT_NAME} v{BOT_VERSION}*\n👨‍💻 {BOT_AUTHOR}\nStack: Python + Telegram + GPT-4o + Neo4j",
            parse_mode=ParseMode.MARKDOWN,
        )


async def handle_mensagem(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    texto = update.message.text.strip()
    user  = update.effective_user.first_name or "Usuário"
    logger.info(f"Mensagem de {user}: '{texto}'")

    await context.bot.send_chat_action(chat_id=update.effective_chat.id, action="typing")

    if await _handle_estado(update, context):
        return

    intent = interpretar_mensagem(texto)
    via    = "GPT-4o" if intent.via_ia else "Heurístico"
    logger.info(
        f"Intent via {via}: acao={intent.acao} | produto={intent.produto} | "
        f"qtd={intent.quantidade} | cliente={intent.cliente} | confianca={intent.confianca:.2f}"
    )

    await _processar_intent(intent, update)


# -----------------------------------------------------------------------------
# MAIN
# -----------------------------------------------------------------------------

def main() -> None:
    logger.info(f"Iniciando {BOT_NAME} v{BOT_VERSION}...")
    app = Application.builder().token(TELEGRAM_TOKEN).build()

    app.add_handler(CommandHandler("start",   cmd_start))
    app.add_handler(CommandHandler("estoque", cmd_estoque))
    app.add_handler(CommandHandler("ajuda",   cmd_ajuda))
    app.add_handler(CommandHandler("sobre",   cmd_sobre))
    app.add_handler(CallbackQueryHandler(handle_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_mensagem))

    logger.info("Bot pronto! Aguardando mensagens...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()