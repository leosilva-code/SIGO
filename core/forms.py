from django import forms 
from datetime import date
from decimal import Decimal
from django.contrib.auth.models import User  
from django.core.validators import MinValueValidator
from django.db import transaction
  
from .models import (  
    Obra,
    Fornecedor,  
    Compra,  
    ItemCompra,  
    Material,  
    MovimentacaoMaterial,  
    Despesa,  
    PerfilUsuario,  
    Setor,  
    Contato,  
    ComprovanteObra,
    ConfiguracaoFinanceira,
)  
  
# Data mínima aceita nos formulários.
DATA_MINIMA = date(2025, 1, 1)


def validar_intervalo_datas(form):
    dados = form.cleaned_data
    inicio = dados.get('data_inicio')
    fim = dados.get('data_fim')
    if inicio and fim and fim < inicio:
        form.add_error(
            'data_fim',
            'A data final não pode ser menor que a data inicial.',
        )
    return dados


def widget_data():
    return forms.DateInput(
        attrs={
            'type': 'date',
            'lang': 'pt-BR',
            'min': DATA_MINIMA.isoformat(),
            'autocomplete': 'off',
        }
    )


class DataValidaField(forms.DateField):
    def __init__(self, *args, **kwargs):
        validators = list(kwargs.pop('validators', []))
        validators.append(MinValueValidator(DATA_MINIMA))
        kwargs['validators'] = validators
        kwargs['input_formats'] = ['%d/%m/%Y', '%Y-%m-%d']
        super().__init__(*args, **kwargs)


class ObraForm(forms.ModelForm):  
    data_inicio = DataValidaField(widget=widget_data())
    data_fim = DataValidaField(widget=widget_data())
    progresso = forms.IntegerField(
        min_value=0,
        max_value=100,
        label='Progresso',
        widget=forms.NumberInput(attrs={'min': '0', 'max': '100'}),
    )
  
    class Meta:  
        model = Obra  
  
        fields = [  
            'nome',  
            'setor',  
            'unidade',  
            'local_interno',  
            'centro_custo',  
            'orcamento',
            'responsavel',  
            'data_inicio',  
            'data_fim',  
            'progresso',  
            'ordem',  
            'status',  
        ]  
  
        widgets = {  
            'data_inicio': widget_data(),
            'data_fim': widget_data(),

            'orcamento': forms.TextInput(
                attrs={
                    'inputmode': 'decimal',
                    'class': 'campo-moeda',
                    'placeholder': '0,00',
                }
            ),
  
            'progresso': forms.NumberInput(  
                attrs={  
                    'min': '0',  
                    'max': '100'  
                }  
            ),  
        }  
  
    def clean(self):  
        dados = super().clean()  
  
        inicio = dados.get('data_inicio')  
        fim = dados.get('data_fim')  
  
        if inicio and fim and fim < inicio:  
            self.add_error(  
                'data_fim',  
                'A data de fim não pode ser menor que a data de início.'  
            )  
  
        return dados  
  
  
class SetorForm(forms.ModelForm):
    class Meta:
        model = Setor
        fields = ['nome', 'ativo']
        labels = {
            'nome': 'Nome',
            'ativo': 'Ativo',
        }

    def clean_nome(self):
        nome = self.cleaned_data['nome'].strip()
        if not nome:
            raise forms.ValidationError('Informe o nome do setor.')
        if Setor.objects.filter(nome__iexact=nome).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError('Já existe um setor com este nome.')
        return nome


