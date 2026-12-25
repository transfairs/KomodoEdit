"""The UDL languages' lexer resources (.lexres), compiled from Komodo's
src/udl by qtedit.udl.luddite: tools/build_udl_lexers.py writes them
here, tests/test_luddite.py checks they are what src/udl compiles to."""
import os
import re

DIR = os.path.dirname(os.path.abspath(__file__))

# src/udl/Conscript's @lexers: (language, main .udl under src/udl/udl)
LANGUAGES = (
    ("LaravelBlade", "laravelblade-mainlex.udl"),
    ("Django", "django-mainlex.udl"),
    ("EJS", "ejs-mainlex.udl"),
    ("JSERB", "jserb-mainlex.udl"),
    ("Komodo Snippet", "ko-snippet-mainlex.udl"),
    ("HTML", "html-mainlex.udl"),
    ("Luddite", "luddite-mainlex.udl"),
    ("RHTML", "rhtml-mainlex.udl"),
    ("PHP", "php-mainlex.udl"),
    ("Smarty", "php-smarty-mainlex.udl"),
    ("Mason", "mason-mainlex.udl"),
    ("epMojo", "epMojo-mainlex.udl"),
    ("TemplateToolkit", "template-toolkit-mainlex.udl"),
    ("Twig", "twig-mainlex.udl"),
    ("XBL", "xbl-mainlex.udl"),
    ("XUL", "xul-mainlex.udl"),
    ("XML", "xml-mainlex.udl"),
    ("XSLT", "xslt-mainlex.udl"),
    ("ActionScript", "actionscript-mainlex.udl"),
    ("MXML", "mxml-mainlex.udl"),
    ("reStructuredText", "restructuredtext-mainlex.udl"),
    ("TracWiki", "tracwiki-mainlex.udl"),
    ("Docker", "docker-mainlex.udl"),
    ("R", "r-mainlex.udl"),
    ("Mustache", "mustache-mainlex.udl"),
    ("JSX", "jsx-mainlex.udl"),
    ("AngularJS", "angularjs-mainlex.udl"),
    ("Handlebars", "handlebars-mainlex.udl"),
    ("Jinja2", "jinja2-mainlex.udl"),
    ("Haml", "haml-mainlex.udl"),
)


def safe_name(language):
    """The file name luddite gives a language's lexer (Conscript's
    s/[^\\w\\d-_=+]+/_/g): "Komodo Snippet" -> "Komodo_Snippet"."""
    return re.sub(r"[^\w\d\-_=+]+", "_", language)


def path(language):
    """The .lexres for `language`, None if it has none."""
    candidate = os.path.join(DIR, safe_name(language) + ".lexres")
    return candidate if os.path.isfile(candidate) else None
