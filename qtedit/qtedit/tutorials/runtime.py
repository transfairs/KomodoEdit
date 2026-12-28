"""A running tutorial (tutorials.js start, nextStep, prevStep,
validateStep, close, nextTip, logicCallback, logicCallout): the steps,
their success pages, validation, the logic and the tips, without the
widgets (the panel shows what this says; the host is the window). The
logic is JavaScript, loaded and called through logic.py: its hooks,
callbacks and validators run with Komodo's semantics (true or a message
from a validator, false from a hook vetoes) and its errors become
notifications.

Steps are 1-based as in Komodo (`step`); a step with a "Success" text
shows it as a page of its own after the step passed ("isSuccessStep"),
before the next step. The last page's button is Finish, which ends the
tutorial.

Komodo bugs not copied:
- starting a tutorial while one ran started it even when the running
  one's preClose vetoed closing it.
- "Continue Anyway" asked "... continue anway?".
- Previous from a step re-ran the validation of the step before it and
  the logic's preStep; it just goes back now (preStep is for going on).
- docking, undocking or turning the panel re-created it, which ran the
  logic's start and preStep again and re-validated; the panel moves and
  the tutorial stays where it was.
- logicCallout's message for a missing callout named the window
  ("<window name> missing from callouts"); it names the callout.
- "Give me another Tip!" never showed (it was visibility: hidden and
  .show() only set display), so only the first tip could be had.
"""
import copy
import logging

from qtedit.tutorials import logic as logic_mod
from qtedit.tutorials import markdown, meta
from qtedit.tutorials.yamlish import JsRegExp

log = logging.getLogger("qtedit.tutorials")

NOT_COMPLETED = "You did not complete the required task."
FORCE_PROMPT = ("Are you sure you want to continue anyway? This tutorial may not work properly if you do "
                "not properly follow the tasks given.")
LOGIC_FAILED = "Could not load the logic for {title}, this tutorial may not work properly."
NO_LOGIC = "This tutorial is missing logic, it cannot handle your link."
MISSING_METHOD = "{name} missing from tutorial logic."
MISSING_CALLOUT = "{name} missing from callouts."
NOT_VISIBLE = "The required element is not visible, please enable it."
LOGIC_ERROR = "Error running {name}: {error}"


