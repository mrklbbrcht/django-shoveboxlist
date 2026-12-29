from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("kitchen", "0002_description_textfield"),
    ]

    operations = [
        migrations.AddField(
            model_name="quote",
            name="reference",
            field=models.CharField(blank=True, default="", max_length=20),
        ),
    ]
