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

# garante que a raiz do projeto esteja no path para importar banco/
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from banco import queries

logger = logging.getLogger(__name__)


class EstoqueService:
    """
    Servico de estoque que delega todas as operacoes ao banco/queries.py (Neo4j).
    bot.py e ia.py interagem APENAS com esta classe.
    """

    # -- Consultas -----------------------------------------------------------

    def consultar_produto(self, termo: str) -> dict:
        """
        Consulta um produto pelo codigo ou nome.
        Tenta codigo exato primeiro; se nao achar, busca por nome parcial.
        Retorna dicionario com status e dados do produto.
        """
        try:
            # tenta por codigo exato primeiro
            resultado = queries.consultar_estoque(termo)
            if resultado:
                return {
                    "encontrado": True,
                    "nome": resultado["nome"],
                    "quantidade": resultado["quantidade"],
                    "minimo": resultado["minimo"],
                    "em_estoque": resultado["quantidade"] > 0,
                    "abaixo_minimo": resultado["quantidade"] < resultado["minimo"],
                }

            # se nao achou por codigo, tenta por nome
            resultados = queries.buscar_produto_por_nome(termo)
            if resultados:
                r = resultados[0]  # pega o mais relevante
                return {
                    "encontrado": True,
                    "nome": r["nome"],
                    "quantidade": r["quantidade"],
                    "minimo": r["minimo"],
                    "em_estoque": r["quantidade"] > 0,
                    "abaixo_minimo": r["quantidade"] < r["minimo"],
                }

            return {"encontrado": False, "codigo_buscado": termo}

        except Exception as e:
            logger.error(f"Erro ao consultar produto {termo}: {e}")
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

    def registrar_venda(self, cliente: str, termo: str, quantidade: int, data: str) -> dict:
        """
        Registra uma venda com validacao basica.
        Aceita codigo ou nome do produto.
        Retorna dict com sucesso/erro.
        """
        if not isinstance(quantidade, int) or quantidade <= 0:
            return {"sucesso": False, "erro": "quantidade_invalida", "quantidade": quantidade}

        # busca o produto para obter o codigo real
        info = self.consultar_produto(termo)
        if not info.get("encontrado"):
            return {"sucesso": False, "erro": "produto_inexistente", "codigo": termo}

        if info["quantidade"] < quantidade:
            return {
                "sucesso": False,
                "erro": "estoque_insuficiente",
                "disponivel": info["quantidade"],
                "solicitado": quantidade,
            }

        try:
            # busca o codigo real do produto para registrar no banco
            resultados = queries.buscar_produto_por_nome(info["nome"])
            codigo_real = resultados[0]["codigo"] if resultados else termo

            queries.registrar_venda(cliente, codigo_real, quantidade, data)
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

    def consultar_fornecedor(self, termo: str) -> dict:
        """
        Retorna o fornecedor de um produto pelo codigo ou nome.
        """
        try:
            # tenta por codigo exato primeiro
            resultado = queries.consultar_fornecedor(termo)
            if resultado:
                return {
                    "encontrado": True,
                    "fornecedor": resultado["fornecedor"],
                    "contato": resultado["contato"],
                }

            # caso o termo seja nome, busca o codigo real e depois o fornecedor
            resultados = queries.buscar_produto_por_nome(termo)
            if resultados:
                codigo_real = resultados[0]["codigo"]
                resultado = queries.consultar_fornecedor(codigo_real)
                if resultado:
                    return {
                        "encontrado": True,
                        "fornecedor": resultado["fornecedor"],
                        "contato": resultado["contato"],
                    }

            return {"encontrado": False, "codigo_buscado": termo}

        except Exception as e:
            logger.error(f"Erro ao consultar fornecedor de {termo}: {e}")
            return {"encontrado": False, "erro": str(e)}


# Instancia unica compartilhada pelo sistema (Singleton)
estoque_service = EstoqueService()
