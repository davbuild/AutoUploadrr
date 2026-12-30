// Puts the Swagger UI files in dist/docs-assets so the API documentation page needs no CDN (the panel's security policy only allows its own files).
import { copyFileSync, existsSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const from = join(root, "node_modules", "swagger-ui-dist");
const to = join(root, "dist", "docs-assets");
mkdirSync(to, { recursive: true });
for (const file of ["swagger-ui-bundle.js", "swagger-ui.css", "favicon-32x32.png"]) {
  if (!existsSync(join(from, file))) throw new Error(`swagger-ui-dist has no ${file}`);
  copyFileSync(join(from, file), join(to, file));
}
console.log("Swagger UI copied to dist/docs-assets");
