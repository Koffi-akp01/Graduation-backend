from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('documents', '0003_annotationdocument'),
    ]

    operations = [
        migrations.AddField(
            model_name='document',
            name='est_rejete',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='document',
            name='motif_rejet',
            field=models.TextField(blank=True, null=True),
        ),
    ]
