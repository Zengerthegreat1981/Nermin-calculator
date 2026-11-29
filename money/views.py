import csv
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.views import LoginView
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import services as s
from .forms import BalanceForm, CategoryForm, EntryForm, TaskForm
from .models import BankCheck, Category, Entry, Task, TaskSkip
from .templatetags.money_tags import money


class Login(LoginView):
    """Sign in, locked for 15 minutes after 5 wrong passwords."""

    template_name = "money/login.html"
    redirect_authenticated_user = True

    def _keys(self):
        ip = self.request.META.get("HTTP_X_REAL_IP") or self.request.META.get("REMOTE_ADDR", "")
        user = self.request.POST.get("username", "").strip().lower()[:150]
        return [f"fail:ip:{ip}", f"fail:user:{user}:{ip}"]

    def post(self, request, *args, **kwargs):
        if any(cache.get(k, 0) >= 5 for k in self._keys()):
            return render(request, self.template_name, {"locked": True}, status=429)
        return super().post(request, *args, **kwargs)

    def form_invalid(self, form):
        for key in self._keys():
            cache.add(key, 0, 900)
            cache.incr(key)
        return super().form_invalid(form)

    def form_valid(self, form):
        cache.delete_many(self._keys())
        return super().form_valid(form)


@login_not_required
def password_saved(request):
    messages.success(request, "الباسورد اتحفظ ✅")
    return redirect("home" if request.user.is_authenticated else "login")


def need_opening(view):
    def wrapped(request, *args, **kwargs):
        if not s.opening():
            return redirect("setup")
        return view(request, *args, **kwargs)

    return wrapped


def setup(request):
    if s.opening():
        return redirect("home")
    form = BalanceForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        Entry.objects.create(
            kind=Entry.OPENING,
            amount=form.cleaned_data["amount"],
            note="رصيد البداية",
            date=timezone.localdate(),
            created_by=request.user,
        )
        return redirect("home")
    return render(request, "money/setup.html", {"form": form})


@need_opening
def home(request):
    today = timezone.localdate()
    waiting, waiting_total = s.pending(s.dues(today))
    now = s.balance()
    month = s.active().filter(date__gte=s.first_day(today))
    return render(
        request,
        "money/home.html",
        {
            "tab": "home",
            "balance": now,
            "check": BankCheck.objects.first(),
            "waiting": waiting[:3],
            "waiting_count": len(waiting),
            "waiting_total": waiting_total,
            "free": now - waiting_total,
            "month_in": s.total(month.filter(kind=Entry.IN)),
            "month_out": -s.total(month.filter(kind=Entry.OUT)),
            "recent": s.active().select_related("category").order_by("-id")[:6],
        },
    )


def _signed(kind, amount):
    return -amount if kind == Entry.OUT else amount


def _save(request, form, **fields):
    """Create an entry once, even if the button was tapped twice."""
    token = form.cleaned_data["token"]
    try:
        with transaction.atomic():
            Entry.objects.create(token=token, created_by=request.user, **fields)
    except IntegrityError:
        if not Entry.objects.filter(token=token).exists():
            raise
        return False
    s.resolve_check()
    messages.success(request, f"اتسجل ✅ رصيد البنك دلوقتي {money(s.balance())}")
    return True


