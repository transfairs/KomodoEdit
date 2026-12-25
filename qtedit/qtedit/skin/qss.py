"""Builds qtedit's Qt stylesheet from Komodo's compiled skin CSS.

Every value below is looked up by the Komodo selector that styles the
equivalent XUL element (see css.py), never typed in by hand, so switching
the snapshot to another Komodo skin/scheme restyles qtedit the same way.
QSS has no box-shadow, so Komodo's inset-shadow underlines and focus rings
become borders of the same width and color.

Widgets opt into Komodo-specific rules via objectName, named after the XUL
element id they stand in for (e.g. "tabbed-view" for the editor tab bar).
"""
import re
import subprocess

from PySide6.QtGui import QColor, QFont, QFontMetrics, QFontMetricsF, QPalette
from PySide6.QtWidgets import QApplication, QStyleFactory

from qtedit import shell
from qtedit.skin.css import komodo_stylesheet, load_colors

_LENGTH_RE = re.compile(r"(-?[\d.]+)(px|rem|em)?$")
_SHADOW_RE = re.compile(r"(inset\s+)?(-?\d+)px\s+(-?\d+)px\s+(-?\d+)px\s+(-?\d+)px\s+(.+)$")


def _px(value, rem_px, default=0):
    """'1.6rem' / '32px' / '0' -> integer pixels."""
    if value is None:
        return default
    match = _LENGTH_RE.match(value.strip())
    if not match:
        return default
    number = float(match.group(1))
    if match.group(2) in ("rem", "em"):
        # Gecko keeps the fractional rem and snaps the result down:
        # 1.6rem at 14.67px is 23px, not 1.6 * 15 = 24.
        return int(number * rem_px + 1e-6)
    return round(number)


def _box(value, rem_px):
    """CSS shorthand ('2px 6px', '0 6px', '0.2rem 4px') -> 'Tpx Rpx Bpx Lpx'."""
    parts = [_px(p, rem_px) for p in value.split()]
    while len(parts) < 4:
        parts.append(parts[len(parts) - 2] if len(parts) >= 2 else parts[0])
    return " ".join(f"{p}px" for p in parts[:4])


def _shadow(value):
    """'inset 0px -2px 0px 0px #202024' -> (spread_or_offset_px, color)."""
    match = _SHADOW_RE.match(value.strip())
    if not match:
        return 0, None
    _inset, x, y, _blur, spread, color = match.groups()
    return max(abs(int(x)), abs(int(y)), int(spread)), color.strip()


def _faded(color, opacity):
    """Komodo fades labels with `opacity`; QSS can't, so bake it into the
    text color."""
    q = QColor(color)
    return f"rgba({q.red()}, {q.green()}, {q.blue()}, {float(opacity)})"


_rem_px = None
_menu_style = None


def menu_style():
    """The KomodoMenuStyle apply() installed (QApplication.style() is the
    stylesheet style wrapping it), or None."""
    return _menu_style


def rem_px():
    """1rem in pixels as apply() set it up (the UI font's size), for
    widgets that size themselves from Komodo's rem lengths."""
    if _rem_px is not None:
        return _rem_px
    font = QApplication.font()
    return font.pixelSize() if font.pixelSize() > 0 else font.pointSizeF() * 96 / 72


