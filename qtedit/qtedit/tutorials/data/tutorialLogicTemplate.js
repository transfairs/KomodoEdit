// Sample content, edit, delete, do whatever you like
//
// qtedit reads this logic but does not run it as JavaScript. In each
// this.name = function () {...} it does these calls (with literal
// arguments), in order:
//   ko.uilayout.ensureTabShown("placesViewbox")      show a widget
//   require("tutorials").logicCallout("myCallout")   call out a callout
//   require("tutorials").logicCallback("other")      run another function
//   ko.commands.doCommand("cmd_new")                 run a command
//   ko.browse.openUrlInDefaultBrowser("https://..")  open a web page
//   ko.open.URI("/path/to/file")                     open a file
//   alert("Some text")                               show a message
//   require("tutorials").nextStep() / .prevStep() / .close()
// A validation function named in Validate runs only if qtedit knows it
// (the bundled tutorials' validateFileOpen, validateHasProject, ...).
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