# Modelos de dados do SIGO.
from django.db import models
from decimal import Decimal
from django.contrib.auth.models import User
from django.core.validators import FileExtensionValidator, MinValueValidator, MinLengthValidator, MaxLengthValidator


# Agrupa obras e perfis de usuários por setor.
class Setor(models.Model):
    nome = models.CharField(max_length=80, unique=True)
    ativo = models.BooleanField(default=True)
    
    class Meta:
        ordering = ['nome']
        
    def __str__(self):
        return self.nome

    
# Armazena o planejamento e os dados de cada obra.
class Obra(models.Model):
    STATUS_CHOICES = [
        ('planejada', 'Planejada'),
        ('andamento', 'Em andamento'),
        ('concluida', 'Concluída'),
    ]
    
    PRIORIDADE_CHOICES = [
        ('baixa', 'Baixa'),
        ('media', 'Média'),
        ('alta', 'Alta'),
    ]
    
    nome = models.CharField(max_length=150)
    setor = models.ForeignKey(
        Setor,
        on_delete=models.PROTECT,
        related_name='obras'
    )
    unidade = models.CharField(max_length=120)
    
    local_interno = models.CharField(max_length=120,blank=True,)
    
    centro_custo = models.CharField(max_length=80,blank=True,)

    orcamento = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0,
    )
    
    responsavel = models.CharField(max_length=120)
    
    data_inicio = models.DateField()
    
    data_fim = models.DateField()
    
    progresso = models.IntegerField(default=0)
    
    ordem = models.IntegerField(default=0)
    
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='planejada'
    )
    
    class Meta:
        ordering = ['ordem', 'id']
        
    def __str__(self):
        return self.nome
    
# Armazena comprovantes vinculados às obras.
class ComprovanteObra(models.Model):
    obra = models.ForeignKey(
        Obra,
        on_delete=models.CASCADE,
        related_name='comprovantes',
    )
    arquivo = models.FileField(upload_to='comprovantes_obras/')
    enviado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['enviado_em', 'id']

    def __str__(self):
        return f'Comprovante de {self.obra.nome}'


# Armazena fornecedores associados a compras e despesas.
class Fornecedor(models.Model):
    nome = models.CharField(max_length=150)
    cnpj = models.CharField(
        max_length=18,
        unique=True,
    )
    telefone = models.CharField(
        max_length=20,
        blank=True,
    )
    categoria = models.CharField(
        max_length=25,
        validators=[
            MinLengthValidator(4),
            MaxLengthValidator(25),
        ],
    )
    endereco = models.CharField(max_length=180)
    cidade = models.CharField(
        max_length=100,
        blank=True,
    )
    prazo_medio_entrega = models.IntegerField(default=0)
    ativo = models.BooleanField(default=True)
    ultima_compra = models.DateField(
        null=True,
        blank=True,
    )
    
    class Meta:
        ordering = ['nome']
    
    def __str__(self):
        return self.nome
    
# Armazena a configuração financeira.
class ConfiguracaoFinanceira(models.Model):
    orcamento_total = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0,
    )
    total_gasto = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0,
    )
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Configuração financeira'
        verbose_name_plural = 'Configurações financeiras'

    def __str__(self):
        return 'Configuração financeira'


# Armazena materiais e os valores-base usados no controle de estoque.
# O saldo é derivado do estoque inicial, das compras e das movimentações.
class Material(models.Model):
    nome = models.CharField(max_length=150)
    categoria = models.CharField(max_length=100)
    unidade = models.CharField(
        max_length=30,
        default='unidade',
    )
    valor = models.FloatField(default=0)
    # Estoque inicial; compras não alteram este valor diretamente.
    quantidade_total = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
    )
    estoque_minimo = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
    )
    
    
    class Meta:
        ordering = ['nome']
    
    def __str__(self):
        return self.nome
    
# Registra uma compra vinculada a uma obra e a um fornecedor.
class Compra(models.Model):
    STATUS_CHOICES = [
        ('pago', 'Pago'),
        ('pendente', 'Pendente'),
    ]
    
    obra = models.ForeignKey(
        Obra,
        on_delete=models.CASCADE,
        related_name='compras'
    )
    fornecedor = models.ForeignKey(
        Fornecedor,
        on_delete=models.PROTECT,
        related_name='compras'
    )
    
    data_compra = models.DateField()
    numero_nota = models.CharField(
        max_length=80,
        blank=True
    )
    
    comprovante = models.FileField(
        upload_to='comprovantes/',
        validators=[
            FileExtensionValidator(
                allowed_extensions=['pdf', 'jpg', 'jpeg', 'png'],
                message='Apenas arquivos PDF, JPG, JPEG e PNG são permitidos.'
            )
        ],
        blank=True,
        null=True
    )
    status = models.CharField(
        max_length=15,
        choices=STATUS_CHOICES,
        default='pago'
    )
    observacao = models.TextField(blank=True)
    criado_por = models.ForeignKey(
        User,
        on_delete = models.SET_NULL,
        null=True,
        blank=True,
        related_name='compras_cadastradas'
    )
    criado_em = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-data_compra', '-id']
        
    def __str__(self):
        return f'Compra #{self.pk}'
    
    # Calcula o total pelos itens, sem persistir um valor duplicado.
    @property
    def total(self):
        return sum(
            (item.subtotal for item in self.itens.all()),
            Decimal('0.00')
        )
        
