from django.shortcuts import get_object_or_404, redirect, render

from .models import Quote


def index(request):
    first = Quote.objects.order_by("pk").first()
    return redirect(first) if first else redirect("admin:kitchen_quote_add")


def quote(request, pk):
    return render(
        request,
        "kitchen/quote.html",
        {"quote": get_object_or_404(Quote, pk=pk), "quotes": Quote.objects.order_by("pk")},
    )
