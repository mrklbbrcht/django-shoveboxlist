from django.contrib import admin

from .models import Quote, QuoteLine


class QuoteLineInline(admin.TabularInline):
    model = QuoteLine
    extra = 0
    fields = ["position", "level", "recordtype", "article", "description",
              "unit_type", "unit", "quantity", "unit_price", "collapsed"]


@admin.register(Quote)
class QuoteAdmin(admin.ModelAdmin):
    inlines = [QuoteLineInline]