# Associa um material, sua quantidade e seu valor unitário a uma compra.
class ItemCompra(models.Model):
    compra = models.ForeignKey(
        Compra,
        on_delete=models.CASCADE,
        related_name='itens'
    )
    material = models.ForeignKey(
        Material,
        on_delete=models.PROTECT,
        related_name='itens_compra'
    )
    quantidade = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.01'))]
    )
    valor_unitario = models.DecimalField(
        max_digits=10, 
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.00'))]
    )
    
    @property
    def subtotal(self):
        return self.quantidade * self.valor_unitario
    
    def __str__(self):
        return f'{self.material.nome} - {self.quantidade}'
    
# Registra saídas por utilização ou perda de materiais.
class MovimentacaoMaterial(models.Model):
    TIPO_CHOICES = [
        ('utilizacao', 'Utilização'),
        ('perda','Perda'),
    ]
    
    material = models.ForeignKey(
        Material,
        on_delete=models.PROTECT,
        related_name='movimentacoes'
    )
    
    obra  = models.ForeignKey(
        Obra,
        on_delete=models.CASCADE,
        related_name='movimentacoes_materiais'
        )
    
    tipo = models.CharField(
        max_length=15,
        choices=TIPO_CHOICES
        )
    
    # A disponibilidade é conferida pela view antes do registro.
    quantidade = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.01'))]
        )
    
    data = models.DateField()
    
    observacao = models.CharField(
        max_length=180,
        blank=True
        )  
    
    criado_por = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,blank=True,
        )

    # Identificador único opcional para evitar requisições repetidas.
    chave_requisicao = models.UUIDField(
        unique=True,
        null=True,
        blank=True,
        editable=False,
    )
    
    criado_em = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-data', '-id']
    
    def __str__(self):
        return f'{self.material.nome} - {self.get_tipo_display()}'
    
# Registra despesas manuais ou vinculadas a compras.
class Despesa(models.Model):
    STATUS_CHOICES = [
        ('pago', 'Pago'),
        ('pendente', 'Pendente'),
    ]
    
    ORIGEM_CHICES = [
        ('manual', 'Despesas manual'),
        ('compra', 'Compra')
    ]
    
    obra = models.ForeignKey(
        Obra,
        on_delete=models.CASCADE,
        related_name='despesas'
    )
    
    # Cada compra pode estar vinculada a no máximo uma despesa.
    compra = models.OneToOneField(
        Compra,
        on_delete=models.CASCADE,
        related_name='despesa',
        null=True,
        blank=True
    )
    
    data = models.CharField(max_length=160)
    categoria = models.CharField(max_length=100)
    
    fornecedor = models.ForeignKey(
        Fornecedor,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='despesas'
    )
    
    local = models.CharField(
        max_length=150,
        blank=True
    )
    
    valor = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.01'))]
    )
    
    status = models.CharField(
        max_length=15,
        choices=STATUS_CHOICES,
        default='pago'
    )
    
    origem = models.CharField(
        max_length=15,
        choices=ORIGEM_CHICES,
        default='manual'
    )
    
    criado_em = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-data', '-id']
        
    def __str__(self):
        return f'Despesa #{self.pk} - {self.categoria}'
    
# Armazena o perfil e o escopo de obras associado a cada usuário.
class PerfilUsuario(models.Model):
    PERFIL_CHOICES = [
        ('administrador', 'Administrador'),
        ('financeiro', 'Financeiro'),
        ('responsavel', 'Responsável'),
        ('gestor', 'Gestor'),
        ('consulta', 'Consulta'),
    ]
    
    usuario = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name='perfil_sigo'
    )
    telefone = models.CharField(
        max_length=20,
        blank=True
        )
    # O perfil não altera automaticamente as permissões internas do Django.
    perfil = models.CharField(
        max_length=20,
        choices=PERFIL_CHOICES,
        default='consulta'
    )
    setor = models.ForeignKey(
        Setor,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='usuarios'
    )
    # As permissões sobre essas obras são aplicadas pelas views.
    obras_autorizadas = models.ManyToManyField(
        Obra,
        blank=True,
        related_name='perfis_responsaveis_autorizados',
    )
    def __str__(self):
        return f'{self.usuario.username} - {self.get_perfil_display()}'
    
# Armazena mensagens recebidas pelo formulário de contato.
class Contato(models.Model):
    ASSUNTO_CHOISES = [
        ('suporte', 'Suporte'),
        ('feedback', 'Feedback'),
        ('parceria', 'Parceria'),
        ('outro', 'Outro'),
    ]
    
    nome = models.CharField(max_length=120)
    email = models.EmailField()
    assunto = models.CharField(
        max_length=20,
        choices=ASSUNTO_CHOISES
    )
    mensagem = models.TextField()
    criado_em = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-criado_em']
    
    def __str__(self):
        return f'{self.nome} - {self.get_assunto_display()}'