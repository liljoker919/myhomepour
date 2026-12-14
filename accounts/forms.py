from django import forms

from .models import Household


class HouseholdForm(forms.ModelForm):
    class Meta:
        model = Household
        fields = ["name"]
        labels = {"name": "Household name"}
        widgets = {
            "name": forms.TextInput(attrs={"placeholder": "e.g. The Home Bar", "autofocus": True})
        }