def build_qss(rem_px, line_px):
    """line_px: height of one line of UI text, used to turn Komodo's
    min-heights into padding where QSS ignores min-height."""
    css = komodo_stylesheet()
    c = load_colors()
    rule = css.rule

    root = rule(":root")

    # Menubar: Komodo 12 draws it as a toolbar inside #toolbox_main; the
    # menus sit in a toolbaritem that carries the bar color.
    menubar_bg = rule("#komodo_main #toolbox_main toolbar toolbaritem")["background"]
    menu = rule("menu")
    # Centre the text in min-height; an odd remainder goes below.
    menubar_extra = max(0, _px(menu["min-height"], rem_px) - line_px)
    menubar_pad_top, menubar_pad_bottom = menubar_extra // 2, menubar_extra - menubar_extra // 2
    popup_box = rule("menupopup > .popup-internal-box")
    popup_item = rule("menuitem")
    popup_active = rule("menupopup menuitem[_moz-menuactive=\"true\"]")

    # Editor tabs (#tabbed-view > tabs) and pane tabs (ko-pane tabs) are
    # both non-embedded <tabs>, so the generic :not(.embedded) > tabs rules
    # style both; Qt tab bars opt in with the koTabs property.
    tabs = rule(":not(.embedded) > tabs")
    tab = rule("tab")
    tab_strip = rule(":not(.embedded) > tabs tab")
    # Unselected tabs reserve the underline's space with a transparent
    # border, so selecting one doesn't shift the label.
    tab_unselected = rule(":not(.embedded) > tabs tab:not([selected])")
    tab_selected = rule(":not(.embedded) > tabs tab[selected]")
    tab_hover = rule(":not(.embedded) > tabs tab:not([selected]):hover")
    tab_shadow_width, tab_shadow_color = _shadow(tabs["box-shadow"])
    file_tab = rule('tab[type="file-tab"]')
    # The strip's min-height is the tab's outer height (Komodo: 32px, the
    # selected underline included); QSS min-height is the content box.
    tab_padding = [int(p[:-2]) for p in _box(tab["padding"], rem_px).split()]
    tab_content_height = (_px(tab_strip["min-height"], rem_px) - tab_padding[0] - tab_padding[2]
                          - _px(tab_selected["border-bottom"].split()[0], rem_px))

    icon_tab = rule('#komodo_main ko-pane[type="icons"] tab')
    # Vertical pane tabs: a contrast strip with a line on the inner edge;
    # the selected tab's underline moves to that edge.
    vertical_tabs = rule('#komodo_main ko-pane[type="vertical"] tabs')
    vertical_tab = rule('#komodo_main ko-pane[type="vertical"] tab')
    vertical_left = rule('#komodo_main ko-pane[type="vertical"]#workspace_left_area tabs')
    vertical_left_selected = rule('#komodo_main ko-pane[type="vertical"]#workspace_left_area tab[selected]')
    vertical_right = rule('#komodo_main ko-pane[type="vertical"]#workspace_right_area tabs')
    vertical_right_selected = rule('#komodo_main ko-pane[type="vertical"]#workspace_right_area tab[selected]')
    select_button = rule(".tabs-select-button > .toolbarbutton-icon-box:before")

    # Classic statusbar mode (ui.classic.statusbar) overrides the base rule;
    # without it the statusbar sits above the editor (koClassic false).
    statusbar_top = rule("#komodo_main statusbar")
    statusbar = {
        **statusbar_top,
        **rule('#komodo_main[classic-statusbar="true"] statusbar'),
    }
    statusbar_label = rule("#komodo_main statusbar statusbarpanel > label")
    statusbar_text = _faded(root["color"], statusbar_label["opacity"])
    crumb_text = rule('[anonid="breadcrumbBar"] .breadcrumb .toolbarbutton-text')
    crumb_hover = rule('[anonid="breadcrumbBar"] .breadcrumb:hover .toolbarbutton-text')
    crumb_arrow = rule('[anonid="breadcrumbBar"] .breadcrumb .breadcrumb-arrow')
    crumbs = rule('[anonid="breadcrumbBar"]')

    hud = rule(".hud")
    disabled_opacity = rule('[disabled="true"]')["opacity"]
    readonly_opacity = rule('textbox[readonly="true"] input').get("opacity", disabled_opacity)
    not_found = rule("ko-findbar.ko-findbar-status-not-found .ko-findbar-textbox > *")
    not_found_bg = re.search(r"rgba?\([^)]*\)", not_found["box-shadow"]).group(0)

    find_wrap = rule("#find-box-wrap")
    find_closer = rule("#find-box-closer")
    _closer_width, closer_hover_color = _shadow(rule("#find-box-closer:hover")["box-shadow"])
    glyph_button = rule("#find-next-btn")

    scrollbar = rule("scrollbar")
    scrollbar_v = rule('scrollbar[orient="vertical"]')
    scrollbar_h = rule('scrollbar[orient="horizontal"]')
    thumb = rule("scrollbar thumb")

    textbox = rule("textbox")
    dropmarker_width = _dropmarker_width(rem_px)
    focus_width, focus_color = _shadow(
        rule('textbox:not([disabled="true"]):not([readonly]):focus')["box-shadow"]
    )
    button = rule("button")
    # Regular (styled) buttons; .unstyled/.button-toolbar-a are the
    # exceptions in Komodo, not the rule.
    styled_button = rule(':not(button) > button:not(.button-toolbar-a):not(.unstyled):not(.spinbuttons-button)')
    styled_button_hover = rule(
        ':not(button) > button:not(.button-toolbar-a):not(.unstyled):not(.spinbuttons-button):hover')
    checkbox = rule("checkbox")
    checkbox_checked = rule('checkbox.label-only[checked="true"]')
    # Dialog windows (:root that is neither the main window nor a page)
    # put group box bodies on a lighter background, nested ones lighter
    # still.
    dialog_root = rule(":root:not(#komodo_main):not(page):not(.embedded)")
    dialog_groupbox_body = rule(":root:not(#komodo_main):not(page) .groupbox-body")
    dialog_nested_groupbox_body = rule(":root:not(#komodo_main):not(page) .groupbox-body .groupbox-body")
    caption_label = rule("caption label")
    caption_font = QFont(QApplication.font())
    caption_font.setPixelSize(_px(caption_label["font-size"], rem_px))
    caption_font.setBold(True)
    # line-height via padding: half the leading each side, which may be
    # negative (Gecko lets the glyphs overflow the line box).
    caption_leading = _px(caption_label["line-height"], rem_px) - QFontMetrics(caption_font).height()
    caption_pad = [int(p[:-2]) for p in _box(caption_label["padding"], rem_px).split()]
    # <label>'s toolkit margins (xul.css: 1px 6px 2px 6px), measured in
    # Komodo's prefs window; the horizontal ones are the caption's.
    caption_pad[0] += caption_leading // 2 + 1
    caption_pad[2] += caption_leading - caption_leading // 2 + 2

    workspace_splitter = rule('#komodo_main splitter.workspace_splitter[orient="horizontal"]')
    workspace_left_splitter = rule("#komodo_main splitter#workspace_left_splitter")
    splitter = rule("splitter:not(.workspace_splitter)")

    workspace_net = (_px(workspace_splitter["width"], rem_px)
                     + _px(workspace_left_splitter["margin-left"], rem_px))
    tree = rule("tree:not(.bg_transparent) .tree-rows")
    tree_transparent = rule("tree.bg_transparent .tree-rows")
    status_toolbar = rule(".status-toolbar")
    tree_header = rule("tree:not(.bg_transparent) treecol")
    tree_selected = rule("treechildren::-moz-tree-row(selected)")

    return f"""
QWidget {{
    background: {root["background"]};
    color: {root["color"]};
}}

QMenuBar {{
    background: {menubar_bg};
    color: {c["foreground-special"]};
    padding: 0;
    spacing: 0;  /* XUL menus sit edge to edge, only their own padding */
}}
QMenuBar::item {{
    background: transparent;
    padding: {menubar_pad_top}px {_px(menu["padding"].split()[1], rem_px)}px {menubar_pad_bottom}px;
}}
QMenuBar::item:selected, QMenuBar::item:pressed {{
    background: {popup_active["background"]};
    color: {popup_active["color"]};
}}

/* Popup menus are drawn by menu_style.py; a background here would make
   the stylesheet style draw their items itself. */
QMenu {{
    background: none;
    color: {popup_item["color"]};
}}

QTabBar[koTabs="true"] {{
    border-bottom: {tab_shadow_width}px solid {tab_shadow_color};
}}
QTabBar[koTabs="true"]::tab {{
    background: transparent;
    color: {tab["color"]};
    padding: {_box(tab["padding"], rem_px)};
    min-height: {tab_content_height}px;
    max-width: {file_tab["max-width"]};
    border: 0;
    border-bottom: {tab_unselected["border-bottom"]};
}}
QTabBar[koTabs="true"]::tab:hover:!selected {{
    border-bottom: {tab_hover["border-bottom"]};
}}
QTabBar[koTabs="true"]::tab:selected {{
    border-bottom: {tab_selected["border-bottom"]};
}}
QTabBar[koPaneType="icons"]::tab {{
    padding: {_box(icon_tab["padding"], rem_px)};
}}
QTabBar[koPaneType="vertical"] {{
    background: {vertical_tabs["background"]};
    border: 0;
}}
QTabBar[koPaneType="vertical"][koPanePosition="left"],
QTabBar[koPaneType="vertical"][koPanePosition="bottom"] {{
    border-right: {vertical_left["border-right"]};
}}
QTabBar[koPaneType="vertical"][koPanePosition="right"] {{
    border-left: {vertical_right["border-left"]};
}}
QTabBar[koPaneType="vertical"]::tab {{
    border: 0;
    padding: {_box(vertical_tab["padding"], rem_px)};
    min-height: 0;
    min-width: 0;
    max-width: none;
}}
QTabBar[koPaneType="vertical"]::tab:left {{
    padding-left: 4px;
    padding-right: 4px;
    margin-right: 1px;
    border-right: 2px solid transparent;
}}
QTabBar[koPaneType="vertical"]::tab:right {{
    padding-left: 4px;
    padding-right: 4px;
    margin-left: 1px;
    border-left: 2px solid transparent;
}}
QTabBar[koPaneType="vertical"]::tab:left:selected {{
    border-right: {vertical_left_selected["border-right"].replace(" !important", "")};
}}
QTabBar[koPaneType="vertical"]::tab:right:selected {{
    border-left: {vertical_right_selected["border-left"].replace(" !important", "")};
}}
#koSidebarTabs {{
    border-bottom: {tab_shadow_width}px solid {tab_shadow_color};
}}
#koSidebarLabel {{
    color: {tab["color"]};
}}
#koSidebarTabs QToolButton {{
    color: {select_button["color"]};
    border: 0;
    padding: 0 6px;
}}
#koSidebarTabs QToolButton::menu-indicator {{
    image: none;
}}

QStatusBar {{
    background: {statusbar["background"]};
    border: 0;
    border-top: {statusbar["border-top"]};
    min-height: {_px(statusbar["height"], rem_px) - 1}px;
    max-height: {_px(statusbar["height"], rem_px) - 1}px;
    color: {statusbar_text};
}}
QStatusBar[koClassic="false"] {{
    border-top: 0;
    border-bottom: {statusbar_top.get("border-bottom", "0")};
    min-height: {_px(statusbar_top.get("height", "28px"), rem_px) - 1}px;
    max-height: {_px(statusbar_top.get("height", "28px"), rem_px) - 1}px;
}}
QStatusBar QWidget {{
    background: transparent;
}}
QStatusBar QLabel {{
    color: {statusbar_text};
    padding: {_box(statusbar_label["padding"], rem_px)};
    margin: {_box(statusbar_label["margin"], rem_px)};
}}
QStatusBar QToolButton {{
    color: {statusbar_text};
    border: 0;
    background: transparent;
    padding: {_box(crumb_text["padding"], rem_px)};
    border-radius: {crumb_text["border-radius"]};
}}
QStatusBar QToolButton:hover {{
    background: {crumb_hover["background"]};
    color: {crumb_hover["color"]};
}}
QStatusBar QToolButton::menu-indicator {{
    width: 0;
}}
QStatusBar::item {{
    border: 0;
}}
QWidget#breadcrumbBar {{
    margin: {_box(crumbs["margin"], rem_px)};
}}
QLabel#breadcrumb-arrow {{
    font-family: icomoon;
    font-size: {crumb_arrow["font-size"]};
    color: {crumb_arrow["color"]};
    margin: {_box(crumb_arrow["margin"], rem_px)};
    padding: 0;
}}

QWidget#ko-findbar {{
    background: {hud["background"]};
    color: {hud["color"]};
}}
QWidget#ko-findbar QLabel {{
    background: transparent;
    color: {hud["color"]};
}}
QLineEdit#ko-findbar-textbox[notFound="true"] {{
    background: {not_found_bg};
    color: {not_found["color"]};
}}

QWidget#find-box-closer {{
    min-height: {find_closer["height"]};
    max-height: {find_closer["height"]};
}}
QWidget#find-box-closer:hover {{
    border-top: 4px solid {closer_hover_color};
}}
QWidget#find-box-wrap {{
    padding: {_box(find_wrap["padding"], rem_px)};
}}
QWidget#findReplaceWrap QToolButton {{
    background: transparent;
    border: 0;
    padding: 2px;
}}
QPushButton#find-next-btn, QPushButton#find-prev-btn {{
    padding: {glyph_button["padding"]};
    max-width: {glyph_button["max-width"]};
}}

QScrollBar {{
    background: {scrollbar["background"]};
    border: {scrollbar["border"]};
    margin: {scrollbar["margin"]};
}}
QScrollBar:vertical {{
    width: {_px(scrollbar_v["min-width"], rem_px)}px;
}}
QScrollBar:horizontal {{
    height: {_px(scrollbar_h["min-height"], rem_px)}px;
}}
QScrollBar::handle {{
    background: {thumb["background"]};
    border: {thumb["border"]};
}}
QScrollBar::add-line, QScrollBar::sub-line {{
    width: 0;
    height: 0;
    border: 0;
}}
QScrollBar::add-page, QScrollBar::sub-page {{
    background: transparent;
}}

QLineEdit, QComboBox, QSpinBox, QPlainTextEdit#textbox {{
    background: {textbox["background"]};
    color: {textbox["color"]};
    border-radius: {textbox["border-radius"]};
    padding: {_box(textbox["padding"], rem_px)};
    margin: {_box(textbox["margin"], rem_px)};
    min-height: {_px(textbox["min-height"], rem_px)}px;
    border: {focus_width}px solid transparent;
}}
QLineEdit:focus, QSpinBox:focus {{
    border-color: {focus_color};
}}
/* [disabled="true"] {{ opacity }}: the whole box fades, background too */
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {{
    background: {_faded(textbox["background"], disabled_opacity)};
    color: {_faded(textbox["color"], disabled_opacity)};
}}
/* textbox[readonly="true"] input {{ opacity }}: only the text fades */
QLineEdit[readOnly="true"] {{
    color: {_faded(textbox["color"], readonly_opacity)};
}}
/* menulist: no focus ring; its dropmarker is a bare glyph at the right of
   the padding box, which skin/menulist.py paints over an empty drop-down. */
QComboBox {{
    border: 0;
}}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: center right;
    width: {dropmarker_width}px;
    border: none;
    background: transparent;
}}
QComboBox::down-arrow {{
    image: none;
}}

QPushButton {{
    background: {styled_button["background"]};
    color: {styled_button["color"]};
    border: 0;
    margin: {_box(styled_button["margin"], rem_px)};
    padding: {_box(styled_button["padding"], rem_px)};
    min-width: {_px(button["min-width"], rem_px)}px;
}}
QPushButton:hover {{
    background: {styled_button_hover["background"]};
    color: {styled_button_hover["color"]};
}}
QPushButton:disabled {{
    color: {_faded(styled_button["color"], disabled_opacity)};
}}
QToolButton {{
    background: transparent;
    color: {button["color"]};
    border: 0;
    border-radius: {popup_box["border-radius"]};
    padding: 2px;
}}
QToolButton:hover {{
    background: {c["button"]};
}}
QToolButton:checked {{
    color: {checkbox_checked["color"]};
}}

QCheckBox {{
    background: transparent;
    color: {checkbox["color"]};
    padding: {_box(checkbox["padding"], rem_px)};
}}
QCheckBox:disabled {{
    color: {_faded(checkbox["color"], disabled_opacity)};
}}

/* pref-window.less (not part of the global skin snapshot):
   #pref-filter-textbox {{ border-radius: 0; margin: 0; margin-bottom: 1px }} */
QLineEdit#pref-filter-textbox {{
    border-radius: 0;
    margin: 0 0 1px 0;
}}
/* Dialog windows: the window's background shows through every box
   (koTransparent), group box bodies get their own. */
QDialog#prefWindow, QDialog[koDialog="true"] {{
    background: {dialog_root["background"]};
}}
QWidget[koTransparent="true"], QDialog#prefWindow QLabel, QDialog[koDialog="true"] QLabel {{
    background: transparent;
}}
/* toolkit checkbox/radio margin (xul.css), measured in Komodo's prefs */
QDialog#prefWindow QCheckBox, QDialog#prefWindow QRadioButton {{
    margin: 2px 0;
}}
QLabel[koCaption="true"] {{
    color: {caption_label["color"]};
    font-size: {caption_font.pixelSize()}px;
    font-weight: bold;
    padding: {" ".join(f"{p}px" for p in caption_pad)};
}}
QFrame[koGroupboxBody="true"] {{
    background: {dialog_groupbox_body["background"]};
    color: {dialog_groupbox_body["color"]};
}}
QFrame[koGroupboxBody="true"] QFrame[koGroupboxBody="true"] {{
    background: {dialog_nested_groupbox_body["background"]};
}}

QSplitter::handle, QMainWindow::separator {{
    background: {splitter["background-color"]};
    width: {_px(workspace_splitter["width"], rem_px)}px;
    height: {_px(workspace_splitter["width"], rem_px)}px;
}}

/* .workspace_splitter: transparent and pulled over the pane by its
   negative margin, so only its 1px border takes layout space. Qt's
   "tiny mode" keeps a few pixels around a 1px handle grabbable. */
QSplitter[koWorkspaceSplitter="true"]::handle {{
    background: {workspace_left_splitter["border-right"].split()[-1]};
    width: {workspace_net}px;
    height: {workspace_net}px;
}}

QTreeView, QTreeWidget, QListView {{
    background: {tree["background"]};
    border: 0;
    selection-background-color: {tree_selected["background"]};
    selection-color: {tree_selected["color"]};
}}
QTreeView[koBgTransparent="true"], QListView[koBgTransparent="true"] {{
    background: {tree_transparent["background"]};
}}
QWidget[koStatusToolbar="true"] {{
    background: {status_toolbar["background"]};
}}
QWidget[koStatusToolbar="true"] QLabel {{
    background: transparent;
}}
QHeaderView::section {{
    background: {tree_header["background"]};
    color: {root["color"]};
    border: 0;
    padding: 2px 4px;
}}
"""


