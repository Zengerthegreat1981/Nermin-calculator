from django.db import migrations

DEFAULTS = {
    "out": [
        ("🛒", "سوبر ماركت وأكل"), ("🏠", "البيت والإيجار"), ("💡", "فواتير"), ("🚗", "مواصلات وبنزين"),
        ("👶", "الأولاد والتعليم"), ("💊", "صحة وعلاج"), ("👗", "لبس وتسوق"), ("🎉", "خروجات"),
        ("🤝", "جمعية"), ("🏦", "قروض وأقساط"), ("💳", "كريدت كارد"), ("🛡️", "تأمين"),
        ("🎁", "هدايا ومساعدات"), ("💵", "سحب كاش"), ("📦", "حاجات تانية"),
    ],
    "in": [
        ("❤️", "من جوزي"), ("🏦", "تحويل على البنك"), ("💼", "مرتب وشغل"), ("🤝", "قبض جمعية"),
        ("➕", "دخل تاني"),
    ],
}


def add(apps, schema_editor):
    Category = apps.get_model("money", "Category")
    for kind, items in DEFAULTS.items():
        for emoji, name in items:
            Category.objects.get_or_create(kind=kind, name=name, defaults={"emoji": emoji})


class Migration(migrations.Migration):
    dependencies = [("money", "0001_initial")]
    operations = [migrations.RunPython(add, migrations.RunPython.noop)]
