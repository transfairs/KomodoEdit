"""Django template syntax check, run in the user's Python with Django
(src/udl/skel/Django/pylib/djangoLinter3.py).

usage: django_template_check.py PATHNAME PROJECTPATH

PROJECTPATH is the settings module's directory with ".settings"
appended (or DJANGO_SETTINGS_MODULE's value). Error messages go to
stderr as "TemplateSyntaxError: <message>"; the exit code is 0 or 1.
Without Django in this Python there is no output and the code is 0.

This file is not imported by qtedit; it runs in a separate interpreter.
"""
import os
import sys


def load_template(pathname):
    try:
        from django.template import Template, TemplateSyntaxError
    except ImportError:
        return 0  # no Django in this Python: nothing to check
    with open(pathname, encoding="utf-8") as f:
        source = f.read()
    try:
        Template(source)
    except TemplateSyntaxError as ex:
        sys.stderr.write("TemplateSyntaxError: %s\n" % (ex.args[0] if ex.args else ex))
        return 1
    except Exception as ex:
        sys.stderr.write("Unexpected error: %s\n" % (ex.args[0] if ex.args else ex))
    return 0


def main(argv):
    pathname, project_path = argv[1:3]
    if os.path.dirname(project_path):
        # Komodo passes the directory of "project/settings.py" plus
        # ".settings": make "import project.settings" work.
        sys.path.insert(0, os.path.dirname(project_path))
        sys.path.insert(0, project_path)
    os.environ["DJANGO_SETTINGS_MODULE"] = os.path.basename(project_path)
    try:
        import django
        django.setup()  # tag libraries of the installed apps ({% load %})
    except Exception:
        pass
    return load_template(pathname)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