def menu_spec(rem_px):
    """menu_style.MenuSpec from Komodo's menupopup rules."""
    from qtedit import icons
    from qtedit.skin.menu_style import MenuSpec

    rule = komodo_stylesheet().rule
    box = rule("menupopup > .popup-internal-box")
    border_width, _style, border_color = box["border"].split()
    item = rule("menuitem")
    menu_item = {**rule("menu, menuitem"), **rule("menupopup > menu, menupopup > menuitem")}
    active = rule('menupopup menuitem[_moz-menuactive="true"]')
    accel = rule(".menu-accel-container")
    arrow = rule("menu > .menu-right")
    checkbox = rule('menuitem[type="checkbox"] > .menu-iconic-checker')

    def content(selector):
        return icons.css_glyph(rule(selector)["content"])

    return MenuSpec(
        background=menu_item.get("background", box["background"]),
        border_color=border_color,
        border_width=_px(border_width, rem_px),
        radius=float(_px(box["border-radius"], rem_px)),
        color=item["color"],
        active_background=active["background"].replace("!important", "").strip(),
        active_color=active["color"].replace("!important", "").strip(),
        separator=rule("menupopup menuseparator")["background"],
        item_height=_px(menu_item.get("min-height", item.get("min-height")), rem_px),
        padding=_px(menu_item.get("padding", "0 6px").split()[1], rem_px),
        accel_opacity=float(accel["opacity"]),
        accel_margin=_px(accel["margin-left"], rem_px),
        disabled_opacity=float(rule('[disabled="true"]')["opacity"]),
        glyph_px=_px(arrow["font-size"], rem_px),
        glyph_color=rule("menu > .menu-right:before")["color"],
        arrow=content("menu > .menu-right:before"),
        checker_margin=_px(checkbox["margin-right"], rem_px),
        checkbox=(content('menuitem[type="checkbox"]:not([checked="true"]) > .menu-iconic-checker:before'),
                  content('menuitem[type="checkbox"][checked="true"] > .menu-iconic-checker:before')),
        radio=(content('menuitem[type="radio"]:not([checked="true"]) > .menu-iconic-checker:before'),
               content('menuitem[type="radio"][checked="true"] > .menu-iconic-checker:before')),
        dropmarker=content("dropmarker:before"),
        dropmarker_px=_px(rule("dropmarker")["font-size"], rem_px),
        dropmarker_color=rule("dropmarker:before")["color"],
        dropmarker_right=sum(menulist_metrics(rem_px)[k][1] for k in ("padding", "margin")),
        dropmarker_top=sum(menulist_metrics(rem_px)[k + "_top"] for k in ("padding", "margin")),
    )


