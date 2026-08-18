from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('academic', '0014_affectationdirecteur_motif_reattribution'),
        ('finance', '0002_alter_bordereau_banque'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # ── TarifScolarite ──────────────────────────────────────────────────
        migrations.CreateModel(
            name='TarifScolarite',
            fields=[
                ('id',          models.BigAutoField(auto_created=True, primary_key=True, serialize=False)),
                ('annee',       models.CharField(choices=[('1','1ère année'),('2','2ème année'),('3','3ème année'),('M1','Master 1'),('M2','Master 2')], max_length=5, unique=True)),
                ('scolarite',   models.IntegerField(verbose_name='Frais de scolarité')),
                ('inscription', models.IntegerField(verbose_name="Frais d'inscription")),
            ],
            options={'ordering': ['annee'], 'verbose_name': 'Tarif scolarité', 'verbose_name_plural': 'Tarifs scolarité'},
        ),

        # ── PaiementScolarite ───────────────────────────────────────────────
        migrations.CreateModel(
            name='PaiementScolarite',
            fields=[
                ('id',               models.BigAutoField(auto_created=True, primary_key=True, serialize=False)),
                ('montant',          models.IntegerField()),
                ('type_paiement',    models.CharField(choices=[('SCOLARITE','Scolarité'),('INSCRIPTION',"Inscription"),('PARTIEL','Versement partiel'),('SOLDE','Solde du compte')], default='PARTIEL', max_length=15)),
                ('mode_paiement',    models.CharField(choices=[('ESPECES','Espèces'),('VIREMENT','Virement bancaire'),('CHEQUE','Chèque'),('MOBILE','Mobile money')], default='ESPECES', max_length=15)),
                ('reference',        models.CharField(blank=True, max_length=100, verbose_name='N° de reçu / référence')),
                ('annee_academique', models.CharField(default='2025-2026', max_length=20)),
                ('date_paiement',    models.DateTimeField(auto_now_add=True)),
                ('remarques',        models.TextField(blank=True, default='')),
                ('etudiant',         models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='paiements_scolarite', to='academic.studentprofile')),
                ('valide_par',       models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='paiements_scolarite_valides', to=settings.AUTH_USER_MODEL)),
            ],
            options={'ordering': ['-date_paiement'], 'verbose_name': 'Paiement scolarité', 'verbose_name_plural': 'Paiements scolarité'},
        ),

        # ── EngagementPaiement ──────────────────────────────────────────────
        migrations.CreateModel(
            name='EngagementPaiement',
            fields=[
                ('id',               models.BigAutoField(auto_created=True, primary_key=True, serialize=False)),
                ('montant_total',    models.IntegerField(verbose_name="Montant total de l'engagement")),
                ('frequence',        models.CharField(choices=[('MENSUEL','Mensuel'),('BIMESTRIEL','Bimestriel'),('TRIMESTRIEL','Trimestriel'),('LIBRE','Libre (selon disponibilité)')], default='MENSUEL', max_length=15)),
                ('date_debut',       models.DateField()),
                ('date_fin_prevue',  models.DateField(blank=True, null=True)),
                ('annee_academique', models.CharField(default='2025-2026', max_length=20)),
                ('statut',           models.CharField(choices=[('ACTIF','En cours'),('HONORE','Honoré — soldé'),('EN_RETARD','En retard'),('ROMPU','Rompu')], default='ACTIF', max_length=15)),
                ('notes',            models.TextField(blank=True, default='')),
                ('date_creation',    models.DateTimeField(auto_now_add=True)),
                ('etudiant',         models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='engagements', to='academic.studentprofile')),
                ('cree_par',         models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='engagements_crees', to=settings.AUTH_USER_MODEL)),
            ],
            options={'ordering': ['-date_creation'], 'verbose_name': 'Engagement de paiement', 'verbose_name_plural': 'Engagements de paiement'},
        ),

        # ── Données initiales des tarifs ────────────────────────────────────
        migrations.RunPython(
            lambda apps, schema_editor: apps.get_model('finance', 'TarifScolarite').objects.bulk_create([
                apps.get_model('finance', 'TarifScolarite')(annee='1',  scolarite=800000,  inscription=50000),
                apps.get_model('finance', 'TarifScolarite')(annee='2',  scolarite=900000,  inscription=40000),
                apps.get_model('finance', 'TarifScolarite')(annee='3',  scolarite=1000000, inscription=30000),
            ], ignore_conflicts=True),
            migrations.RunPython.noop,
        ),
    ]
