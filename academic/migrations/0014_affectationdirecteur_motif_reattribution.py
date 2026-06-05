from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('academic', '0013_suivi_etape_correction'),
    ]

    operations = [
        migrations.AddField(
            model_name='affectationdirecteur',
            name='motif_reattribution',
            field=models.TextField(blank=True, default=''),
        ),
    ]
