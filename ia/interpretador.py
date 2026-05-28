"""
ia/interpretador.py -- Interpretacao de Linguagem Natural
==========================================================
Responsavel por transformar mensagens humanas em intencoes estruturadas.

Fluxo interno:
  1. Recebe texto do usuario
  2. Envia ao GPT-4o com prompt de sistema especializado
  3. Valida e pos-processa a resposta JSON
  4. Retorna Intent estruturado para bot.py

Fallback em camadas:
  -> Se a API falha  -> usa regras heuristicas locais
  -> Se as regras falham -> retorna intencao "desconhecida"
"""

from __future__ import annotations
import json
import logging
import os
import re
from dataclasses import dataclass, field
from typing import Optional

from dotenv import load_dotenv
load_dotenv()

logger = logging.getLogger(__name__)

# Tenta importar OpenAI; se nao estiver instalado, usa so o fallback
try:
    from openai import OpenAI
    _openai_client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
    OPENAI_DISPONIVEL = True
except ImportError:
    OPENAI_DISPONIVEL = False
    logger.warning("Biblioteca openai nao instalada. Usando fallback heuristico.")
except Exception as e:
    OPENAI_DISPONIVEL = False
    logger.warning(f"Erro ao inicializar OpenAI: {e}. Usando fallback heuristico.")

OPENAI_MODEL       = "gpt-4o"
OPENAI_TEMPERATURE = 0.2
OPENAI_MAX_TOKENS  = 300


# -----------------------------------------------------------------------------
# ESTRUTURA DE INTENT
# -----------------------------------------------------------------------------

@dataclass
class Intent:
    """
    Representa a intencao interpretada de uma mensagem do usuario.

    acao -> uma das intencoes reconhecidas:
      - consultar_estoque    -> usuario pergunta sobre produto especifico
      - listar_estoque       -> usuario quer ver todo o estoque
      - registrar_venda      -> usuario informa que vendeu algo
      - alerta_estoque       -> usuario quer ver produtos abaixo do minimo
      - historico_cliente    -> usuario quer ver vendas de um cliente
      - consultar_fornecedor -> usuario pergunta sobre fornecedor de um produto
      - ajuda                -> usuario pede ajuda ou esta confuso
      - desconhecido         -> nao foi possivel interpretar
    """
    acao: str
    produto: Optional[str]  = None
    quantidade: Optional[int] = None
    cliente: Optional[str]  = None
    confianca: float         = 1.0
    mensagem_original: str   = ""
    via_ia: bool             = True
    extras: dict             = field(default_factory=dict)


# -----------------------------------------------------------------------------
# PROMPT DE SISTEMA
# -----------------------------------------------------------------------------

SYSTEM_PROMPT = """
Voce e o interpretador de linguagem natural de um sistema de controle de estoque.
Sua unica funcao e classificar mensagens de usuarios em intencoes estruturadas.

INTENCOES POSSIVEIS:
- consultar_estoque    -> perguntas sobre produto especifico (ex: "tem camisa?", "quantas bolsas?")
- listar_estoque       -> pedir visao geral do estoque (ex: "mostrar tudo", "o que tem?", "estoque")
- registrar_venda      -> registrar que uma venda ocorreu (ex: "vendi 2 calcas", "saiu 1 tenis para Joao")
- alerta_estoque       -> produtos abaixo do minimo (ex: "o que esta acabando?", "alertas de estoque")
- historico_cliente    -> historico de compras de um cliente (ex: "o que Joao comprou?", "vendas do Pedro")
- consultar_fornecedor -> fornecedor de um produto (ex: "quem fornece o arroz?", "fornecedor da camisa")
- ajuda                -> pedido de ajuda ou duvida sobre o sistema
- desconhecido         -> impossivel classificar com seguranca

REGRAS OBRIGATORIAS:
1. Responda APENAS com JSON valido, sem markdown, sem texto extra.
2. Nunca invente produtos ou clientes. Extraia somente o que o usuario disse.
3. Para "registrar_venda", tente extrair produto, quantidade E cliente.
4. Se um campo nao for mencionado, use null.
5. Seja tolerante com girias, abreviacoes e erros de digitacao.
6. Nomes de produtos devem estar no singular e em minusculas.
7. Nomes de clientes devem preservar a capitalizacao original.
8. "confianca" deve refletir o quao certo voce esta (0.0 a 1.0).

FORMATO DE RESPOSTA:
{
  "acao": "<intencao>",
  "produto": "<nome do produto ou null>",
  "quantidade": <numero inteiro ou null>,
  "cliente": "<nome do cliente ou null>",
  "confianca": <float entre 0.0 e 1.0>
}

EXEMPLOS:
Usuario: "tem camisa?"
{"acao":"consultar_estoque","produto":"camisa","quantidade":null,"cliente":null,"confianca":0.98}

Usuario: "vendi 3 calcas jeans para Maria"
{"acao":"registrar_venda","produto":"calca","quantidade":3,"cliente":"Maria","confianca":0.95}

Usuario: "mostra o estoque todo"
{"acao":"listar_estoque","produto":null,"quantidade":null,"cliente":null,"confianca":0.99}

Usuario: "o que o Pedro comprou?"
{"acao":"historico_cliente","produto":null,"quantidade":null,"cliente":"Pedro","confianca":0.93}

Usuario: "quem fornece a bolsa?"
{"acao":"consultar_fornecedor","produto":"bolsa","quantidade":null,"cliente":null,"confianca":0.96}

Usuario: "o que esta acabando?"
{"acao":"alerta_estoque","produto":null,"quantidade":null,"cliente":null,"confianca":0.94}

Usuario: "blablabla xyzabc"
{"acao":"desconhecido","produto":null,"quantidade":null,"cliente":null,"confianca":0.10}
"""


