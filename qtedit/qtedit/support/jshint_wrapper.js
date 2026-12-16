// Komodo's support/lint/javascript/lintWrapper.js for Node.js:
//   node jshint_wrapper.js <jshint.js> [option[=value]]...
// runs JSHint on stdin with Komodo's default options plus the given ones
// and prints its errors as JSON ([{line, character, reason, code}]).
// Values are JavaScript, as Komodo eval'd them (true, 5, ['$']); one
// that does not evaluate stays a string.
const fs = require("fs");
const vm = require("vm");

const [jshintPath, ...args] = process.argv.slice(2);
const options = {rhino: true, forin: true, passfail: false};
for (const arg of args) {
    const i = arg.indexOf("=");
    if (i == -1) {
        options[arg] = true;
        continue;
    }
    let value = arg.slice(i + 1);
    try {
        value = vm.runInNewContext("(" + value + ")");
    } catch (ex) {
        // a plain string
    }
    options[arg.slice(0, i)] = value;
}
// The bundled jshint.js is the browser build: it declares a global JSHINT.
vm.runInThisContext(fs.readFileSync(jshintPath, "utf8"), {filename: jshintPath});
const input = fs.readFileSync(0, "utf8");
JSHINT(input, options);
process.stdout.write(JSON.stringify(JSHINT.errors.filter(Boolean).map(
    e => ({line: e.line, character: e.character, reason: e.reason, code: e.code}))));
