// Sample content, edit, delete, do whatever you like
//
// qtedit runs this logic as JavaScript, as Komodo did: a module whose
// exports are the functions below. Besides plain JavaScript it has
//   require("tutorials")        logicCallout, logicCallback, nextStep,
//                               prevStep, close, _getActive().step
//   require("ko/windows")       getMain() (w.ko, w.require), getMostRecent()
//   require("ko/dom") / $()     $("#id").visible(), .attr(), .length
//   require("ko/views"), ko.views.manager.currentView.scimoz (the editor)
//   ko.uilayout.ensureTabShown, ko.commands.doCommand, ko.open.URI,
//   ko.browse.openUrlInDefaultBrowser, ko.prefs, alert, confirm,
//   setTimeout, require("ko/dialogs"), require("notify/notify")
// Errors are shown as notifications with their line. XPCOM and DOM
// nodes beyond these are not available.
(function() {
    
    /**
     * Called when the tutorial starts, right after the tutorial panel
     * is initialized but before the first step is rendered
     */
    this.start = function() {}
    
    /**
     * Called before the step is changed, you can get the current step
     * with require("tutorials")._getActive().step.
     *
     * Steps are always incremental. To go back a step the active step
     * counter is decreased and then this function gets called.
     * 
     * @returns {Boolean} Returning false stops execution
     */
    this.preStep = function() {}
    
    /**
     * Called after a step has changed.
     *
     * See this.preStep() for further details
     */
    this.step = function() {}
    
    /**
     * Called before the tutorial is closed and the tutorial ends.
     * 
     * @returns {Boolean} Returning false stops execution
     */
    this.preClose = function() {}
    
    /**
     * Called after the tutorial is closed.
     *
     * See this.preClose() for further details.
     */
    this.close = function() {}
    
    /**
     * A custom validation function that can be hooked up in
     * your tutorial meta information.
     * 
     * @returns {Boolean|String} Return true to pass, anything else to fail
     *
     * If you return a string it will be used as the error message.
     */
    // this.myValidationFunction = function() {}
    
    /**
     * Custom callback function, can be used in markdown
     */
    this.myCallback = function() { window.alert("My callback!"); }
    
}).apply(module.exports);