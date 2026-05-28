"""
bot/estoque.py -- Servico de estoque usando Neo4j via banco/queries.py
======================================================================
Interface unica de acesso a dados para bot.py e ia.py.
Para voltar ao modo simulado, troque Neo4jEstoqueService por SimulatedEstoqueService.
"""

from __future__ import annotations
import logging
import sys
import os

# Garante que a raiz do projeto esteja no path para importar banco/
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from banco import queries

logger = logging.getLogger(__name__)


class EstoqueService:
    """
    Servico de estoque que delega todas as operacoes ao banco/queries.py (Neo4j).
    bot.py e ia.py interagem APENAS com esta classe.
    """

    # -- Consultas -----------------------------------------------------------

    def consultar_produto(self, codigo: str) -> dict:
        """
        Consulta um produto pelo codigo.
        Retorna dicionario com status e dados do produto.
        """
        try:
            resultado = queries.consultar_estoque(codigo)
            if resultado:
                return {
                    "encontrado": True,
                    "nome": resultado["nome"],
                    "quantidade": resultado["quantidade"],
                    "minimo": resultado["minimo"],
                    "em_estoque": resultado["quantidade"] > 0,
                    "abaixo_minimo": resultado["quantidade"] < resultado["minimo"],
                }
            return {"encontrado": False, "codigo_buscado": codigo}
        except Exception as e:
            logger.error(f"Erro ao consultar produto {codigo}: {e}")
            return {"encontrado": False, "erro": str(e)}

    def alertas_estoque(self) -> list[dict]:
        """Retorna todos os produtos com quantidade abaixo do minimo."""
        try:
            return queries.alertas_estoque_minimo()
        except Exception as e:
            logger.error(f"Erro ao buscar alertas: {e}")
            return []

    def produtos_mais_vendidos(self, limite: int = 10) -> list[dict]:
        """Retorna os produtos com maior volume de vendas."""
        try:
            return queries.produtos_mais_vendidos(limite)
        except Exception as e:
            logger.error(f"Erro ao buscar mais vendidos: {e}")
            return []

    # -- Vendas --------------------------------------------------------------

    def registrar_venda(self, cliente: str, codigo: str, quantidade: int, data: str) -> dict:
        """
        Registra uma venda com validacao basica.
        Retorna dict com sucesso/erro.
        """
        if not isinstance(quantidade, int) or quantidade <= 0:
            return {"sucesso": False, "erro": "quantidade_invalida", "quantidade": quantidade}

        info = self.consultar_produto(codigo)
        if not info.get("encontrado"):
            return {"sucesso": False, "erro": "produto_inexistente", "codigo": codigo}

        if info["quantidade"] < quantidade:
            return {
                "sucesso": False,
                "erro": "estoque_insuficiente",
                "disponivel": info["quantidade"],
                "solicitado": quantidade,
            }

        try:
            queries.registrar_venda(cliente, codigo, quantidade, data)
            return {
                "sucesso": True,
                "produto": info["nome"],
                "quantidade": quantidade,
                "estoque_restante": info["quantidade"] - quantidade,
            }
        except Exception as e:
            logger.error(f"Erro ao registrar venda: {e}")
            return {"sucesso": False, "erro": str(e)}

    def historico_cliente(self, nome_cliente: str) -> list[dict]:
        """Retorna o historico de compras de um cliente."""
        try:
            return queries.historico_cliente(nome_cliente)
        except Exception as e:
            logger.error(f"Erro ao buscar historico de {nome_cliente}: {e}")
            return []

    # -- Fornecedores --------------------------------------------------------

    def consultar_fornecedor(self, codigo: str) -> dict:
        """Retorna o fornecedor de um produto pelo codigo."""
        try:
            resultado = queries.consultar_fornecedor(codigo)
            if resultado:
                return {"encontrado": True, "fornecedor": resultado["fornecedor"], "contato": resultado["contato"]}
            return {"encontrado": False, "codigo_buscado": codigo}
        except Exception as e:
            logger.error(f"Erro ao consultar fornecedor de {codigo}: {e}")
            return {"encontrado": False, "erro": str(e)}


# Instancia unica compartilhada pelo sistema (Singleton)
estoque_service = EstoqueService()