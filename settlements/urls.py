from django.urls import path

from . import views

app_name = "settlements"

urlpatterns = [
    path("", views.index, name="index"),
    path("employee/<int:emp_id>/", views.for_employee, name="for_employee"),
    path("<int:pk>/", views.detail, name="detail"),
    path("<int:pk>/statement/", views.statement, name="statement"),
    path("<int:pk>/work-out/", views.work_out_again, name="work_out"),
    path("<int:pk>/settle/", views.settle, name="settle"),
    path("<int:pk>/reopen/", views.reopen, name="reopen"),
    path("<int:pk>/delete/", views.delete, name="delete"),
    path("<int:pk>/signed/", views.upload_signed, name="upload_signed"),
    path("<int:pk>/signed-copy/", views.signed_copy, name="signed_copy"),
]