class FornecedorForm(forms.ModelForm):
    CATEGORIAS_PADRAO = ('Estrutural', 'Materiais', 'Mobiliario')
    categoria = forms.ChoiceField(choices=[])

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        categorias = set(self.CATEGORIAS_PADRAO)
        categorias.update(
            Fornecedor.objects.exclude(categoria='').values_list('categoria', flat=True)
        )
        categoria_enviada = self.data.get(self.add_prefix('categoria')) if self.is_bound else None
        categoria_atual = getattr(self.instance, 'categoria', None)
        categorias.update(categoria for categoria in (categoria_enviada, categoria_atual) if categoria)
        self.fields['categoria'].choices = [
            ('', 'Selecione uma categoria'),
            *((categoria, categoria) for categoria in sorted(categorias)),
        ]

    
    def clean_categoria(self):
        categoria = (self.cleaned_data.get('categoria') or '').strip()

        if len(categoria) < 4 or len(categoria) > 25:
            raise forms.ValidationError(
                'A categoria deve ter entre 4 e 25 caracteres.'
            )

        return categoria

    def clean_prazo_medio_entrega(self):
        prazo = self.cleaned_data.get('prazo_medio_entrega')

        if prazo is None:
            return prazo

        if prazo < 0:
            raise forms.ValidationError('O prazo médio de entrega não pode ser negativo.')

        if prazo > 90:
            raise forms.ValidationError('O prazo médio de entrega não pode exceder 90 dias.')

        return prazo

    class Meta:  
        model = Fornecedor  
  
        fields = [  
            'nome',  
            'cnpj',  
            'telefone',  
            'categoria',  
            'endereco',  
            'cidade',  
            'prazo_medio_entrega',  
            'ativo',  
        ]

        widgets = {
            'cnpj': forms.TextInput(
                attrs={
                    'placeholder': '12.345.678/0001-99',
                    'inputmode': 'numeric',
                    'maxlength': '18',
                }
            ),
            'telefone': forms.TextInput(
                attrs={
                    'placeholder': '(11) 98888-7777',
                    'inputmode': 'numeric',
                    'maxlength': '16',
                }
            ),
            'prazo_medio_entrega': forms.NumberInput(
                attrs={
                    'min': '0',
                    'max': '90',
                    'inputmode': 'numeric',
                    'placeholder': '30',
                }
            )
        }


class ConfiguracaoFinanceiraForm(forms.ModelForm):
    class Meta:
        model = ConfiguracaoFinanceira
        fields = ['orcamento_total']
        widgets = {
            'orcamento_total': forms.TextInput(
                attrs={
                    'inputmode': 'decimal',
                    'placeholder': '50000,00',
                    'autocomplete': 'off',
                    'class': 'campo-orcamento-total',
                }
            ),
        }


class CompraForm(forms.ModelForm):
    data_compra = DataValidaField(widget=widget_data())
  
    class Meta:  
        model = Compra  
  
        fields = [  
            'obra',  
            'fornecedor',  
            'data_compra',
            'numero_nota',  
            'comprovante',  
            'status',  
            'observacao',  
        ]  
  
        widgets = {  
            'comprovante': forms.ClearableFileInput(
                attrs={
                    'accept': '.pdf,image/jpeg,image/jpg,image/png'
                }
            ),
            'observacao': forms.Textarea(  
                attrs={  
                    'rows': 3  
                }  
            ),  
        }  
  
    def clean_comprovante(self):  
        arquivo = self.cleaned_data.get(  
            'comprovante'  
        )  
  
        if arquivo:  
  
            if arquivo.size > 5 * 1024 * 1024:  
                raise forms.ValidationError(  
                    'O tamanho do arquivo não pode exceder 5MB.'  
                )  
  
        return arquivo  
  
  
class ComprovanteObraForm(forms.ModelForm):
    class Meta:
        model = ComprovanteObra
        fields = ['arquivo']
        widgets = {
            'arquivo': forms.ClearableFileInput(attrs={
                'accept': 'image/*,.pdf',
                'onchange': 'this.form.submit()',
            }),
        }

    def clean_arquivo(self):
        # Limita o tamanho e os tipos de arquivo aceitos.
        arquivo = self.cleaned_data.get('arquivo')
        if arquivo and arquivo.size > 5 * 1024 * 1024:
            raise forms.ValidationError('O arquivo não pode exceder 5MB.')
        if arquivo:
            extensao = arquivo.name.rsplit('.', 1)[-1].lower()
            if extensao not in {'jpg', 'jpeg', 'png', 'gif', 'webp', 'pdf'}:
                raise forms.ValidationError('Envie uma imagem ou um arquivo PDF.')
        return arquivo


