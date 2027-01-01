// Index the app and its bundled plugins for one fetchNpmDeps download. This
// synthetic lock is only for fetching: npm ci uses each original lock unchanged.
import fs from "node:fs";
import path from "node:path";

const read = (file) => JSON.parse(fs.readFileSync(file, "utf8"));
// plugins:setup also prepares ui-showcase for the project's type check.
const plugins = fs
  .readdirSync("plugins")
  .filter((id) => fs.existsSync(`plugins/${id}/package.json`))
  .sort();
const packages = { "": {} };
const integrity = new Map();
for (const dir of [".", ...plugins.map((id) => `plugins/${id}`)]) {
  const lock = read(path.join(dir, "package-lock.json"));
  for (const [name, pkg] of Object.entries(lock.packages)) {
    if (!pkg.resolved || pkg.link) continue;
    if (pkg.os && !pkg.os.includes(process.platform)) continue;
    if (pkg.cpu && !pkg.cpu.includes(process.arch)) continue;
    if (
      !pkg.integrity ||
      !pkg.resolved.startsWith("https://registry.npmjs.org/")
    ) {
      throw new Error(`Unpinned npm dependency: ${dir}/${name}`);
    }
    const previous = integrity.get(pkg.resolved);
    if (previous && previous !== pkg.integrity)
      throw new Error(`Integrity mismatch for ${name}`);
    if (previous) continue;
    integrity.set(pkg.resolved, pkg.integrity);
    packages[path.join(dir, name)] = pkg;
  }
}
console.log(
  JSON.stringify({ name: "learnharness", lockfileVersion: 3, packages }),
);
