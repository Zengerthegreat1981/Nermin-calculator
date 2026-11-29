# حسابات نرمين

تطبيق ويب (موبايل أولاً) لمتابعة الدخل والمصروف ورقم البنك. Django 5.2 + MySQL 8.4.

## اللي فيه

- **الرئيسية:** رصيد البنك، زرار دخل وزرار مصروف، التزامات لسه ما اتدفعتش، والمتاح بعدها.
- **الحركات:** كل شهر، بحث، الرصيد بعد كل حركة، تصحيح وإلغاء.
- **تاسكس:** المدفوعات الشهرية (إيجار، جمعية، قرض، تأمين، كريدت كارد). إضافة وتعديل وشيل، وعدد أقساط اختياري.
- **داشبورد:** دخل ومصروف الشهر، توزيع الصرف على البنود، آخر ٦ شهور، أكبر المصاريف.
- **مطابقة البنك:** تكتب رقم البنك، التطبيق يطلّع الفرق ويقترح تسجيل الحاجة الناقصة.
- **تنزيل Excel (CSV)** من صفحة «المزيد».

## قواعد الحساب

- الرصيد = رصيد البداية + الدخل − المصروف ± التسويات.
- **مفيش حاجة بتتمسح:** الإلغاء والتصحيح بيسيبوا القديم ظاهر مشطوب، والتاسك اللي بتتشال بتتأرشف.
- المشتريات بالكريدت كارد ما بتتسجلش مصروف وقت الشراء، لأنها ما بتخرجش من البنك. بتتسجل لما الكارت يتسدد.
- أي سحب كاش من البنك بيتسجل مصروف («سحب كاش»).

## التشغيل على الجهاز

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

```bash
cp .env.example .env && docker compose -f docker-compose.dev.yml up -d
```

```bash
.venv/bin/python manage.py migrate && .venv/bin/python manage.py createcachetable
```

```bash
.venv/bin/python manage.py createsuperuser
```

```bash
.venv/bin/python manage.py runserver 127.0.0.1:8905
```

الاختبارات (محتاجة MySQL شغال):

```bash
set -a; . ./.env; set +a; DJANGO_ALLOWED_HOSTS=testserver .venv/bin/python manage.py test money
```

## النشر على السيرفر

التطبيق له قاعدة بيانات MySQL لوحده، منفصلة عن أي موقع تاني على نفس السيرفر.

1. أضف DNS record من النوع A للعنوان المختار على IP السيرفر.
2. `git clone` للريبو في `/srv/nermin`.
3. `cp deploy/env.example deploy/.env`، املأ القيم، ثم `chmod 600 deploy/.env`.
4. `docker compose -f deploy/compose.yml --env-file deploy/.env up -d --build`
5. اعمل لينك لكل شخص، يفتحه ويختار الباسورد بنفسه (بيشتغل مرة واحدة ولمدة ٣ أيام، وبيعمل الحساب لو مش موجود). ولو حد نسي الباسورد، اعمل لينك جديد:
   `docker compose -f deploy/compose.yml --env-file deploy/.env exec web python manage.py password_link nermin`
6. انسخ `deploy/nginx.conf` إلى `/etc/nginx/sites-available/`، غيّر `SITE_HOST`، فعّله، ثم `certbot --nginx -d <العنوان>`.
7. ضيف `deploy/backup.sh` في crontab (السطر مكتوب جوه الملف). النسخ بتتحفظ على نفس السيرفر، فانسخها كمان برّه السيرفر.

## ممنوع

- رفع `.env` أو أي نسخة من قاعدة البيانات على GitHub.
- `docker compose down -v` على السيرفر: بيمسح قاعدة البيانات.
