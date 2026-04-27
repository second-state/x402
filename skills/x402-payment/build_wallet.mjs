import { build } from "esbuild";

await build({
  entryPoints: ["wallet_entry.js"],
  bundle: true,
  outfile: "dist/wallet.bundle.js",
  format: "esm",
  platform: "browser",
  target: "es2020",
  minify: false,
  sourcemap: true,
});

console.log("Built dist/wallet.bundle.js");
