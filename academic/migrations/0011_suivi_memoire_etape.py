import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('academic', '0010_ue_informatique_rattrapage_facture'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='SuiviMemoireEtape',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ordre', models.IntegerField(verbose_name="Numéro d'ordre")),
                ('titre', models.CharField(max_length=200)),
                ('description', models.TextField(blank=True)),
                ('statut', models.CharField(
                    choices=[
                        ('VERROUILLE',  'Verrouillé'),
                        ('EN_COURS',    'En cours de rédaction'),
                        ('SOUMIS',      'Soumis au directeur'),
                        ('EN_REVISION', 'En révision — corrections demandées'),
                        ('VALIDE',      'Validé par le directeur'),
                    ],
                    default='VERROUILLE', max_length=15,
                )),
                ('remarques', models.TextField(blank=True, default='', verbose_name='Remarques du directeur')),
                ('date_soumission', models.DateTimeField(blank=True, null=True)),
                ('date_validation', models.DateTimeField(blank=True, null=True)),
                ('affectation', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='suivi_etapes',
                    to='academic.affectationdirecteur',
                )),
                ('valide_par', models.ForeignKey(
                    blank=True, null=True,
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name='etapes_validees',
                    to=settings.AUTH_USER_MODEL,
                )),
            ],
            options={
                'verbose_name': 'Étape suivi mémoire',
                'verbose_name_plural': 'Étapes suivi mémoire',
                'ordering': ['ordre'],
            },
        ),
        migrations.AlterUniqueTogether(
            name='suivimemoireetape',
            unique_together={('affectation', 'ordre')},
        ),
    ]