def _dropmarker_width(rem_px):
    from qtedit import icons

    rule = komodo_stylesheet().rule
    font = QFont(icons.font_family())
    font.setPixelSize(_px(rule("dropmarker")["font-size"], rem_px))
    glyph = icons.css_glyph(rule("dropmarker:before")["content"])
    return int(QFontMetricsF(font).horizontalAdvance(glyph) + 0.999)


def menulist_metrics(rem_px):
    """A menulist's horizontal padding and margin (Menulist sizes itself
    like Gecko's nsMenuFrame::SizeToPopup)."""
    menulist = komodo_stylesheet().rule("menulist")
    padding = [int(p[:-2]) for p in _box(menulist["padding"], rem_px).split()]
    margin = [int(p[:-2]) for p in _box(menulist["margin"], rem_px).split()]
    return {"padding": (padding[3], padding[1]), "margin": (margin[3], margin[1]),
            "padding_top": padding[0], "margin_top": margin[0]}


def groupbox_metrics(rem_px):
    """Margins of a dialog's <groupbox> (layouts can't take them from QSS):
    `groupbox` padding left/right, the body's padding and margin-bottom.
    Komodo's prefs panels show no vertical groupbox padding, so neither
    do these."""
    rule = komodo_stylesheet().rule
    body = {**rule("groupbox .groupbox-body"), **rule(":root:not(#komodo_main):not(page) .groupbox-body")}
    padding = [int(p[:-2]) for p in _box(rule("groupbox")["padding"], rem_px).split()]
    top, right, bottom, left = (int(p[:-2]) for p in _box(body["padding"], rem_px).split())
    # In setContentsMargins() order: left, top, right, bottom.
    return {
        "padding": (padding[3], 0, padding[1], 0),
        "body_padding": (left, top, right, bottom),
        "body_margin_bottom": _px(body["margin-bottom"], rem_px),
    }


