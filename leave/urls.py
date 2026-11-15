from django.urls import path

from . import views

app_name = "leave"

urlpatterns = [
    path("", views.balances, name="balances"),
    path("opening/", views.opening, name="opening"),
    path("<int:emp_id>/correct/", views.correct, name="correct"),
    path("entry/<int:entry_id>/delete/", views.delete_entry, name="delete_entry"),
]
