"""
bot/bot.py -- Bot Telegram
==========================
Orquestra comandos, callbacks e mensagens livres.
Delega interpretacao para ia/interpretador.py e dados para bot/estoque.py.
"""

import logging
from datetime import datetime

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    CallbackQueryHandler, filters, ContextTypes,
)
from telegram.constants import ParseMode

from config import TELEGRAM_TOKEN, BOT_NAME, BOT_VERSION, FALLBACK_MESSAGE
from estoque import estoque_service
from ia import interpretar_mensagem, Intent

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s -> %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)


# -----------------------------------------------------------------------------
# FORMATADORES
# -----------------------------------------------------------------------------

def _fmt_alerta(p: dict) -> str:
    return f"- {p['produto']} | Atual: {p['atual']} | Minimo: {p['minimo']}"


def _fmt_produto(info: dict) -> str:
    if not info.get("encontrado"):
        return f"Produto nao encontrado."

    nome = info["nome"]
    qtd  = info["quantidade"]
    mn   = info["minimo"]

    if qtd <= 0:
        status = "Fora de estoque"
    elif info.get("abaixo_minimo"):
        status = f"Abaixo do minimo (minimo: {mn})"
    else:
        status = "Em estoque"

    return (
        f"*{nome}*\n"
        f"Status: {status}\n"
        f"Quantidade: {qtd}"
    )


# -----------------------------------------------------------------------------
# PROCESSAMENTO DE INTENT
# -----------------------------------------------------------------------------

def _processar_intent(intent: Intent) -> str:

    if intent.acao == "listar_estoque":
        alertas = estoque_service.alertas_estoque()
        if not alertas:
            return "Estoque OK -- nenhum produto abaixo do minimo."
        linhas = ["*ALERTAS DE ESTOQUE*\n"]
        linhas += [_fmt_alerta(p) for p in alertas]
        return "\n".join(linhas)

    if intent.acao == "consultar_estoque":
        if not intent.produto:
            return "Qual produto voce quer consultar?"
        info = estoque_service.consultar_produto(intent.produto)
        return _fmt_produto(info)

    if intent.acao == "alerta_estoque":
        alertas = estoque_service.alertas_estoque()
        if not alertas:
            return "Tudo ok! Nenhum produto abaixo do minimo."
        linhas = ["*PRODUTOS ABAIXO DO MINIMO*\n"]
        linhas += [_fmt_alerta(p) for p in alertas]
        return "\n".join(linhas)

    if intent.acao == "registrar_venda":
        if not intent.produto or not intent.quantidade:
            return "Para registrar uma venda, informe o produto e a quantidade.\nEx: vendi 3 camisas para Joao"
        cliente = intent.cliente or "Nao informado"
        data    = datetime.now().strftime("%d/%m/%Y %H:%M")
        result  = estoque_service.registrar_venda(cliente, intent.produto, intent.quantidade, data)
        if result["sucesso"]:
            return (
                f"Venda registrada!\n"
                f"Produto: {result['produto']}\n"
                f"Quantidade: {result['quantidade']}\n"
                f"Cliente: {cliente}\n"
                f"Estoque restante: {result['estoque_restante']}"
            )
        erros = {
            "estoque_insuficiente": f"Estoque insuficiente. Disponivel: {result.get('disponivel')}",
            "produto_inexistente":  f"Produto '{intent.produto}' nao encontrado.",
            "quantidade_invalida":  "Quantidade invalida.",
        }
        return erros.get(result.get("erro"), "Erro ao registrar venda.")

    if intent.acao == "historico_cliente":
        if not intent.cliente:
            return "Qual cliente voce quer consultar?"
        historico = estoque_service.historico_cliente(intent.cliente)
        if not historico:
            return f"Nenhuma compra encontrada para {intent.cliente}."
        linhas = [f"*Historico de {intent.cliente}*\n"]
        for v in historico:
            linhas.append(f"- {v['produto']} x{v['quantidade']} em {v['data']}")
        return "\n".join(linhas)

    if intent.acao == "consultar_fornecedor":
        if not intent.produto:
            return "Qual produto voce quer consultar o fornecedor?"
        info = estoque_service.consultar_fornecedor(intent.produto)
        if info.get("encontrado"):
            return f"Fornecedor de *{intent.produto}*: {info['fornecedor']} | Contato: {info['contato']}"
        return f"Fornecedor de '{intent.produto}' nao encontrado."

    if intent.acao == "ajuda":
        return (
            "*Comandos disponiveis:*\n"
            "/start -- Menu principal\n"
            "/estoque -- Ver alertas de estoque\n"
            "/minimo -- Produtos abaixo do minimo\n"
            "/ajuda -- Esta mensagem\n\n"
            "Ou fale naturalmente:\n"
            "- tem [produto]?\n"
            "- vendi [qtd] [produto] para [cliente]\n"
            "- o que esta acabando?\n"
            "- historico do [cliente]"
        )

    return FALLBACK_MESSAGE


# -----------------------------------------------------------------------------
# COMANDOS TELEGRAM
# -----------------------------------------------------------------------------

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    markup = InlineKeyboardMarkup([
        [InlineKeyboardButton("Alertas de Estoque", callback_data="estoque")],
        [InlineKeyboardButton("Abaixo do Minimo",   callback_data="minimo")],
        [InlineKeyboardButton("Ajuda",              callback_data="ajuda")],
    ])
    await update.message.reply_text(
        f"Ola! Sou o *{BOT_NAME}* v{BOT_VERSION}",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=markup,
    )


async def cmd_estoque(update: Update, context: ContextTypes.DEFAULT_TYPE):
    intent = Intent(acao="listar_estoque")
    await update.message.reply_text(_processar_intent(intent), parse_mode=ParseMode.MARKDOWN)


async def cmd_minimo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    intent = Intent(acao="alerta_estoque")
    await update.message.reply_text(_processar_intent(intent), parse_mode=ParseMode.MARKDOWN)


async def cmd_ajuda(update: Update, context: ContextTypes.DEFAULT_TYPE):
    intent = Intent(acao="ajuda")
    await update.message.reply_text(_processar_intent(intent), parse_mode=ParseMode.MARKDOWN)


async def handle_mensagem(update: Update, context: ContextTypes.DEFAULT_TYPE):
    texto  = update.message.text.strip()
    intent = interpretar_mensagem(texto)   # sincrono -- sem await
    await update.message.reply_text(_processar_intent(intent), parse_mode=ParseMode.MARKDOWN)


async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    mapa = {
        "estoque": Intent(acao="listar_estoque"),
        "minimo":  Intent(acao="alerta_estoque"),
        "ajuda":   Intent(acao="ajuda"),
    }
    intent = mapa.get(query.data)
    if intent:
        await query.message.reply_text(_processar_intent(intent), parse_mode=ParseMode.MARKDOWN)


# -----------------------------------------------------------------------------
# MAIN
# -----------------------------------------------------------------------------

def main():
    logger.info(f"Iniciando {BOT_NAME} v{BOT_VERSION}")

    app = Application.builder().token(TELEGRAM_TOKEN).build()

    app.add_handler(CommandHandler("start",   cmd_start))
    app.add_handler(CommandHandler("estoque", cmd_estoque))
    app.add_handler(CommandHandler("minimo",  cmd_minimo))
    app.add_handler(CommandHandler("ajuda",   cmd_ajuda))
    app.add_handler(CallbackQueryHandler(handle_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_mensagem))

    app.run_polling()


if __name__ == "__main__":
    main()