"""Komodo IDE's framework toolboxes (src/tools/Django, Flask, Drupal,
WordPress and Laravel; the Rails tools live with qtedit.rails).

Each is a folder of toolbox tools in tools/<name>, with the licenses of
the snippet collections they came from (MIT), imported into a toolbox
with Import > <name> Tools in the toolbox's menus (toolboxPanel.p.xul
toolbox2ContextMenu_import<name>Tools, toolbox2_command.p.js
importFramework_<name> and importFramework_common), in Komodo's order:
Django, Flask, Rails, Drupal, WordPress, Laravel.

- Django: snippets for templates (tags and blocks), forms, models,
  class-based views and admin classes, and Python debugging lines;
- Flask: snippets for an app, routes, templates, cookies, uploads,
  logging, test requests and config classes;
- Drupal: module, menu, .info and install snippets, and the PHP
  debugging userscripts;
- WordPress: plugin, theme, widget, post type, taxonomy, query, cron and
  admin snippets, the Plugin API's functions, and the PHP debugging
  userscripts;
- Laravel: Eloquent model and controller snippets, the PHP debugging
  userscripts, and IDE-Helper: Install IDE-Helper and Generate
  IDE-Helper (commands) and the Setup IDE-Helper tutorial.

The PHP debugging userscripts are JavaScript macros: Configure Mapped
URI maps the web server's address to its webroot (a local or remote
folder) in the Mapped URIs preference, Debug File opens the current file
through that mapping with XDEBUG_SESSION_START in a browser, Generate
Debug Config starts listening for debugging connections and writes the
php.ini lines for Xdebug into a new buffer.

Most snippets are EJS snippets (treat_as_ejs, rendered by
js_macros.render_ejs), some of them calling require("ko/editor").

Ported with changes:
- the debug config is for Xdebug 3 (xdebug.mode, client_host,
  client_port, start_with_request=trigger), with Xdebug 2's lines as
  comments, and says to accept connections from other machines when the
  server is elsewhere; Komodo's had Xdebug 2's settings only and
  zend_extension_ts, which PHP dropped in 5.3;
- the Django snippets use what Django has now: ForeignKey and
  OneToOneField get on_delete (Django 2), IPAddressField is
  GenericIPAddressField (Django 1.9 dropped it), models.NullBooleanField
  is BooleanField(null=True) (Django 4), CommaSeparatedIntegerField is a
  CharField with validate_comma_separated_integer_list (Django 2),
  XMLField is a TextField (Django 1.4 dropped it), PhoneNumberField and
  USStateField name their packages (django-phonenumber-field,
  django-localflavor: they never were in Django), ifequal / ifnotequal
  are {% if a == b %} / {% if a != b %} and ssi is include (Django 4 and
  1.10 dropped them), and the full Model's get_absolute_url uses
  reverse() instead of models.permalink (Django 2.1 dropped it);
- the WordPress widget uses __construct and parent::__construct and
  registers itself with a closure: PHP 8 dropped PHP 4 style
  constructors and create_function, WordPress 4.3 WP_Widget::WP_Widget;
- Laravel's IDE-Helper tutorial says that Laravel 5.5 and later find
  the service provider without config/app.php.

Komodo bugs not copied:
- 11 WordPress snippets (wp_plugin_wrapper, wp_enqueue_scripts,
  nav_menu, wp_meta_box, wp_enqueue, wp_admin_notice, wp_submenu_page,
  wp-config, wp_plugin_sin, wp_menu_page, wp_enqueue_script) were the
  JSON format in .ktf files, which Komodo reads only in the clean
  format: they never appeared in the toolbox. They are clean tools now;
- many WordPress snippets still held TextMate snippet syntax (${1:x},
  nested ${2:${3:...}} groups, $1, ${TM_PHP_OPEN_TAG:php}, \\$, \\`) or
  what a converter made of it ("[[%tabstop6:placeholder 6]]:" and stray
  "}"), inserted as it was: sidebar, schedule_event, register_event,
  register_schedule, register_sidebar, register_taxonomy,
  register_post_type, theloop, widget, readme, theme_head, shortcode,
  WP_Query, nav_menu, wp_meta_box, wp_enqueue, wp-config, wp_admin_notice,
  wp_submenu_page, wp_menu_page and wp_plugin_wrapper use Komodo's
  tabstops, linked where TextMate repeated a field; so do Django's
  stacked and tabular inlines ("[[%tabstop2:${1]]}", and indentation
  that was a Python IndentationError) and Laravel's scope;
- WordPress: apply_filters opened a comment it never closed (the
  call was part of the comment), do_action wrote "$arg = args,", post
  missed the ">" of its <div> and had "&amp;hellip;", wp-config had
  "&amp;", register_schedule used gettext's _() for WordPress' __(),
  cptm said "book" (from WordPress' example) for the post type and used
  $post_ID and $post without getting the post, ruh registered the
  functions its tabstops named but defined your_prefix_activate and
  your_prefix_uninstall, register_post_type had "Singular Namee" and
  "text-domains", and register_taxonomy set query_var twice; RDH was a
  Text snippet (its abbreviation didn't expand in PHP) and nav_menu a
  Text snippet with its EJS comment inserted literally;
- Laravel: the docblocks' class names (\\Illuminate\\Database\\...) had
  four backslashes for each one, scope returned $this instead of the
  query and its docblock held a TextMate field, casts started with a
  stray space;
- Flask: the Flask snippet returned "1:Hello World}" (a converted
  ${1:Hello World}), future imported unicode_laterals, reqCookie called
  request.cookies.get$(...), testReq and ftreq asserted "assert.method";
  the "<% // ... %>" comment of config, copyright, future and init
  swallowed their first line in Komodo's EJS (the code ran on with the
  next line, and a line comment ended at its end only);
- Django: {% load "x" %} quoted the library name, ModelForm's Meta
  model was "MODELNAME1" while the class was MODELNAMEForm, the Models'
  __str__ returned None (a TypeError in the admin) and the full Model's
  save() didn't save;
- Drupal: drinstall's CREATE TABLE missed a comma before PRIMARY KEY
  and had one after it, drmenu set 'type' to the string
  'MENU_NORMAL_ITEM' instead of the constant;
- the PHP debugging userscripts: WordPress' Configure Mapped URI called
  require("ko/dialogs").customButtons, which the SDK doesn't have (its
  open() is what the other two used), so it always failed; a cancelled
  remote folder browser was a TypeError; Debug File was a TypeError
  without a saved file; Generate Debug Config wrote zend_extension_ts
  without its closing quote, wrote "null" when no Xdebug library was
  chosen and said "No navigate";
- EJS: Komodo's compiler dropped the newline after a code tag with a
  pattern that ran on past the tag's own "%>" up to the next "%>" with a
  newline after it, so in "<% for (...) { %>x<%= i %>\\n<% } %>" the
  newline of the loop's body went; only a newline right after a code
  tag is dropped here;
- Laravel's IDE-Helper: Generate IDE-Helper ran in "%p\\\\blog" (a folder
  of the author's own site, with Windows' separator) and was named
  "Regenerate IDE-helper" while the tutorial says Generate IDE-Helper;
  the tutorial said "i%/sitename" for "%p/sitename", and its logic was a
  copy of its meta information instead of JavaScript.
"""
import os

TOOLS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools")
# (name, label): src/tools/<name>, komodo.dtd import<name>Toolbox.label.
FRAMEWORKS = (
    ("Django", "Django Tools"),
    ("Flask", "Flask Tools"),
    ("Drupal", "Drupal Tools"),
    ("WordPress", "WordPress Tools"),
    ("Laravel", "Laravel Tools"),
)

_registered = False


def tools_dir(name):
    return os.path.join(TOOLS_DIR, name)


def ensure_registered():
    """The five toolboxes for the toolbox's Import menus."""
    global _registered
    if _registered:
        return
    _registered = True
    from qtedit.toolbox import operations
    for name, label in FRAMEWORKS:
        operations.register_framework_tools(name, label, tools_dir(name))
