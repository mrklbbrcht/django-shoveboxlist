"""Measure how long rendering a whole shoveboxlist takes on this machine.

    python manage.py sbl_benchmark --records 200 1000 --repeat 7

It builds a temporary quote with the requested number of records (titles, items
and comments on several levels), renders the list as a logged-out user would see
it on page load or after a structural change, and rolls everything back.
The command only uses the public API (build + the widget template), so it can
also be copied into an older checkout to compare versions.
"""

import statistics
import time
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction
from django.template.loader import render_to_string
from django.test import RequestFactory

from kitchen.models import Quote, QuoteLine
from kitchen.shovebox import QuoteLines


class Rollback(Exception):
    pass


class Command(BaseCommand):
    help = "Time the rendering of a whole shoveboxlist (build + template)."

    def add_arguments(self, parser):
        parser.add_argument("--records", type=int, nargs="+", default=[50, 200, 1000])
        parser.add_argument("--repeat", type=int, default=5)

    def handle(self, *args, records, repeat, **options):
        self.stdout.write(f"{'records':>8} {'build ms':>9} {'render ms':>10} {'total ms':>9} {'KB':>7}")
        for count in records:
            try:
                with transaction.atomic():
                    quote = self.make_quote(count)
                    self.measure(quote, count, repeat)
                    raise Rollback
            except Rollback:
                pass

    def make_quote(self, count):
        quote = Quote.objects.create(description=f"Benchmark {count}")
        pattern = [(0, "T"), (1, "T"), (2, "N"), (2, "N"), (2, "N"), (1, "N"), (2, "C"), (1, "N")]
        lines = []
        for n in range(count):
            level, kind = pattern[n % len(pattern)]
            lines.append(QuoteLine(
                quote=quote, position=(n + 1) * 10, level=level, recordtype=kind,
                article=f"{10000000 + n}", description=f"Record {n} with a reasonably long description",
                quantity=Decimal(n % 7 + 1), unit_price=Decimal("12.50"),
            ))
        QuoteLine.objects.bulk_create(lines)
        return quote

    def measure(self, quote, count, repeat):
        request = RequestFactory().get("/")
        request.session = {}
        builds, renders, size = [], [], 0
        render_to_string(QuoteLines.template_name, QuoteLines.build(request, quote), request=request)  # warm up
        for _ in range(repeat):
            t0 = time.perf_counter()
            context = QuoteLines.build(request, quote)
            t1 = time.perf_counter()
            html = render_to_string(QuoteLines.template_name, context, request=request)
            t2 = time.perf_counter()
            builds.append((t1 - t0) * 1000)
            renders.append((t2 - t1) * 1000)
            size = len(html.encode())
        build, render = statistics.median(builds), statistics.median(renders)
        self.stdout.write(f"{count:>8} {build:>9.1f} {render:>10.1f} {build + render:>9.1f} {size / 1024:>7.0f}")