# -----------------------------------------------------------------------------
# MOTOR DE IA -- GPT-4o
# -----------------------------------------------------------------------------

def _chamar_gpt(mensagem: str) -> Optional[dict]:
    """
    Envia a mensagem ao GPT-4o e retorna o JSON interpretado.
    Retorna None em caso de falha.
    """
    if not OPENAI_DISPONIVEL:
        return None

    try:
        resposta = _openai_client.chat.completions.create(
            model=OPENAI_MODEL,
            temperature=OPENAI_TEMPERATURE,
            max_tokens=OPENAI_MAX_TOKENS,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user",   "content": mensagem},
            ],
        )
        texto = resposta.choices[0].message.content.strip()
        logger.debug(f"GPT-4o resposta bruta: {texto}")
        return json.loads(texto)

    except json.JSONDecodeError as e:
        logger.error(f"GPT-4o retornou JSON invalido: {e}")
        return None
    except Exception as e:
        logger.error(f"Erro na chamada GPT-4o: {e}")
        return None


# -----------------------------------------------------------------------------
# FALLBACK HEURISTICO -- regras locais sem API
# -----------------------------------------------------------------------------

_PALAVRAS_ESTOQUE    = ["estoque", "tudo", "todos", "listar", "mostrar", "produtos", "inventario"]
_PALAVRAS_VENDA      = ["vendi", "vendeu", "vendemos", "saiu", "registrar venda", "baixar", "sairam", "foi"]
_PALAVRAS_HISTORICO  = ["historico", "vendas", "o que vendi", "relatorio", "lista de vendas", "comprou", "compras"]
_PALAVRAS_AJUDA      = ["ajuda", "help", "como", "o que voce faz", "comandos"]
_PALAVRAS_ALERTA     = ["acabando", "minimo", "alerta", "critico", "faltando", "baixo estoque"]
_PALAVRAS_FORNECEDOR = ["fornecedor", "fornece", "quem vende", "de onde vem"]

_PRODUTOS_CONHECIDOS = [
    "camisa", "calca", "bolsa", "tenis", "bone", "meia", "jaqueta", "sandalia"
]


def _fallback_heuristico(mensagem: str) -> Intent:
    """Classifica a mensagem usando regras simples, sem API."""
    texto = mensagem.lower().strip()

    for palavra in _PALAVRAS_ALERTA:
        if palavra in texto:
            return Intent(acao="alerta_estoque", via_ia=False, confianca=0.75, mensagem_original=mensagem)

    for palavra in _PALAVRAS_ESTOQUE:
        if palavra in texto:
            return Intent(acao="listar_estoque", via_ia=False, confianca=0.75, mensagem_original=mensagem)

    for palavra in _PALAVRAS_FORNECEDOR:
        if palavra in texto:
            produto = _extrair_produto(texto)
            return Intent(acao="consultar_fornecedor", produto=produto, via_ia=False, confianca=0.72, mensagem_original=mensagem)

    for palavra in _PALAVRAS_HISTORICO:
        if palavra in texto:
            cliente = _extrair_cliente(texto)
            return Intent(acao="historico_cliente", cliente=cliente, via_ia=False, confianca=0.75, mensagem_original=mensagem)

    for palavra in _PALAVRAS_AJUDA:
        if palavra in texto:
            return Intent(acao="ajuda", via_ia=False, confianca=0.80, mensagem_original=mensagem)

    for palavra in _PALAVRAS_VENDA:
        if palavra in texto:
            return Intent(
                acao="registrar_venda",
                produto=_extrair_produto(texto),
                quantidade=_extrair_quantidade(texto),
                cliente=_extrair_cliente(texto),
                via_ia=False,
                confianca=0.70,
                mensagem_original=mensagem,
            )

    for produto in _PRODUTOS_CONHECIDOS:
        if produto in texto:
            return Intent(acao="consultar_estoque", produto=produto, via_ia=False, confianca=0.70, mensagem_original=mensagem)

    return Intent(acao="desconhecido", via_ia=False, confianca=0.10, mensagem_original=mensagem)


