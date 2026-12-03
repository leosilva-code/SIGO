from django.db import migrations, models


TABLE_NAME = 'core_perfilusuario_obras_autorizadas'


def create_authorized_works_table(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != 'mysql':
        raise NotImplementedError(
            'A migration de obras autorizadas requer MySQL.'
        )

    quote = schema_editor.quote_name
    with connection.cursor() as cursor:
        cursor.execute(
            'SELECT TABLE_NAME, COLUMN_TYPE '
            'FROM information_schema.COLUMNS '
            'WHERE TABLE_SCHEMA = DATABASE() '
            'AND TABLE_NAME IN (%s, %s) '
            'AND COLUMN_NAME = %s',
            ['core_perfilusuario', 'core_obra', 'id'],
        )
        id_types = {table: column_type for table, column_type in cursor.fetchall()}

        if not all(table in id_types for table in ('core_perfilusuario', 'core_obra')):
            raise RuntimeError(
                'Não foi possível identificar os tipos de ID das tabelas de perfil e obra.'
            )

        for column_type in id_types.values():
            if column_type.lower() not in {'int', 'int unsigned', 'bigint', 'bigint unsigned'}:
                raise RuntimeError(
                    f'Tipo de ID não suportado para a relação de obras autorizadas: {column_type}.'
                )

        cursor.execute(
            'SELECT COUNT(*) FROM information_schema.TABLES '
            'WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s',
            [TABLE_NAME],
        )
        table_exists = cursor.fetchone()[0] > 0
        if table_exists:
            cursor.execute(f'SELECT COUNT(*) FROM {quote(TABLE_NAME)}')
            if cursor.fetchone()[0]:
                raise RuntimeError(
                    f'A tabela {TABLE_NAME} já contém dados; a migration não irá removê-los.'
                )
            cursor.execute(f'DROP TABLE {quote(TABLE_NAME)}')

        profile_id_type = id_types['core_perfilusuario'].upper()
        work_id_type = id_types['core_obra'].upper()
        cursor.execute(
            f'CREATE TABLE {quote(TABLE_NAME)} ('
            f'{quote("id")} {profile_id_type} NOT NULL AUTO_INCREMENT, '
            f'{quote("perfilusuario_id")} {profile_id_type} NOT NULL, '
            f'{quote("obra_id")} {work_id_type} NOT NULL, '
            f'PRIMARY KEY ({quote("id")}), '
            f'UNIQUE KEY {quote("core_pm_oa_unique")} '
            f'({quote("perfilusuario_id")}, {quote("obra_id")}), '
            f'KEY {quote("core_pm_oa_profile_idx")} ({quote("perfilusuario_id")}), '
            f'KEY {quote("core_pm_oa_work_idx")} ({quote("obra_id")}), '
            f'CONSTRAINT {quote("core_pm_oa_profile_fk")} '
            f'FOREIGN KEY ({quote("perfilusuario_id")}) '
            f'REFERENCES {quote("core_perfilusuario")} ({quote("id")}) '
            'ON DELETE CASCADE, '
            f'CONSTRAINT {quote("core_pm_oa_work_fk")} '
            f'FOREIGN KEY ({quote("obra_id")}) '
            f'REFERENCES {quote("core_obra")} ({quote("id")}) '
            'ON DELETE CASCADE'
            ') ENGINE=InnoDB'
        )


def drop_authorized_works_table(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            'SELECT COUNT(*) FROM information_schema.TABLES '
            'WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s',
            [TABLE_NAME],
        )
        if cursor.fetchone()[0]:
            cursor.execute(f'DROP TABLE {schema_editor.quote_name(TABLE_NAME)}')


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0009_movimentacao_idempotency_key'),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunPython(
                    create_authorized_works_table,
                    reverse_code=drop_authorized_works_table,
                ),
            ],
            state_operations=[
                migrations.AddField(
                    model_name='perfilusuario',
                    name='obras_autorizadas',
                    field=models.ManyToManyField(
                        blank=True,
                        related_name='perfis_responsaveis_autorizados',
                        to='core.obra',
                    ),
                ),
            ],
        ),
    ]
