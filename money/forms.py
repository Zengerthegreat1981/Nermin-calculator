import re
import uuid
from decimal import Decimal, InvalidOperation

from django import forms
from django.utils import timezone

from .models import Category, Task
from .services import opening

DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫", "01234567890123456789.")

# The catch-all button of each side: it says nothing by itself.
OTHER = {"out": "حاجات تانية", "in": "دخل تاني"}


class AmountField(forms.CharField):
    """Accepts 1500, 1,500.50 and Arabic digits."""

    widget = forms.TextInput(
        attrs={"inputmode": "decimal", "autocomplete": "off", "placeholder": "0", "class": "amount"}
    )

    def __init__(self, *args, allow_zero=False, signed=False, **kwargs):
        self.allow_zero, self.signed = allow_zero, signed
        super().__init__(*args, **kwargs)

    def clean(self, value):
        text = super().clean(value)
        if not text:
            return None
        text = re.sub(r"[\s٬]", "", text.translate(DIGITS)).replace("،", ",")
        if "," in text and not re.fullmatch(r"-?\d{1,3}(,\d{3})+(\.\d+)?", text):
            raise forms.ValidationError("اكتب الكسر بنقطة، مثلاً 1500.50")
        text = text.replace(",", "")
        if not re.fullmatch(r"-?\d{1,11}(\.\d{1,2})?", text):
            raise forms.ValidationError("اكتب رقم صحيح، مثلاً 1500 أو 1500.50")
        try:
            number = Decimal(text)
        except InvalidOperation:
            raise forms.ValidationError("اكتب رقم صحيح")
        if number < 0 and not self.signed:
            raise forms.ValidationError("اكتب الرقم من غير علامة سالب")
        if number == 0 and not self.allow_zero:
            raise forms.ValidationError("المبلغ لازم يكون أكبر من صفر")
        return number.quantize(Decimal("0.01"))


class DateInput(forms.DateInput):
    input_type = "date"

    def __init__(self):
        super().__init__(format="%Y-%m-%d")


class EntryForm(forms.Form):
    amount = AmountField(label="المبلغ")
    category = forms.ModelChoiceField(
        Category.objects.none(), label="ده بتاع إيه؟", widget=forms.RadioSelect, empty_label=None,
        required=False,
    )
    note = forms.CharField(
        label="تفاصيل (لو مش من اللي فوق، اكتبيها هنا)",
        max_length=200,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "اختياري", "autocomplete": "off"}),
    )
    date = forms.DateField(label="التاريخ", widget=DateInput)
    token = forms.UUIDField(widget=forms.HiddenInput)

    def __init__(self, kind, *args, keep_category=None, **kwargs):
        self.kind = kind
        initial = {"date": timezone.localdate(), "token": uuid.uuid4()}
        initial.update(kwargs.pop("initial", {}))
        super().__init__(*args, initial=initial, **kwargs)
        shown = Category.objects.filter(kind=kind, hidden=False)
        if keep_category:
            shown = shown | Category.objects.filter(pk=keep_category)
        self.fields["category"].queryset = shown.order_by("id")

    def clean(self):
        """A tapped button or typed words is enough; each one fills in the other."""
        data = super().clean()
        category, note = data.get("category"), data.get("note")
        if "category" in self.errors or "note" in self.errors:
            return data
        if not category:
            category = Category.objects.filter(kind=self.kind, name=OTHER[self.kind]).first()
            if not note or not category:
                self.add_error("category", "اختاري زرار، أو اكتبي ده بتاع إيه")
                return data
            data["category"] = category
        elif not note:
            if category.name == OTHER[self.kind]:
                self.add_error("note", "اكتبي ده بتاع إيه")
            else:
                data["note"] = category.name
        return data

    def clean_date(self):
        day = self.cleaned_data["date"]
        if day > timezone.localdate():
            raise forms.ValidationError("التاريخ في المستقبل")
        start = opening()
        if start and day < start.date:
            raise forms.ValidationError(
                f"قبل تاريخ رصيد البداية ({start.date:%d/%m/%Y})، وهو محسوب جواه أصلاً"
            )
        return day


class BalanceForm(forms.Form):
    amount = AmountField(label="الرقم اللي في البنك دلوقتي", allow_zero=True, signed=True)


class TaskForm(forms.ModelForm):
    amount = AmountField(label="المبلغ (سيبه فاضي لو بيتغير كل شهر)", required=False)
    due_day = forms.IntegerField(label="يوم الدفع في الشهر", min_value=1, max_value=31)
    installments = forms.IntegerField(
        label="عدد الأقساط الباقية (سيبه فاضي لو مستمر)", required=False, min_value=1, max_value=600
    )
    first = forms.ChoiceField(
        label="يبدأ من", choices=[("0", "الشهر ده"), ("1", "الشهر الجاي")], required=False
    )

    class Meta:
        model = Task
        fields = ["name", "amount", "due_day", "category", "installments"]
        labels = {"name": "اسم الالتزام", "category": "البند"}
        widgets = {"name": forms.TextInput(attrs={"placeholder": "مثلاً: إيجار، جمعية، كريدت كارد 1"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = Category.objects.filter(kind=Category.OUT, hidden=False)
        if self.instance.pk:
            del self.fields["first"]
            self.fields["category"].queryset |= Category.objects.filter(pk=self.instance.category_id)
            self.fields["installments"].label = "إجمالي عدد الأقساط (سيبه فاضي لو مستمر)"


class CategoryForm(forms.Form):
    kind = forms.ChoiceField(label="النوع", choices=[("out", "مصروف"), ("in", "دخل")])
    name = forms.CharField(label="اسم البند", max_length=60)
    emoji = forms.CharField(label="رمز (اختياري)", max_length=8, required=False)
