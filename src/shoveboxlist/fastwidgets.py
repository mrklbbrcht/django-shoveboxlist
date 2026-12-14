"""A fast path for rendering the standard widgets in the cells of a list.

Django renders every widget through its own template. For a list of 1 000 records
with six editable columns that is 6 000 template renders, the largest part of the
time to show a list. For the common widgets (text, number, e-mail, URL, text area,
select, checkbox) this module writes the same HTML directly: what does not change
per record (type, class, step, maxlength, the options of a select, ...) is
prepared once per column, per cell only the value, the id and the URL are filled
in. Every other widget, and every subclass with its own template or render(),
goes through widget.render() as before; tests compare both paths.
"""

from django import forms
from django.forms.utils import flatatt
from django.utils.html import escape
from django.utils.safestring import mark_safe

# Exactly these classes (not subclasses): their HTML is known.
INPUTS = {forms.TextInput, forms.NumberInput, forms.EmailInput, forms.URLInput}
FAST = INPUTS | {forms.Textarea, forms.Select, forms.CheckboxInput}


def _plain_choices(choices):
    """The choices as (value, label) strings, or None when there are option groups."""
    result = []
    for value, label in choices:
        if isinstance(label, (list, tuple)):
            return None
        result.append(("" if value is None else str(value), str(label)))
    return result


def make_renderer(widget, name: str, static_attrs: dict):
    """A function (value, dynamic_attrs) -> HTML for this column, or None when the
    widget has to go through widget.render()."""
    if type(widget) not in FAST:
        return None
    attrs = widget.build_attrs(widget.attrs, static_attrs)
    escaped_name = escape(name)

    if type(widget) in INPUTS:
        head = f'<input type="{escape(widget.input_type)}" name="{escaped_name}"'

        def render(value, dynamic):
            formatted = widget.format_value(value)
            value_attr = "" if formatted is None else f' value="{escape(formatted)}"'
            return f"{head}{value_attr}{flatatt({**attrs, **dynamic})}>"

        return render

    if type(widget) is forms.Textarea:
        def render(value, dynamic):
            formatted = widget.format_value(value)
            return (f'<textarea name="{escaped_name}"{flatatt({**attrs, **dynamic})}>\n'
                    f'{escape(formatted) if formatted else ""}</textarea>')

        return render

    if type(widget) is forms.CheckboxInput:
        head = f'<input type="checkbox" name="{escaped_name}"'

        def render(value, dynamic):
            checked = widget.check_test(value)
            formatted = widget.format_value(value)
            value_attr = "" if formatted is None else f' value="{escape(formatted)}"'
            extra = {"checked": True} if checked else {}
            return f"{head}{value_attr}{flatatt({**attrs, **dynamic, **extra})}>"

        return render

    # Select: the options are written once; per cell only "selected" moves.
    if widget.allow_multiple_selected:
        return None
    choices = _plain_choices(widget.choices)
    if choices is None:
        return None
    options = "".join(f'<option value="{escape(v)}">{escape(label)}</option>' for v, label in choices)

    def render(value, dynamic):
        selected = "" if value is None else str(value)
        marker = f'<option value="{escape(selected)}">'
        html = options.replace(marker, f'<option value="{escape(selected)}" selected>', 1)
        return f'<select name="{escaped_name}"{flatatt({**attrs, **dynamic})}>{html}</select>'

    return render


def render_html(html: str):
    return mark_safe(html)
