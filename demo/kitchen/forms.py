from django import forms
from django.utils.translation import gettext_lazy as _

from .models import QuoteLine


class QuoteLineForm(forms.ModelForm):
    """The single source for editing quote lines: its widgets render the cells of the
    list, its fields and clean_<field>() validate every autosave, and it is the popup
    editor. Labels here are the column titles."""

    class Meta:
        model = QuoteLine
        fields = ["recordtype", "article", "description", "unit_type", "unit", "quantity", "unit_price"]
        labels = {
            "article": _("Article"),
            "unit_type": _("Type"),
            "unit": _("Unit"),
            "quantity": _("Qty"),
            "unit_price": _("Price"),
        }
        widgets = {
            "description": forms.Textarea(attrs={"rows": 3}),   # the list shows it one line high
        }

    def clean_quantity(self):
        quantity = self.cleaned_data["quantity"]
        if quantity is not None and quantity < 0:
            raise forms.ValidationError(_("The quantity cannot be negative."))
        return quantity
