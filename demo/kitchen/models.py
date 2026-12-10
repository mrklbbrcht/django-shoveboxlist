from django.db import models
from django.urls import reverse

from shoveboxlist.models import ShoveboxItem


class Quote(models.Model):
    description = models.CharField(max_length=120)

    def __str__(self):
        return self.description

    def get_absolute_url(self):
        return reverse("kitchen:quote", args=[self.pk])


class QuoteLine(ShoveboxItem):
    class RecordType(models.TextChoices):
        N = "N", "Price item"
        T = "T", "Title"
        C = "C", "Comment"

    class UnitType(models.TextChoices):
        LS = "LS", "Lump sum"
        FQ = "FQ", "Fixed quantity"
        EQ = "EQ", "Estimated quantity"

    class Unit(models.IntegerChoices):
        PC = 1, "pc"
        M = 2, "m"
        M2 = 3, "m²"
        HR = 4, "hour"

    quote = models.ForeignKey(Quote, on_delete=models.CASCADE, related_name="lines")
    recordtype = models.CharField(max_length=1, choices=RecordType.choices, default=RecordType.N)
    article = models.CharField(max_length=20, blank=True, default="")
    description = models.CharField("price item", max_length=120, blank=True, default="")
    unit_type = models.CharField(max_length=2, choices=UnitType.choices, default=UnitType.FQ)
    unit = models.IntegerField(choices=Unit.choices, default=Unit.PC)
    quantity = models.DecimalField(max_digits=9, decimal_places=2, default=0)
    unit_price = models.DecimalField(max_digits=9, decimal_places=2, default=0)

    def __str__(self):
        return self.description

    @property
    def amount(self):
        return self.quantity * self.unit_price