class Tutorial:
    """`host` is the window adapter (host.py); `view` gets
    show_page(page) and show_validation(message or None) calls (the
    panel), or is None."""

    def __init__(self, options, host, view=None):
        self.opts = copy.deepcopy(options)
        self.title = self.opts.get("title") or meta.DEFAULTS["title"]
        self.host = host
        self.view = view
        self.step = 0
        self.is_success_step = False
        self.finished = False
        self.closed = False
        self.tips_shown = 0
        self.validation = None  # the message shown, else None
        self.logic = logic_mod.Logic()
        if self.opts.get("logic", "").strip():
            try:
                self.logic = logic_mod.load(self, self.opts["logic"])
            except Exception as exc:  # noqa: BLE001 - a broken logic must not stop the tutorial
                log.warning("failed to load logic: %s", exc)
                host.notify(f"{LOGIC_FAILED.format(title=self.title)} {exc}", priority="error")

    # -- convenience ------------------------------------------------------------------

    @property
    def steps(self):
        return self.opts["steps"]

    @property
    def placement(self):
        return self.opts.get("placement", "docked")

    @property
    def orientation(self):
        return self.opts["placementOptions"].get("orientation", "vertical")

    def current(self):
        return self.steps[self.step - 1] if 0 < self.step <= len(self.steps) else None

    # -- the logic ------------------------------------------------------------------

    def _run(self, name, *args):
        """logic[name](...args): (True, its result), or (False, the error
        message) after a notification about the error."""
        try:
            return True, self.logic.call(name, *args)
        except Exception as exc:  # noqa: BLE001 - reported like Komodo's
            log.warning("Error while calling %s on tutorial logic, tutorial: %s: %s", name, self.title, exc)
            message = LOGIC_ERROR.format(name=name, error=exc)
            self.host.notify(message, priority="error")
            return False, message

    def _hook(self, name, *args):
        """Runs a lifecycle hook; False if it returned false (a hook that
        threw is reported and does not veto)."""
        if not self.logic.defines(name):
            return True
        ok, result = self._run(name, *args)
        return not (ok and result is False)

    def logic_callback(self, name):
        """logicCallback: a [label][callback:name] link; True if it ran."""
        if not self.logic:
            self.host.notify(NO_LOGIC, priority="error")
            return False
        if name not in self.logic:
            self.host.notify(MISSING_METHOD.format(name=name), priority="error")
            return False
        ok, _result = self._run(name)
        return ok

    def logic_callout(self, callout):
        """logicCallout: a callout of the meta ("name") or a dict with
        element, message and fail."""
        if not isinstance(callout, dict):
            callouts = self.opts.get("callouts") or {}
            if callout not in callouts or not isinstance(callouts[callout], dict):
                self.host.notify(MISSING_CALLOUT.format(name=callout), priority="error")
                return False
            callout = callouts[callout]
        element = self.host.find_element(str(callout.get("element", "")))
        if element is None or not self.host.element_visible(element):
            self.host.notify(str(callout.get("fail") or NOT_VISIBLE), priority="error", interact=True)
            return False
        self.host.callout(element, str(callout.get("message") or ""))
        return True

    # -- the steps --------------------------------------------------------------------

    def start(self):
        """onPanelReady: the logic's start, then the first step."""
        self._hook("start")
        self.next_step()

    def validate_step(self):
        """validateStep: True, or the step's failure is shown."""
        self._set_validation(None)
        step = self.current()
        if step is None or "validate" not in step or step.get("valid"):
            return True
        value = self.host.editor_text()
        check = step["validate"]
        if isinstance(check, JsRegExp):
            result = check.search(value)
        elif isinstance(check, str):
            if check in self.logic:
                _ok, result = self._run(check, value)
                if isinstance(result, str):
                    result = markdown.rewrite_links(result)
            else:
                result = check in value
        else:
            result = False
        if result is True:
            return True
        message = NOT_COMPLETED
        if isinstance(result, str):
            message = result
        elif step.get("validateMessage"):
            message = str(step["validateMessage"])
        self._set_validation(message)
        return False

    def _set_validation(self, message):
        self.validation = message
        if self.view is not None:
            self.view.show_validation(message)

    def next_step(self, force=False):
        """nextStep: on to the success page or next step; past the last
        page the tutorial ends."""
        if self.closed:
            return
        if not self._hook("preStep"):
            return
        if not force and not self.validate_step():
            return
        if force and not self.host.confirm(FORCE_PROMPT):
            return
        step = self.current()
        if step is not None and not self.is_success_step:
            step["valid"] = True
        if step is not None and not self.is_success_step and step.get("success") is not None:
            self.is_success_step = True
        else:
            if self.step >= len(self.steps):
                self.finished = True
                self.close()
                return
            self.step += 1
            self.is_success_step = False
        self._entered()

    def prev_step(self):
        """prevStep: from a success page back to its step, else to the
        step before."""
        if self.closed:
            return
        if self.is_success_step:
            self.is_success_step = False
        elif self.step > 1:
            self.step -= 1
        else:
            return
        self._entered()

    def _entered(self):
        self.tips_shown = 0
        self._set_validation(None)
        self.show()
        self._hook("step", self.step)

    def page(self):
        """What the panel shows: a dict with the step, the texts as
        HTML (markdown.Rendered) and the buttons."""
        step = self.current() or {}
        final = self.step == len(self.steps) and (self.is_success_step or step.get("success") is None)
        hide = bool(self.opts.get("hideButtons"))
        page = {
            "title": str(step.get("title") or ""),
            "number": self.step,
            "count": len(self.steps),
            "success": self.is_success_step,
            "final": final,
            "prev": not hide and (self.step > 1 or self.is_success_step),
            "next": not hide,
            "tips_shown": self.tips_shown,
            "tips_left": 0,
        }
        render = self.render
        if self.is_success_step:
            page["success_html"] = render(step.get("success"))
        else:
            page["summary"] = render(step.get("summary")) if step.get("summary") else None
            page["task"] = render(step.get("task")) if step.get("task") else None
            tips = step.get("tips") or []
            page["tips"] = [render(tip) for tip in tips]
            page["tips_left"] = len(tips) - self.tips_shown
        return page

    def render(self, text):
        return markdown.parse_markdown(text, self.host.grab_element, self.host.icon_image)

    def show(self):
        if self.view is not None:
            self.view.show_page(self.page())

    def next_tip(self):
        """nextTip: one more tip shown."""
        step = self.current() or {}
        if self.tips_shown < len(step.get("tips") or []):
            self.tips_shown += 1
            self.show()
            if self.validation and self.view is not None:
                self.view.show_validation(self.validation)

    def close(self):
        """close: unless the logic's preClose vetoes; True if closed."""
        if self.closed:
            return True
        if not self._hook("preClose"):
            return False
        self.closed = True
        self.host.close_callout()
        if self.view is not None:
            self.view.tutorial_closed(self)
        self._hook("close")
        return True
