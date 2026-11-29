import uuid
from datetime import date
from decimal import Decimal
from io import StringIO

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import services as s
from .forms import AmountField
from .models import BankCheck, Category, Entry, Task


class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user("n", password="test-pass-12345")
        self.client.force_login(self.user)
        self.client.post("/start/", {"amount": "400000"})
        self.out = Category.objects.filter(kind="out").first()
        self.inc = Category.objects.filter(kind="in").first()

    def add(self, kind, amount, **extra):
        data = {
            "amount": amount,
            "note": "x",
            "category": (self.out if kind == "out" else self.inc).pk,
            "date": timezone.localdate().isoformat(),
            "token": str(uuid.uuid4()),
        }
        data.update(extra)
        return self.client.post(f"/add/{kind}/", data)


class BalanceTests(Base):
    def test_owner_example(self):
        self.add("out", "50,000")
        self.assertEqual(s.balance(), Decimal("350000"))
        self.add("in", "٧٠٠٠٠")  # Arabic digits
        self.assertEqual(s.balance(), Decimal("420000"))

    def test_double_tap_saves_once(self):
        token = str(uuid.uuid4())
        self.add("out", "100", token=token)
        self.add("out", "100", token=token)
        self.assertEqual(s.balance(), Decimal("399900"))

    def test_bad_input_rejected(self):
        for bad in ["", "0", "-5", "abc", "1,5", "1.234", "NaN"]:
            self.add("out", bad)
        self.add("out", "10", date="2999-01-01")
        self.add("out", "10", date="2000-01-01")
        self.add("out", "10", note="", category="")
        self.add("out", "10", category=self.inc.pk)
        self.assertEqual(Entry.objects.count(), 1)

    def test_amount_field(self):
        self.assertEqual(AmountField().clean("1,234.5"), Decimal("1234.50"))
        self.assertEqual(AmountField().clean("۱۲٫۵"), Decimal("12.50"))

    def test_edit_and_cancel_keep_history(self):
        self.add("out", "100")
        old = Entry.objects.get(kind="out")
        self.client.post(
            f"/entry/{old.pk}/edit/",
            {"amount": "40", "note": "y", "category": self.out.pk, "date": old.date.isoformat(), "token": str(uuid.uuid4())},
        )
        new = Entry.objects.get(replaces=old)
        self.assertEqual(s.balance(), Decimal("399960"))
        self.client.post(f"/entry/{new.pk}/cancel/", {"reason": "z"})
        self.assertEqual(s.balance(), Decimal("400000"))
        self.assertEqual(Entry.objects.count(), 3)

    def test_nothing_can_be_deleted(self):
        with self.assertRaises(RuntimeError):
            Entry.objects.first().delete()
        with self.assertRaises(RuntimeError):
            Entry.objects.all().delete()

    def test_fix_opening(self):
        self.client.post("/start/fix/", {"amount": "500"})
        self.assertEqual(s.balance(), Decimal("500"))
        self.assertEqual(Entry.objects.count(), 2)


class CheckTests(Base):
    def test_difference_closes_after_missing_entry(self):
        self.client.post("/check/", {"amount": "399000"})
        self.assertTrue(BankCheck.objects.first().open)
        self.assertContains(self.client.get("/check/"), "فيه فرق")
        self.add("out", "1000")
        self.assertFalse(BankCheck.objects.first().open)

    def test_matched_check_stays_matched_after_new_entries(self):
        self.client.post("/check/", {"amount": "400000"})
        self.add("out", "10")
        self.assertFalse(BankCheck.objects.first().open)
        self.client.post("/check/adjust/", {"check": BankCheck.objects.first().pk})
        self.assertFalse(Entry.objects.filter(kind="adjust").exists())

    def test_adjust(self):
        self.client.post("/check/", {"amount": "400500"})
        check = BankCheck.objects.first()
        self.client.post("/check/adjust/", {"check": check.pk})
        self.client.post("/check/adjust/", {"check": check.pk})
        self.assertEqual(s.balance(), Decimal("400500"))


