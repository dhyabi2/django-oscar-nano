from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True
    dependencies = []

    operations = [
        migrations.CreateModel(
            name="NanoQuote",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("order_number", models.CharField(max_length=128, unique=True)),
                ("account", models.CharField(max_length=65)),
                ("amount_raw", models.CharField(max_length=40)),
                ("currency", models.CharField(max_length=12)),
                ("total", models.DecimalField(decimal_places=2, max_digits=12)),
                ("created", models.DateTimeField()),
                ("expires", models.DateTimeField()),
                ("block_hash", models.CharField(blank=True, max_length=64, null=True, unique=True)),
                ("paid_at", models.DateTimeField(blank=True, null=True)),
            ],
            options={"ordering": ["-created"]},
        ),
    ]