class ItemCompraForm(forms.ModelForm):  
    quantidade = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal('0.01'),
    )

    class Meta:  
        model = ItemCompra  
  
        fields = [  
            'material',  
            'quantidade',  
            'valor_unitario',  
        ]  
  
        widgets = {  
            'quantidade': forms.NumberInput(  
                attrs={  
                    'step': '0.01',  
                    'min': '0.01'  
                }  
            ),  
  
            'valor_unitario': forms.TextInput(  
                attrs={  
                    'inputmode': 'decimal',  
                    'min': '0',  
                    'class': 'campo-moeda',  
                    'placeholder': '0,00'  
                }  
            ),  
        }  
  
  
class MaterialForm(forms.ModelForm):
    quantidade_total = forms.DecimalField(
        required=False,
        min_value=0,
        decimal_places=2,
        max_digits=10,
    )

    class Meta:
        model = Material

        fields = [
            'nome',
            'categoria',
            'unidade',
            'valor',
            'quantidade_total',
            'estoque_minimo',
        ]

        labels = {
            'nome': 'Nome',
            'categoria': 'Categoria',
            'unidade': 'Unidade',
            'valor': 'Valor unitário',
            'quantidade_total': 'Estoque inicial',
            'estoque_minimo': 'Estoque mínimo',
        }

        widgets = {
            'valor': forms.TextInput(
                attrs={
                    'inputmode': 'decimal',
                    'min': '0',
                    'class': 'campo-moeda',
                    'placeholder': '0,00',
                }
            ),
            'estoque_minimo': forms.TextInput(
                attrs={
                    'inputmode': 'decimal',
                    'min': '0',
                    'class': 'campo-moeda campo-estoque',
                    'placeholder': '0,00',
                }
            ),
            'quantidade_total': forms.TextInput(
                attrs={
                    'inputmode': 'decimal',
                    'min': '0',
                    'class': 'campo-moeda campo-estoque',
                    'placeholder': '0,00',
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk and not self.is_bound:
            self.initial['quantidade_total'] = ''

    def clean_quantidade_total(self):
        return self.cleaned_data.get('quantidade_total') or 0
  
class MovimentacaoMaterialForm(forms.ModelForm):  
    data = DataValidaField(widget=widget_data())
    request_id = forms.UUIDField(widget=forms.HiddenInput)
  
    class Meta:  
        model = MovimentacaoMaterial  
  
        fields = [  
            'material',  
            'obra',  
            'tipo',  
            'quantidade',  
            'data',  
            'observacao',  
        ]  
  
        widgets = {  
            'quantidade': forms.NumberInput(  
                attrs={  
                    'step': '0.01',  
                    'min': '0.01'  
                }  
            ),  
  
            'observacao': forms.TextInput(  
                attrs={  
                    'placeholder': 'Observação'  
                }  
            ),  
        }  
  
  
class MovimentacaoMaterialFiltroForm(forms.Form):
    busca = forms.CharField(
        required=False,
        label='Material',
        widget=forms.SearchInput(attrs={'placeholder': 'Buscar material...'}),
    )
    tipo = forms.ChoiceField(
        required=False,
        label='Tipo',
        choices=[('', 'Todos os tipos'), *MovimentacaoMaterial.TIPO_CHOICES],
    )
    obra = forms.ModelChoiceField(
        queryset=Obra.objects.all(),
        required=False,
        label='Obra',
        empty_label='Todas as obras',
    )
    data_inicio = forms.DateField(
        required=False,
        label='Data inicial',
        widget=widget_data(),
    )
    data_fim = forms.DateField(
        required=False,
        label='Data final',
        widget=widget_data(),
    )

    def clean(self):
        dados = super().clean()
        return validar_intervalo_datas(self)


class DespesaForm(forms.ModelForm)  :
    data = DataValidaField(widget=widget_data())
  
    class Meta:  
        model = Despesa  
  
        fields = [  
            'obra',  
            'data',  
            'categoria',  
            'fornecedor',  
            'local',  
            'valor',  
            'status',  
        ]  
  
        widgets = {  
            'valor': forms.TextInput(  
                attrs={  
                    'inputmode': 'decimal',  
                    'min': '0.01',  
                    'class': 'campo-moeda',  
                    'placeholder': '0,00'  
                }  
            ),  
        }  
  
  
class UsuarioForm(forms.Form):  
    username = forms.CharField(  
        max_length=150,  
        required=True,  
        label='Nome de usuário'  
    )  
  
    nome = forms.CharField(  
        max_length=150,  
        required=True,  
        label='Nome'  
    )  
  
    sobrenome = forms.CharField(  
        max_length=150,  
        required=True,  
        label='Sobrenome'  
    )  
  
    email = forms.EmailField(  
        required=True,  
        label='E-mail'  
    )  
  
    telefone = forms.CharField(  
        max_length=20,  
        required=False,  
        label='Telefone',
        widget=forms.TextInput(attrs={
            'inputmode': 'tel',
            'autocomplete': 'tel',
            'placeholder': '(11) 90000-0000',
            'data-mask': 'telefone-br',
        }),
    )  
  
    perfil = forms.ChoiceField(  
        choices=PerfilUsuario.PERFIL_CHOICES,  
        initial='consulta',
        label='Perfil'  
    )  
  
    setor = forms.ModelChoiceField(  
        queryset=Setor.objects.all(),  
        required=False,  
        label='Setor'  
    )  

    obras_autorizadas = forms.ModelMultipleChoiceField(
        queryset=Obra.objects.select_related('setor').all(),
        required=False,
        label='Obras autorizadas',
        widget=forms.CheckboxSelectMultiple(attrs={'class': 'lista-obras-autorizadas'}),
    )

    senha = forms.CharField(  
        widget=forms.PasswordInput,  
        required=False,  
        label='Senha'  
    )  
  
    ativo = forms.BooleanField(  
        required=False,  
        initial=True,  
        label='Ativo'  
    )  
  
    def __init__(  
        self,  
        *args,  
        usuario=None,  
        **kwargs  
    ):  
  
        super().__init__(  
            *args,  
            **kwargs  
        )  
  
        self.usuario = usuario  
  
        if usuario:  
            perfil = getattr(  
                usuario,  
                'perfil_sigo',  
                None  
            )  
  
            self.fields[  
                'username'  
            ].initial = usuario.username  
  
            self.fields[  
                'nome'  
            ].initial = usuario.first_name  
  
            self.fields[  
                'sobrenome'  
            ].initial = usuario.last_name  
  
            self.fields[  
                'email'  
            ].initial = usuario.email  
  
            self.fields[  
                'ativo'  
            ].initial = usuario.is_active  
  
            self.fields[  
                'senha'  
            ].required = False  
  
            if perfil:  
  
                self.fields[  
                    'telefone'  
                ].initial = perfil.telefone  
  
                self.fields[  
                    'perfil'  
                ].initial = perfil.perfil  
  
                self.fields[  
                    'setor'  
                ].initial = perfil.setor  

                self.fields[
                    'obras_autorizadas'
                ].initial = perfil.obras_autorizadas.all()

    def clean(self):
        dados = super().clean()
        perfil = dados.get('perfil')
        setor = dados.get('setor')
        obras_autorizadas = dados.get('obras_autorizadas')

        if perfil == 'responsavel' and obras_autorizadas and setor:
            if obras_autorizadas.exclude(setor=setor).exists():
                self.add_error(
                    'obras_autorizadas',
                    'As obras autorizadas devem pertencer ao setor selecionado.',
                )
        elif perfil != 'responsavel' and obras_autorizadas:
            self.add_error(
                'obras_autorizadas',
                'Obras autorizadas só podem ser atribuídas a usuários responsáveis.',
            )

        return dados

    def clean_username(self):  
        # A edição não deve acusar duplicidade no próprio usuário.
        username = self.cleaned_data[  
            'username'  
        ].strip()  
  
        consulta = User.objects.filter(  
            username__iexact=username  
        )  
  
        if self.usuario:  
  
            consulta = consulta.exclude(  
                pk=self.usuario.pk  
            )  
  
        if consulta.exists():  
  
            raise forms.ValidationError(  
                'Este nome de usuário já está em uso.'  
            )  
  
        return username  
  
    def clean_email(self):  
        # Normaliza o e-mail antes de verificar duplicidade.
        email = self.cleaned_data[  
            'email'  
        ].strip().lower()  
  
        consulta = User.objects.filter(  
            email__iexact=email  
        )  
  
        if self.usuario:  
  
            consulta = consulta.exclude(  
                pk=self.usuario.pk  
            )  
  
        if consulta.exists():  
  
            raise forms.ValidationError(  
                'Este e-mail já está em uso.'  
            )  
  
        return email  
  
    def clean_senha(self):  
        # Na edição, senha vazia mantém a senha atual.
        senha = self.cleaned_data.get(  
            'senha'  
        )  
  
        if not self.usuario and not senha:  
  
            raise forms.ValidationError(  
                'A senha é obrigatória.'  
            )  
  
        return senha  
  
    @transaction.atomic
    def save(self):  
        if self.usuario:  
  
            usuario = self.usuario  
  
        else:  
  
            usuario = User()  
  
        usuario.username = self.cleaned_data[  
            'username'  
        ]  
  
        usuario.first_name = self.cleaned_data[  
            'nome'  
        ]  
  
        usuario.last_name = self.cleaned_data[  
            'sobrenome'  
        ]  
  
        usuario.email = self.cleaned_data[  
            'email'  
        ]  
  
        usuario.is_active = self.cleaned_data[  
            'ativo'  
        ]  
  
        if self.cleaned_data[  
            'perfil'  
        ] == 'administrador':  
  
            usuario.is_staff = True  
  
        elif not usuario.is_superuser:  
  
            usuario.is_staff = False  
  
        senha = self.cleaned_data.get(  
            'senha'  
        )  
  
        if senha:  
            # Armazena a senha usando o hash do Django.
            usuario.set_password(  
                senha  
            )  
  
        usuario.save()  
  
        perfil_usuario, _ =         perfil_usuario, _ = PerfilUsuario.objects.update_or_create(  
            usuario=usuario,  
  
            defaults={  
                'telefone': self.cleaned_data[  
                    'telefone'  
                ],  
  
                'perfil': self.cleaned_data[  
                    'perfil'  
                ],  
  
                'setor': self.cleaned_data[  
                    'setor'  
                ],  
            }  
        )  
        perfil_usuario.obras_autorizadas.set(
            self.cleaned_data['obras_autorizadas']
            if self.cleaned_data['perfil'] == 'responsavel'
            else []
        )
  
        return usuario  
  
  
class ContatoForm(forms.ModelForm):

    class Meta:
        model = Contato

        fields = [
            'nome',
            'email',
            'assunto',
            'mensagem',
        ]

        widgets = {
            'nome': forms.TextInput(
                attrs={
                    'placeholder': 'Digite seu nome',
                }
            ),
            'email': forms.EmailInput(
                attrs={
                    'placeholder': 'Seu e-mail',
                }
            ),
            'assunto': forms.Select(
                attrs={
                    'placeholder': 'Selecione assunto da sua mensagem',
                }
            ),
            'mensagem': forms.Textarea(
                attrs={
                    'rows': 6,
                    'placeholder': 'Escreva sua mensagem aqui...',
                }
            ),
        }
  
  
class RelatorioForm(forms.Form):
    obra = forms.ModelChoiceField(  
        queryset=Obra.objects.all(),  
        required=False,  
        label='Obra'  
    )  
  
    setor = forms.ModelChoiceField(  
        queryset=Setor.objects.filter(  
            ativo=True  
        ),  
        required=False,  
        label='Setor'  
    )  
  
    data_inicio = DataValidaField(  
        required=False,  
        label='Data inicial',  
        widget=widget_data(),
    )  
  
    data_fim = DataValidaField(  
        required=False,  
        label='Data final',  
        widget=widget_data(),
    )  
  
    resumo_financeiro = forms.BooleanField(  
        required=False,  
        initial=True,  
        label='Resumo financeiro'  
    )  
  
    compras_fornecedores = forms.BooleanField(  
        required=False,  
        label='Compras e fornecedores'  
    )  
  
    materias_saldo = forms.BooleanField(  
        required=False,  
        label='Materiais e saldo'  
    )  
  
    etapas_progresso = forms.BooleanField(  
        required=False,  
        label='Etapas e progresso'  
    )  
  
    def clean(self):  
        dados = super().clean()  
        return validar_intervalo_datas(self)