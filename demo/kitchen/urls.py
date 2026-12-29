from django.urls import include, path

from . import views
from .shovebox import QuoteLines

app_name = "kitchen"

urlpatterns = [
    path("", views.index, name="index"),
    path("quote/<int:pk>/", views.quote, name="quote"),
    path("quote/<int:pk>/reference/", views.reference, name="reference"),
    path("quote/<int:parent_pk>/lines/", include(QuoteLines.urls())),
]