@need_opening
def add(request, kind):
    if kind not in (Entry.IN, Entry.OUT):
        raise Http404
    initial = {k: request.GET[k] for k in ("amount", "note") if k in request.GET}
    form = EntryForm(kind, request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        _save(
            request,
            form,
            kind=kind,
            amount=_signed(kind, data["amount"]),
            note=data["note"],
            category=data["category"],
            date=data["date"],
        )
        return redirect("home")
    return render(request, "money/entry_form.html", {"form": form, "kind": kind})


@need_opening
def edit(request, pk):
    old = get_object_or_404(Entry, pk=pk, voided_at=None, kind__in=[Entry.IN, Entry.OUT])
    form = EntryForm(
        old.kind,
        request.POST or None,
        keep_category=old.category_id,
        initial={
            "amount": abs(old.amount),
            "note": "" if old.category and old.note == old.category.name else old.note,
            "category": old.category_id,
            "date": old.date,
        },
    )
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        with transaction.atomic():
            if s.void(old, request.user, "اتصححت"):
                _save(
                    request,
                    form,
                    kind=old.kind,
                    amount=_signed(old.kind, data["amount"]),
                    note=data["note"],
                    category=data["category"],
                    date=data["date"],
                    replaces=old,
                    task=old.task,
                    period=old.period,
                )
        return redirect("history")
    return render(request, "money/entry_form.html", {"form": form, "kind": old.kind, "old": old})


@need_opening
def cancel(request, pk):
    entry = get_object_or_404(Entry.objects.exclude(kind=Entry.OPENING), pk=pk, voided_at=None)
    if request.method == "POST":
        if s.void(entry, request.user, request.POST.get("reason", "").strip()[:200]):
            s.resolve_check()
            messages.success(request, f"اتلغت. رصيد البنك دلوقتي {money(s.balance())}")
        return redirect("history")
    return render(request, "money/cancel.html", {"entry": entry, "after": s.balance() - entry.amount})


def _month(request):
    current = s.first_day(timezone.localdate())
    try:
        year, month = request.GET.get("m", "").split("-")
        chosen = current.replace(year=int(year), month=int(month))
    except ValueError:
        return current
    return min(chosen, current) if chosen.year >= 2000 else current


def _month_nav(month):
    current = s.first_day(timezone.localdate())
    start = s.opening()
    return {
        "month": month,
        "month_name": s.month_name(month),
        "prev": s.add_months(month, -1) if start and month > s.first_day(start.date) else None,
        "next": s.add_months(month, 1) if month < current else None,
    }


@need_opening
def history(request):
    query = request.GET.get("q", "").strip()[:100]
    kind = request.GET.get("kind", "")
    month = _month(request)
    entries = Entry.objects.select_related("category", "voided_by", "created_by")
    if query:  # a search looks through every month
        match = Q(note__icontains=query) | Q(category__name__icontains=query)
        try:
            number = Decimal(query.replace(",", ""))
            if number.is_finite() and abs(number) < 10**11:
                match |= Q(amount=number) | Q(amount=-number)
        except InvalidOperation:
            pass
        entries = entries.filter(match)
    else:
        entries = entries.filter(date__gte=month, date__lte=s.month_end(month))
    if kind in (Entry.IN, Entry.OUT):
        entries = entries.filter(kind=kind)
    rows = list(entries.order_by("-date", "-id")[:500])
    # Bank balance after each movement, like a bank statement.
    running, after = s.ZERO, {}
    for pk, amount in s.active().order_by("date", "id").values_list("pk", "amount"):
        running += amount
        after[pk] = running
    for row in rows:
        row.after = after.get(row.pk)
    return render(
        request,
        "money/history.html",
        {"tab": "history", "rows": rows, "q": query, "kind": kind, **_month_nav(month)},
    )


@need_opening
def dashboard(request):
    month = _month(request)
    end = s.month_end(month)
    entries = s.active().filter(date__gte=month, date__lte=end)
    income = s.total(entries.filter(kind=Entry.IN))
    spent = -s.total(entries.filter(kind=Entry.OUT))
    groups = list(
        entries.filter(kind=Entry.OUT)
        .values("category__name", "category__emoji")
        .annotate(total=Sum("amount"))
        .order_by("total")
    )
    biggest = -groups[0]["total"] if groups else 1
    for g in groups:
        g["value"] = -g.pop("total")
        g["width"] = max(2, round(g["value"] * 100 / biggest))
        g["share"] = round(g["value"] * 100 / spent)
    months = []
    for n in range(-5, 1):
        start = s.add_months(month, n)
        part = s.active().filter(date__gte=start, date__lte=s.month_end(start))
        months.append(
            {
                "name": s.MONTHS[start.month - 1],
                "in": s.total(part.filter(kind=Entry.IN)),
                "out": -s.total(part.filter(kind=Entry.OUT)),
            }
        )
    top = max([max(m["in"], m["out"]) for m in months] + [1])
    for m in months:
        m["in_h"] = round(m["in"] * 100 / top)
        m["out_h"] = round(m["out"] * 100 / top)
    waiting, waiting_total = s.pending(s.dues())
    return render(
        request,
        "money/dashboard.html",
        {
            "tab": "dashboard",
            "income": income,
            "spent": spent,
            "net": income - spent,
            "adjust": s.total(entries.filter(kind=Entry.ADJUST)),
            "end_balance": s.balance(end),
            "groups": groups,
            "months": months,
            "top_out": entries.filter(kind=Entry.OUT).order_by("amount")[:5],
            "waiting_count": len(waiting),
            "waiting_total": waiting_total,
            **_month_nav(month),
        },
    )


@need_opening
def check(request):
    form = BalanceForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        BankCheck.objects.create(
            bank=form.cleaned_data["amount"], app=s.balance(), created_by=request.user
        )
        return redirect("check")
    last = BankCheck.objects.first()
    now = s.balance()
    gap = last.bank - now if last and last.open else None
    return render(
        request,
        "money/check.html",
        {
            "form": form,
            "balance": now,
            "last": last,
            "gap": gap,
            "gap_abs": f"{abs(gap)}" if gap else None,
            "gap_value": abs(gap) if gap else None,
            "history": BankCheck.objects.select_related("created_by")[:10],
        },
    )


@require_POST
@need_opening
@transaction.atomic
def adjust(request):
    """Close an unexplained difference with a visible adjustment row."""
    last = BankCheck.objects.select_for_update().first()
    if not last or not last.open or request.POST.get("check") != str(last.pk):
        return redirect("check")
    gap = last.bank - s.balance()
    if gap:
        note = request.POST.get("note", "").strip()[:200] or "تسوية بعد مطابقة البنك"
        Entry.objects.create(
            kind=Entry.ADJUST,
            amount=gap,
            note=note,
            date=timezone.localdate(),
            created_by=request.user,
        )
        s.resolve_check()
        messages.success(request, f"اتعملت التسوية. الرصيد دلوقتي {money(s.balance())}")
    return redirect("home")


@need_opening
def tasks(request):
    rows = s.dues()
    waiting, waiting_total = s.pending(rows)
    shown = {r["task"].pk for r in rows}
    return render(
        request,
        "money/tasks.html",
        {
            "tab": "tasks",
            "rows": rows,
            "waiting_count": len(waiting),
            "waiting_total": waiting_total,
            "unknown": sum(1 for r in waiting if r["task"].amount is None),
            # Finished or starting later: still listed so they can be edited or removed.
            "idle": Task.objects.filter(archived_at=None).exclude(pk__in=shown),
            "archived": Task.objects.exclude(archived_at=None),
        },
    )


@need_opening
def task_form(request, pk=None):
    task = get_object_or_404(Task, pk=pk, archived_at=None) if pk else None
    form = TaskForm(request.POST or None, instance=task)
    if request.method == "POST" and form.is_valid():
        item = form.save(commit=False)
        if not pk:
            current = s.first_day(timezone.localdate())
            item.start_month = s.add_months(current, int(form.cleaned_data["first"] or 0))
        item.save()
        messages.success(request, "اتحفظ ✅")
        return redirect("tasks")
    return render(request, "money/task_form.html", {"form": form, "task": task})


@require_POST
def task_archive(request, pk):
    task = get_object_or_404(Task, pk=pk)
    task.archived_at = None if task.archived_at else timezone.now()
    task.save(update_fields=["archived_at"])
    messages.success(request, "اتشال من القايمة" if task.archived_at else "رجع للقايمة")
    return redirect("tasks")


def _row(pk, period):
    for row in s.dues():
        if row["task"].pk == pk and f"{row['period']:%Y-%m}" == period:
            return row
    raise Http404


@need_opening
@transaction.atomic
def pay(request, pk, period):
    # Lock the task so two phones cannot pay the same month twice.
    get_object_or_404(Task.objects.select_for_update(), pk=pk, archived_at=None)
    row = _row(pk, period)
    task = row["task"]
    if row["state"] == "paid":
        messages.success(request, "الشهر ده متسجل إنه اتدفع قبل كده")
        return redirect("tasks")
    form = EntryForm(
        Entry.OUT,
        request.POST or None,
        keep_category=task.category_id,
        initial={
            "amount": task.amount,
            "note": f"{task.name} - {row['month']}",
            "category": task.category_id,
        },
    )
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        TaskSkip.objects.filter(task=task, period=row["period"], undone_at=None).update(
            undone_at=timezone.now()
        )
        _save(
            request,
            form,
            kind=Entry.OUT,
            amount=-data["amount"],
            note=data["note"],
            category=data["category"],
            date=data["date"],
            task=task,
            period=row["period"],
        )
        return redirect("tasks")
    return render(
        request, "money/entry_form.html", {"form": form, "kind": Entry.OUT, "paying": row}
    )


@require_POST
@need_opening
def skip(request, pk, period):
    row = _row(pk, period)
    current = TaskSkip.objects.filter(task=row["task"], period=row["period"], undone_at=None)
    if row["state"] == "skipped":
        current.update(undone_at=timezone.now())
    elif row["state"] != "paid":
        TaskSkip.objects.create(task=row["task"], period=row["period"])
    return redirect("tasks")


def categories(request):
    form = CategoryForm(request.POST or None)
    if request.method == "POST":
        if "toggle" in request.POST:
            pk = request.POST["toggle"]
            item = get_object_or_404(Category, pk=pk if pk.isdigit() else 0)
            item.hidden = not item.hidden
            item.save(update_fields=["hidden"])
            return redirect("categories")
        if form.is_valid():
            data = form.cleaned_data
            item, created = Category.objects.get_or_create(
                kind=data["kind"], name=data["name"], defaults={"emoji": data["emoji"]}
            )
            if not created and item.hidden:
                item.hidden = False
                item.save(update_fields=["hidden"])
            messages.success(request, "البند اتضاف ✅" if created else "البند موجود")
            return redirect("categories")
    return render(
        request, "money/categories.html", {"form": form, "categories": Category.objects.all()}
    )


def more(request):
    return render(request, "money/more.html", {"tab": "more", "opening": s.opening(), "open_access": settings.OPEN_ACCESS})


@need_opening
def fix_opening(request):
    old = s.opening()
    form = BalanceForm(request.POST or None, initial={"amount": old.amount})
    form.fields["amount"].label = f"رقم البنك يوم {old.date:%d/%m/%Y} قبل أي حركة"
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            if s.void(old, request.user, "تصحيح رصيد البداية"):
                Entry.objects.create(
                    kind=Entry.OPENING,
                    amount=form.cleaned_data["amount"],
                    note="رصيد البداية",
                    date=old.date,
                    created_by=request.user,
                    replaces=old,
                )
        return redirect("home")
    return render(request, "money/setup.html", {"form": form, "fixing": True})


def _safe(text):
    # Stop spreadsheet programs from running a cell as a formula.
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def export(request):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = (
        f'attachment; filename="nermin-{timezone.localdate():%Y-%m-%d}.csv"'
    )
    response.write("﻿")  # so Excel reads Arabic correctly
    writer = csv.writer(response)
    writer.writerow(
        ["رقم", "التاريخ", "النوع", "المبلغ", "البند", "البيان", "اتسجل", "بواسطة", "ملغية", "السبب"]
    )
    for e in Entry.objects.select_related("category", "created_by").order_by("date", "id"):
        writer.writerow(
            [
                e.pk,
                f"{e.date:%Y-%m-%d}",
                e.get_kind_display(),
                e.amount,
                _safe(e.category.name) if e.category else "",
                _safe(e.note),
                f"{timezone.localtime(e.created_at):%Y-%m-%d %H:%M}",
                _safe(e.created_by.get_username()),
                "ملغية" if e.voided_at else "",
                _safe(e.void_reason),
            ]
        )
    return response


def healthz(request):
    return HttpResponse("ok", content_type="text/plain")
