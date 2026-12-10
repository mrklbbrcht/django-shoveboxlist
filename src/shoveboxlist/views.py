from django.core.exceptions import PermissionDenied
from django.template.response import TemplateResponse
from django.views import View


class ShoveboxView(View):
    config = None  # set through as_view(config=...)

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.parent = self.config.get_parent(request, kwargs["parent_pk"])
        if not self.config.has_permission(request, self.parent):
            raise PermissionDenied


class ListView(ShoveboxView):
    """GET: the whole widget as an HTML fragment (used by htmx to refresh it)."""

    def get(self, request, *args, **kwargs):
        context = self.config.build(request, self.parent)
        return TemplateResponse(request, self.config.template_name, context)
