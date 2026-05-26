from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0005_alter_notification_type_notif'),
    ]

    operations = [
        migrations.AddField(
            model_name='user',
            name='filiere_principale',
            field=models.CharField(
                blank=True,
                choices=[
                    ('GL',   'Génie Logiciel'),
                    ('CS',   'Cybersécurité'),
                    ('RSS',  'Réseaux Systèmes Sécurité'),
                    ('DWM',  'Développement Web & Mobile'),
                    ('WDIG', 'Web Design Infographie Multimédia'),
                ],
                help_text="Filière dans laquelle intervient l'enseignant",
                max_length=10,
                null=True,
                verbose_name="Filière d'enseignement",
            ),
        ),
    ]