def control_spec(rem_px):
    """menu_style.ControlSpec from icons.less's checkbox and radio rules."""
    from qtedit import icons
    from qtedit.skin.menu_style import ControlSpec

    rule = komodo_stylesheet().rule
    spacer = rule("checkbox:not(.label-only) .checkbox-spacer-box")

    def content(selector):
        return icons.css_glyph(rule(selector)["content"])

    return ControlSpec(
        glyph_px=_px(spacer["font-size"], rem_px),
        color=rule("checkbox:not(.label-only) .checkbox-spacer-box:before")["color"],
        checkbox=(content('checkbox:not(.label-only):not([checked="true"]) .checkbox-spacer-box:before'),
                  content('checkbox:not(.label-only)[checked="true"] .checkbox-spacer-box:before')),
        checkbox_spacing=_px(spacer["margin-right"], rem_px),
        radio=(content('radio:not([selected="true"]) .radio-label-box:before'),
               content('radio[selected="true"] .radio-label-box:before')),
        radio_spacing=_px(rule("radio .radio-label")["margin-left"], rem_px),
        disabled_opacity=float(rule('[disabled="true"]')["opacity"]),
    )


def build_palette():
    """QPalette from Komodo's interface colors, for widgets/dialogs QSS
    doesn't reach (native dialogs, Scintilla's call-tips, ...)."""
    c = load_colors()
    palette = QPalette()
    roles = {
        QPalette.ColorRole.Window: "background",
        QPalette.ColorRole.WindowText: "foreground",
        QPalette.ColorRole.Base: "textbox",
        QPalette.ColorRole.AlternateBase: "background",
        QPalette.ColorRole.Text: "textbox-foreground",
        QPalette.ColorRole.Button: "button",
        QPalette.ColorRole.ButtonText: "button-foreground",
        QPalette.ColorRole.Highlight: "selected",
        QPalette.ColorRole.HighlightedText: "selected-foreground",
        QPalette.ColorRole.ToolTipBase: "contrast",
        QPalette.ColorRole.ToolTipText: "foreground",
        QPalette.ColorRole.PlaceholderText: "caption",
    }
    for role, name in roles.items():
        palette.setColor(role, QColor(c[name]))
    return palette


