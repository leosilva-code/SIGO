from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0008_obra_orcamento'),
    ]

    operations = [
        migrations.AddField(
            model_name='movimentacaomaterial',
            name='chave_requisicao',
            field=models.UUIDField(blank=True, editable=False, null=True, unique=True),
        ),
    ]