class TaskTests(Base):
    def make(self, **extra):
        data = {"name": "قرض", "amount": Decimal("1000"), "due_day": 31, "category": self.out,
                "start_month": s.first_day(timezone.localdate())}
        data.update(extra)
        return Task.objects.create(**data)

    def pay(self, task, period):
        return self.client.post(
            reverse("pay", args=[task.pk, f"{period:%Y-%m}"]),
            {"amount": "1000", "note": "قرض", "category": self.out.pk,
             "date": timezone.localdate().isoformat(), "token": str(uuid.uuid4())},
        )

    def test_pay_once_and_cancel_reopens(self):
        task = self.make()
        month = task.start_month
        self.pay(task, month)
        self.pay(task, month)
        self.assertEqual(s.balance(), Decimal("399000"))
        self.assertEqual(s.dues()[0]["state"], "paid")
        self.client.post(f"/entry/{task.entries.get().pk}/cancel/")
        self.assertIn(s.dues()[0]["state"], ("due", "late"))

    def test_late_months_and_installments(self):
        task = self.make(start_month=date(2026, 1, 1), installments=2, due_day=5)
        rows = s.dues(date(2026, 3, 10))
        self.assertEqual([r["state"] for r in rows], ["late"] * 3)
        for period in (date(2026, 1, 1), date(2026, 2, 1)):
            Entry.objects.create(kind="out", amount=-1, note="p", date=period, created_by=self.user,
                                 task=task, period=period)
        self.assertEqual(s.dues(date(2026, 3, 10)), [])

    def test_short_month(self):
        self.make(start_month=date(2027, 2, 1))
        self.assertEqual(s.dues(date(2027, 2, 1))[0]["due"], date(2027, 2, 28))

    def test_skip_and_remove(self):
        task = self.make()
        url = reverse("skip", args=[task.pk, f"{task.start_month:%Y-%m}"])
        self.client.post(url)
        self.assertEqual(s.dues()[0]["state"], "skipped")
        self.client.post(url)
        self.assertNotEqual(s.dues()[0]["state"], "skipped")
        self.client.post(f"/tasks/{task.pk}/archive/")
        self.assertEqual(s.dues(), [])
        self.assertEqual(Task.objects.count(), 1)

    def test_create_through_form(self):
        self.client.post("/tasks/new/", {"name": "إيجار", "amount": "", "due_day": "1", "category": self.out.pk, "first": "1"})
        self.assertEqual(Task.objects.get().start_month, s.add_months(s.first_day(timezone.localdate()), 1))