def _fc_lines(*args):
    try:
        out = subprocess.run(["fc-list" if args[0] != "match" else "fc-match", *args[1:]],
                             capture_output=True, text=True, timeout=5,
                             creationflags=shell.NO_WINDOW).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return [line for line in out.splitlines() if line.strip()]


def gecko_ui_font(font):
    """The UI font Komodo actually gets for the desktop font. Its Gecko
    (2015, before variable font support arrived in Firefox 62) can't use a
    family that only ships as variable font files, such as Ubuntu Sans on
    Ubuntu 24.04+, and falls back to fontconfig's sans-serif: measured
    against a Komodo 12.10 screenshot, its menu and tab labels are Noto
    Sans, not Ubuntu Sans."""
    family = font.family()
    files = set(_fc_lines("list", "--format", "%{file}\n", f":family={family}"))
    variable = set(_fc_lines("list", "--format", "%{file}\n", f":family={family}:variable=true"))
    result = QFont(font)
    # Pixel-compared with the screenshot, Komodo's labels are fully hinted
    # (integer glyph advances); Qt's default leaves them fractional and
    # ~2% wider.
    result.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
    if not files or not files <= variable:
        return result
    fallback = _fc_lines("match", "--format", "%{family[0]}\n", "sans-serif:variable=false")
    if fallback:
        # setFamilies, not setFamily: a copied font's families() list wins.
        result.setFamilies([fallback[0]])
    return result


