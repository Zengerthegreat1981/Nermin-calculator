from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.views import LogoutView
from django.urls import path

from . import views as v

urlpatterns = [
    path("", v.home, name="home"),
    path("login/", v.Login.as_view(), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("start/", v.setup, name="setup"),
    path("start/fix/", v.fix_opening, name="fix_opening"),
    path("add/<str:kind>/", v.add, name="add"),
    path("entry/<int:pk>/edit/", v.edit, name="edit"),
    path("entry/<int:pk>/cancel/", v.cancel, name="cancel"),
    path("history/", v.history, name="history"),
    path("dashboard/", v.dashboard, name="dashboard"),
    path("check/", v.check, name="check"),
    path("check/adjust/", v.adjust, name="adjust"),
    path("tasks/", v.tasks, name="tasks"),
    path("tasks/new/", v.task_form, name="task_new"),
    path("tasks/<int:pk>/", v.task_form, name="task_edit"),
    path("tasks/<int:pk>/archive/", v.task_archive, name="task_archive"),
    path("tasks/<int:pk>/pay/<str:period>/", v.pay, name="pay"),
    path("tasks/<int:pk>/skip/<str:period>/", v.skip, name="skip"),
    path("categories/", v.categories, name="categories"),
    path("more/", v.more, name="more"),
    path("export.csv", v.export, name="export"),
    path("healthz", login_not_required(v.healthz)),
]