def _extrair_produto(texto: str) -> Optional[str]:
    for produto in _PRODUTOS_CONHECIDOS:
        if produto in texto:
            return produto
    return None


def _extrair_quantidade(texto: str) -> Optional[int]:
    numeros = re.findall(r'\b(\d+)\b', texto)
    if numeros:
        return int(numeros[0])
    mapa = {
        "um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3,
        "quatro": 4, "cinco": 5, "seis": 6, "sete": 7,
        "oito": 8, "nove": 9, "dez": 10,
    }
    for palavra, valor in mapa.items():
        if palavra in texto:
            return valor
    return None


def _extrair_cliente(texto: str) -> Optional[str]:
    """Tenta extrair nome de cliente apos palavras-chave como 'para' ou 'do'."""
    match = re.search(r'\b(?:para|do|da|de)\s+([A-Za-z]+)', texto, re.IGNORECASE)
    if match:
        return match.group(1).capitalize()
    return None


# -----------------------------------------------------------------------------
# VALIDACAO POS-PROCESSAMENTO
# -----------------------------------------------------------------------------

_ACOES_VALIDAS = {
    "consultar_estoque", "listar_estoque", "registrar_venda",
    "alerta_estoque", "historico_cliente", "consultar_fornecedor",
    "ajuda", "desconhecido",
}


def _validar_resposta_ia(dados: dict) -> Optional[Intent]:
    """Valida e converte o dicionario retornado pela IA em um Intent seguro."""
    acao = dados.get("acao", "").strip().lower()
    if acao not in _ACOES_VALIDAS:
        logger.warning(f"Acao invalida retornada pela IA: '{acao}'")
        return None

    quantidade = dados.get("quantidade")
    if quantidade is not None:
        try:
            quantidade = int(quantidade)
            if quantidade <= 0:
                quantidade = None
        except (ValueError, TypeError):
            quantidade = None

    produto = dados.get("produto")
    if isinstance(produto, str):
        produto = produto.strip().lower() or None

    cliente = dados.get("cliente")
    if isinstance(cliente, str):
        cliente = cliente.strip() or None

    confianca = float(dados.get("confianca", 1.0))
    confianca = max(0.0, min(1.0, confianca))

    return Intent(
        acao=acao,
        produto=produto,
        quantidade=quantidade,
        cliente=cliente,
        confianca=confianca,
        via_ia=True,
    )


# -----------------------------------------------------------------------------
# INTERFACE PUBLICA
# -----------------------------------------------------------------------------

def interpretar_mensagem(mensagem: str) -> Intent:
    """
    Ponto de entrada principal do modulo de IA.
    Recebe texto do usuario e retorna um Intent estruturado.

    Estrategia:
      1. Tenta GPT-4o -> valida resposta
      2. Se falhar    -> usa fallback heuristico
    """
    mensagem = mensagem.strip()
    if not mensagem:
        return Intent(acao="desconhecido", mensagem_original=mensagem)

    logger.info(f"Interpretando: '{mensagem}'")

    # Camada 1: GPT-4o
    dados_ia = _chamar_gpt(mensagem)
    if dados_ia:
        intent = _validar_resposta_ia(dados_ia)
        if intent:
            intent.mensagem_original = mensagem
            logger.info(f"IA -> acao={intent.acao}, produto={intent.produto}, qtd={intent.quantidade}, cliente={intent.cliente}, confianca={intent.confianca:.2f}")
            return intent
        logger.warning("Resposta da IA invalida apos validacao.")

    # Camada 2: Fallback heuristico
    logger.info("Usando fallback heuristico.")
    intent = _fallback_heuristico(mensagem)
    intent.mensagem_original = mensagem
    return intent