class PageTests(Base):
    def test_every_page_renders(self):
        self.add("out", "100")
        self.add("in", "50", note="=HYPERLINK(1)")
        Task.objects.create(name="t", due_day=1, category=self.out, start_month=s.first_day(timezone.localdate()))
        entry = Entry.objects.filter(kind="out").get()
        task = Task.objects.get()
        for url in ["/", "/add/in/", "/add/out/?amount=5.00", "/history/", "/history/?q=100", "/history/?q=NaN",
                    "/history/?m=bad", "/dashboard/", "/dashboard/?m=2000-01", "/check/", "/tasks/", "/tasks/new/",
                    f"/tasks/{task.pk}/", f"/tasks/{task.pk}/pay/{task.start_month:%Y-%m}/", f"/entry/{entry.pk}/edit/",
                    f"/entry/{entry.pk}/cancel/", "/categories/", "/more/", "/start/fix/"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        csv = self.client.get("/export.csv").content.decode("utf-8-sig")
        self.assertIn("'=HYPERLINK(1)", csv)

    def test_categories(self):
        self.client.post("/categories/", {"kind": "out", "name": "نادي"})
        item = Category.objects.get(name="نادي")
        self.client.post("/categories/", {"toggle": item.pk})
        item.refresh_from_db()
        self.assertTrue(item.hidden)

    def test_login_required_and_lockout(self):
        self.client.logout()
        for url in ["/", "/history/", "/export.csv", "/dashboard/"]:
            self.assertEqual(self.client.get(url).status_code, 302, url)
        for _ in range(5):
            self.client.post("/login/", {"username": "n", "password": "wrong"})
        r = self.client.post("/login/", {"username": "n", "password": "test-pass-12345"})
        self.assertEqual(r.status_code, 429)
        self.assertEqual(self.client.get("/healthz").status_code, 200)


class PasswordTests(Base):
    def link(self, name):
        out = StringIO()
        call_command("password_link", name, stdout=out)
        return "/" + out.getvalue().strip().split("/", 3)[3]

    def test_one_time_link_sets_password_once(self):
        self.client.logout()
        url = self.link("nermin")
        self.assertFalse(User.objects.get(username="nermin").has_usable_password())
        form_url = self.client.get(url).url
        self.assertContains(self.client.get(form_url), "new_password1")
        data = {"new_password1": "a-good-pass-2468", "new_password2": "a-good-pass-2468"}
        r = self.client.post(form_url, data)
        self.assertRedirects(r, "/password/saved/", fetch_redirect_response=False)
        self.assertRedirects(self.client.get(r.url), "/login/")
        self.assertTrue(self.client.login(username="nermin", password="a-good-pass-2468"))
        self.client.logout()
        self.assertContains(self.client.get(url), "اللينك مش شغال")

    def test_change_password_while_signed_in(self):
        self.assertContains(self.client.get("/password/"), "old_password")
        data = {"old_password": "test-pass-12345", "new_password1": "another-pass-2468",
                "new_password2": "another-pass-2468"}
        self.assertRedirects(self.client.post("/password/", data), "/password/saved/", fetch_redirect_response=False)
        self.assertEqual(self.client.get("/").status_code, 200)  # still signed in
        self.client.logout()
        self.assertEqual(self.client.get("/password/").status_code, 302)


class OpenAccessTests(Base):
    def test_open_only_when_switched_on(self):
        self.client.logout()
        self.assertEqual(self.client.get("/").status_code, 302)
        with override_settings(OPEN_ACCESS=True):
            self.assertEqual(self.client.get("/").status_code, 200)
            self.add("out", "100")
            self.assertNotContains(self.client.get("/more/"), "/logout/")
        self.assertEqual(Entry.objects.get(kind="out").created_by.username, "guest")
        self.assertFalse(User.objects.get(username="guest").has_usable_password())
        self.assertEqual(self.client.get("/").status_code, 302)


class QuickButtonTests(Base):
    def test_button_alone_fills_the_text(self):
        for kind, category in (("out", self.out), ("in", self.inc)):
            self.add(kind, "100", note="")
            self.assertEqual(Entry.objects.get(kind=kind).note, category.name)
        self.assertEqual(self.client.get("/history/").status_code, 200)

    def test_typed_text_alone_goes_to_other(self):
        self.add("out", "100", note="تصليح الغسالة", category="")
        entry = Entry.objects.get(kind="out")
        self.assertEqual((entry.note, entry.category.name), ("تصليح الغسالة", "حاجات تانية"))

    def test_needs_a_button_or_text(self):
        other = Category.objects.get(kind="out", name="حاجات تانية")
        self.assertContains(self.add("out", "100", note="", category=""), "اختاري زرار")
        self.assertContains(self.add("out", "100", note="", category=other.pk), "اكتبي ده بتاع إيه")
        self.assertFalse(Entry.objects.filter(kind="out").exists())

    def test_edit_to_another_button_renames(self):
        self.add("out", "100", note="")
        entry = Entry.objects.get(kind="out")
        self.assertEqual(self.client.get(f"/entry/{entry.pk}/edit/").context["form"].initial["note"], "")
