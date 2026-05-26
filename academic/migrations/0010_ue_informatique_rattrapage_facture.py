from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('academic', '0009_ue_unique_per_filiere'),
    ]

    operations = [
        migrations.AddField(
            model_name='uniteenseignement',
            name='est_informatique',
            field=models.BooleanField(default=True, verbose_name='Matière informatique'),
        ),
        migrations.AddField(
            model_name='rattrapage',
            name='facture_envoyee',
            field=models.BooleanField(default=False, verbose_name="Facture envoyée à l'étudiant"),
        ),
        migrations.AlterField(
            model_name='rattrapage',
            name='frais',
            field=models.IntegerField(default=0, verbose_name='Frais de rattrapage (FCFA)'),
        ),
    ]
