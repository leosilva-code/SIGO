# Remove as tabelas legadas da integração do Telegram.
from django.db import migrations


TELEGRAM_TABLES = (
    'telegram_sigo_telegramnotificationdelivery',
    'telegram_sigo_telegramnotificationevent',
    'telegram_sigo_telegramlinkattempt',
    'telegram_sigo_telegramlinktoken',
    'telegram_sigo_telegramnotificationpreference',
    'telegram_sigo_telegramstockalertstate',
    'telegram_sigo_telegramassistantrequest',
    'telegram_sigo_telegramaccount',
)


def remover_tabelas_telegram(apps, schema_editor):
    tabelas_existentes = set(schema_editor.connection.introspection.table_names())
    with schema_editor.connection.cursor() as cursor:
        for nome_tabela in TELEGRAM_TABLES:
            if nome_tabela in tabelas_existentes:
                cursor.execute(
                    'DROP TABLE '
                    + schema_editor.quote_name(nome_tabela)
                )


class Migration(migrations.Migration):
    dependencies = [
        ('core', '0010_perfilusuario_obras_autorizadas'),
    ]

    operations = [
        migrations.RunPython(
            remover_tabelas_telegram,
            migrations.RunPython.noop,
        ),
    ]
