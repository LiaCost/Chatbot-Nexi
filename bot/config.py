"""
bot/config.py -- Configuracoes centrais do sistema
"""
import os
from pathlib import Path
from dotenv import load_dotenv

# Carrega o .env da raiz do projeto
_root = Path(__file__).parent.parent
load_dotenv(_root / ".env", override=True)

print("DEBUG TOKEN:", repr(os.getenv("TELEGRAM_TOKEN")))  # remover depois

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")

if not TELEGRAM_TOKEN:
    raise ValueError("TELEGRAM_TOKEN nao encontrado no .env")
if not OPENAI_API_KEY:
    raise ValueError("OPENAI_API_KEY nao encontrado no .env")

# Neo4j
NEO4J_URI      = os.getenv("NEO4J_URI")
NEO4J_USER     = os.getenv("NEO4J_USER")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD")

# False = usa Neo4j real | True = usa banco simulado em memoria
USE_SIMULATION = os.getenv("USE_SIMULATION", "false").lower() == "true"

# OpenAI
OPENAI_MODEL       = "gpt-4o"
OPENAI_TEMPERATURE = 0.2
OPENAI_MAX_TOKENS  = 300

# Bot
BOT_NAME    = "Nexi"
BOT_VERSION = "3.0.0"
BOT_AUTHOR  = "Projeto"

FALLBACK_MESSAGE = (
    "Nao entendi muito bem.\n\n"
    "Tente:\n"
    "- tem [produto]?\n"
    "- vendi [qtd] [produto] para [cliente]\n"
    "- mostrar estoque\n"
    "- o que esta acabando?\n\n"
    "Use /ajuda para ver todos os comandos."
)