
from decimal import Decimal


def obter_estoque_material(material):
    quantidade_base = Decimal(
        str(material.quantidade_total or 0)
    )

    total_comprado = sum(
        (item.quantidade for item in material.itens_compra.all()),
        Decimal('0.00')
    )

    total_movimentado = sum(
        (movimentacao.quantidade for movimentacao in material.movimentacoes.all()),
        Decimal('0.00')
    )

    return quantidade_base + total_comprado - total_movimentado
