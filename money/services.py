import calendar
from datetime import date
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from .models import BankCheck, Entry, Task, TaskSkip

ZERO = Decimal("0.00")
MONTHS = "يناير فبراير مارس أبريل مايو يونيو يوليو أغسطس سبتمبر أكتوبر نوفمبر ديسمبر".split()


def active():
    return Entry.objects.filter(voided_at=None)


def total(queryset):
    return queryset.aggregate(s=Sum("amount"))["s"] or ZERO


def balance(until=None):
    entries = active()
    if until:
        entries = entries.filter(date__lte=until)
    return total(entries)


def opening():
    return active().filter(kind=Entry.OPENING).first()


def first_day(d):
    return d.replace(day=1)


def add_months(month, n):
    y, m = divmod(month.year * 12 + month.month - 1 + n, 12)
    return date(y, m + 1, 1)


def month_end(month):
    return month.replace(day=calendar.monthrange(month.year, month.month)[1])


def month_name(month):
    return f"{MONTHS[month.month - 1]} {month.year}"


def dues(today=None):
    """Unfinished monthly payments: this month's (any state) plus unpaid older months."""
    today = today or timezone.localdate()
    current = first_day(today)
    rows = []
    tasks = Task.objects.filter(archived_at=None).select_related("category")
    for task in tasks:
        paid = {e.period: e for e in active().filter(task=task)}
        skipped = set(
            TaskSkip.objects.filter(task=task, undone_at=None).values_list("period", flat=True)
        )
        left = None if task.installments is None else task.installments - len(paid)
        month = max(task.start_month, add_months(current, -11))
        while month <= current:
            entry = paid.get(month)
            skip = month in skipped
            finished = left is not None and left <= 0
            if month == current:
                show = bool(entry or skip or not finished)
            else:
                show = not (entry or skip or finished)
            if show:
                due = month.replace(day=min(task.due_day, month_end(month).day))
                state = "paid" if entry else "skipped" if skip else "late" if due < today else "due"
                rows.append(
                    {
                        "task": task,
                        "period": month,
                        "month": month_name(month),
                        "due": due,
                        "entry": entry,
                        "state": state,
                        "paid_count": len(paid),
                    }
                )
            month = add_months(month, 1)
    order = {"late": 0, "due": 1, "paid": 2, "skipped": 3}
    return sorted(rows, key=lambda r: (order[r["state"]], r["due"]))


def pending(rows):
    """(rows still to pay, their known total)."""
    waiting = [r for r in rows if r["state"] in ("late", "due")]
    return waiting, sum((r["task"].amount or ZERO for r in waiting), ZERO)


def resolve_check():
    """Close the latest bank comparison once the app reaches the bank figure."""
    last = BankCheck.objects.first()
    if last and last.open and balance() == last.bank:
        last.resolved_at = timezone.now()
        last.save(update_fields=["resolved_at"])


@transaction.atomic
def void(entry, user, reason):
    locked = Entry.objects.select_for_update().get(pk=entry.pk)
    if locked.voided_at:
        return False
    locked.voided_at = timezone.now()
    locked.voided_by = user
    locked.void_reason = reason
    locked.save(update_fields=["voided_at", "voided_by", "void_reason"])
    return True