# Classes the platform theme gives fonts of their own
# (QApplicationPrivate::initializeWidgetFontHash); those win over the app
# font, so each gets the UI font too.
_THEMED_FONT_CLASSES = (
    "QMenu", "QMenuBar", "QMenuItem", "QMessageBox", "QLabel", "QTipLabel", "QStatusBar",
    "QMdiSubWindowTitleBar", "QDockWidgetTitle", "QPushButton", "QCheckBox", "QRadioButton",
    "QToolButton", "QAbstractItemView", "QListView", "QHeaderView", "QComboMenuItem",
    "QComboLineEditFont", "QLineEdit", "QComboBox",
)


_desktop = None


def _desktop_fonts(app):
    """The desktop's font and its per-class point sizes, as they were
    before the first apply() (later calls would see qtedit's own)."""
    global _desktop
    if _desktop is None:
        _desktop = (QFont(app.font()),
                    {name: QApplication.font(name).pointSizeF() for name in _THEMED_FONT_CLASSES})
    return _desktop


def _font_px(font, app):
    px = font.pixelSize()
    if px <= 0:
        px = font.pointSizeF() * app.primaryScreen().logicalDotsPerInch() / 72
    return px


def apply(app, prefs=None):
    """Style a QApplication like Komodo. Uses the app font as 1rem, the
    same way Gecko resolves Komodo's `font: message-box` root font; the
    interface font prefs (skin/interface.py) can change its family and
    size. Can be called again after those prefs change."""
    # Komodo draws its own chrome (-moz-appearance: none throughout), so
    # start from Qt's neutral Fusion style rather than the desktop theme.
    app.setStyle("Fusion")
    app.setPalette(build_palette())
    desktop_font, themed_sizes = _desktop_fonts(app)
    ui_font = gecko_ui_font(desktop_font)
    desktop_px = _font_px(ui_font, app)
    scale = 1.0
    if prefs is not None:
        from qtedit.skin import interface
        family, px = interface.font_settings(prefs, ui_font.family(), desktop_px)
        if family:
            ui_font.setFamilies([family])
        if abs(px - desktop_px) > 0.01:
            scale = px / desktop_px
            ui_font.setPixelSize(max(1, round(px)))
    # The app font keeps default hinting: Scintilla's Qt layer builds every
    # editor font from a default-constructed QFont (= the app font), and
    # full hinting there changes the code text and its line height
    # (DejaVu Sans Mono 11pt: 14 + 4 instead of 13.92 + 3.53). Widgets get
    # the hinted UI font through the "QWidget" class entry below.
    app_font = QFont(ui_font)
    app_font.setHintingPreference(QFont.HintingPreference.PreferDefaultHinting)
    app.setFont(app_font)
    rem_px = _font_px(ui_font, app)
    global _rem_px
    _rem_px = rem_px
    # Komodo's popup menus and check/radio glyphs, drawn below the
    # stylesheet (menu_style.py).
    from qtedit.skin.menu_style import KomodoMenuStyle
    global _menu_style
    _menu_style = KomodoMenuStyle(menu_spec(rem_px), QStyleFactory.create("Fusion"), control_spec(rem_px))
    app.setStyle(_menu_style)
    app.setStyleSheet(build_qss(rem_px, QFontMetrics(ui_font).height()))
    # After setStyleSheet(), which resets the per-class font table.
    QApplication.setFont(ui_font, "QWidget")
    dpi = app.primaryScreen().logicalDotsPerInch()
    for class_name in _THEMED_FONT_CLASSES:
        font = QFont(ui_font)
        themed_size = themed_sizes.get(class_name, 0)
        if themed_size > 0:
            if scale == 1.0:
                font.setPointSizeF(themed_size)
            else:  # the interface font size scales the themed ones too
                font.setPixelSize(max(1, round(themed_size * dpi / 72 * scale)))
        QApplication.setFont(font, class_name)
