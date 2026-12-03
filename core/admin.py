from django.contrib import admin

from .models import (
    Setor,
    Obra,
    Fornecedor,
    Material,
    Compra,
    ItemCompra,
    MovimentacaoMaterial,
    Despesa,
    Contato,
    PerfilUsuario,
    ComprovanteObra,
    ConfiguracaoFinanceira,
)


class ItemCompraInline(admin.TabularInline):
    model = ItemCompra
    extra = 1


@admin.register(Compra)
class CompraAdmin(admin.ModelAdmin):
    inlines = [ItemCompraInline]

admin.site.register(Obra)
admin.site.register(Despesa)
admin.site.register(MovimentacaoMaterial)


admin.site.register(Setor)
admin.site.register(Fornecedor)
admin.site.register(Material)
admin.site.register(ItemCompra)
admin.site.register(Contato)
admin.site.register(PerfilUsuario)
admin.site.register(ComprovanteObra)
admin.site.register(ConfiguracaoFinanceira)
