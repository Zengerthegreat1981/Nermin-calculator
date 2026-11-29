from django.conf import settings
from django.db import models

AMOUNT = {"max_digits": 14, "decimal_places": 2}


class KeepQuerySet(models.QuerySet):
    def delete(self):
        raise RuntimeError("Records are never deleted. Void or archive them instead.")


class Keep(models.Model):
    """Base class: rows stay in the database forever."""

    created_at = models.DateTimeField(auto_now_add=True)
    objects = KeepQuerySet.as_manager()

    class Meta:
        abstract = True

    def delete(self, *args, **kwargs):
        raise RuntimeError("Records are never deleted. Void or archive them instead.")


class Category(Keep):
    IN, OUT = "in", "out"
    kind = models.CharField(max_length=3, choices=[(IN, "دخل"), (OUT, "مصروف")])
    name = models.CharField(max_length=60)
    emoji = models.CharField(max_length=8, blank=True)
    hidden = models.BooleanField(default=False)

    class Meta:
        ordering = ["id"]
        constraints = [models.UniqueConstraint(fields=["kind", "name"], name="category_once")]

    def __str__(self):
        return f"{self.emoji} {self.name}".strip()


class Task(Keep):
    """A monthly payment: rent, loan, gam3eya, insurance, a credit card..."""

    name = models.CharField(max_length=80)
    amount = models.DecimalField(null=True, blank=True, **AMOUNT)  # empty = changes monthly
    due_day = models.PositiveSmallIntegerField()
    category = models.ForeignKey(Category, models.PROTECT)
    start_month = models.DateField()  # first day of the first month it is due
    installments = models.PositiveSmallIntegerField(null=True, blank=True)  # empty = open ended
    archived_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["due_day", "id"]


class TaskSkip(Keep):
    task = models.ForeignKey(Task, models.PROTECT, related_name="skips")
    period = models.DateField()
    undone_at = models.DateTimeField(null=True, blank=True)


class Entry(Keep):
    """One movement on the bank account. `amount` is signed: + adds, - takes."""

    IN, OUT, OPENING, ADJUST = "in", "out", "opening", "adjust"
    KINDS = [(IN, "دخل"), (OUT, "مصروف"), (OPENING, "رصيد البداية"), (ADJUST, "تسوية")]

    kind = models.CharField(max_length=7, choices=KINDS)
    amount = models.DecimalField(**AMOUNT)
    note = models.CharField(max_length=200)
    category = models.ForeignKey(Category, models.PROTECT, null=True, blank=True)
    date = models.DateField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT, related_name="+")
    # Corrections never erase: the old row is voided and, for an edit, a new row points to it.
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, models.PROTECT, null=True, blank=True, related_name="+"
    )
    void_reason = models.CharField(max_length=200, blank=True)
    replaces = models.OneToOneField("self", models.PROTECT, null=True, blank=True)
    task = models.ForeignKey(Task, models.PROTECT, null=True, blank=True, related_name="entries")
    period = models.DateField(null=True, blank=True)  # which month of the task this pays
    token = models.UUIDField(null=True, blank=True, unique=True)  # stops a double tap saving twice

    class Meta:
        ordering = ["-date", "-id"]
        indexes = [models.Index(fields=["date", "id"])]


class BankCheck(Keep):
    """She compared the app with the real bank balance."""

    bank = models.DecimalField(**AMOUNT)
    app = models.DecimalField(**AMOUNT)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT, related_name="+")
    # Set once later entries bring the app to the bank figure she typed.
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-id"]

    @property
    def difference(self):
        return self.bank - self.app

    @property
    def open(self):
        return bool(self.difference) and not self.resolved_at
