// Compile Komodo's skin LESS files with Komodo's own less.js (LESS 1.4.1
// as Komodo patched it, contrib/smallstuff/less.js), the way
// library/less.js does inside Komodo: chrome://komodo/skin/... resolves to
// src/chrome/komodo/skin, chrome://<module>/skin/... to that module's skin,
// resource://profile/... to the directory with the generated colors.less.
//
// usage: node compile.js <komodo root> <profile dir> <out dir> <href>=<name>...
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const [root, profile, outDir, ...jobs] = process.argv.slice(2);

function resolve(uri) {
  let m;
  if ((m = uri.match(/^chrome:\/\/komodo\/skin\/(.*)$/)))
    return path.join(root, "src", "chrome", "komodo", "skin", m[1]);
  if ((m = uri.match(/^chrome:\/\/([\w-]+)\/skin\/(.*)$/)))
    return path.join(root, "src", "modules", m[1], "skin", m[2]);
  if ((m = uri.match(/^resource:\/\/profile\/(.*)$/)))
    return path.join(profile, m[1]);
  if (uri.startsWith("file://"))
    return uri.slice(7);
  return uri;
}

function read(href) {
  try {
    return fs.readFileSync(resolve(href), "utf8");
  } catch (e) {
    return "";  // a missing import is empty, as in Komodo
  }
}

const ctx = {console, setTimeout, clearTimeout};
function parseEnv(href, data, base) {
  const env = new ctx.less.tree.parseEnv(base || {});
  env.contents = {[href]: data};
  env.files = env.files || {};
  env.sheet = {href};
  env.paths = [href.replace(/[^/]*$/, "")];
  env.strictImports = false;
  env.dumpLineNumbers = false;
  env.currentFileInfo = Object.assign({}, (base && base.currentFileInfo) || {},
    {filename: href, currentDirectory: href.replace(/[^/]*$/, ""), rootpath: "",
     entryPath: href.replace(/[^/]*$/, "")});
  return env;
}

// What less.Parser.importer calls in Komodo's less.js.
ctx.koLess = {
  addToHierarchy() {},
  loadSheet(sheetEnv, callback) {
    const href = sheetEnv.href || sheetEnv.filename;
    const data = read(href);
    new ctx.less.Parser(parseEnv(href, data, sheetEnv)).parse(
      data, (e, tree) => callback(e, tree, data, sheetEnv, null, href));
  },
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(path.join(__dirname, "less.js"), "utf8") + "\nthis.less = less;", ctx);

let failed = false;
for (const job of jobs) {
  const [href, name] = job.split("=");
  const data = read(href);
  new ctx.less.Parser(parseEnv(href, data)).parse(data, (e, tree) => {
    if (e) {
      failed = true;
      console.error(`${href}: ${e.message || e} (${e.filename}:${e.line})`);
      return;
    }
    fs.writeFileSync(path.join(outDir, name), tree.toCSS());
  });
}
process.on("exit", () => { if (failed) process.exitCode = 1; });
