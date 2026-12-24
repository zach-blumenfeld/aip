// A plain web server for the hosted console's e2e (hosted.spec.ts): the folder `aip-console --static` wrote,
// served under a path of its own, the way a team's web server would host it. Nothing else: no launcher, no
// /console/* endpoint, no `aip`.
//
//   node e2e/static.mjs DIR PORT [PREFIX]     DIR at http://localhost:PORT/PREFIX/ (default PREFIX: /)
import { existsSync, readFileSync, statSync } from "node:fs";
import { createServer } from "node:http";
import path from "node:path";

const [dir, port, prefix = "/"] = process.argv.slice(2);
const root = path.resolve(dir);
const under = `/${prefix.replace(/^\/+|\/+$/g, "")}/`.replace("//", "/");
const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
                ".json": "application/json", ".svg": "image/svg+xml" };

createServer((req, res) => {
  const pathname = decodeURIComponent(new URL(req.url, "http://static").pathname);
  const rel = pathname.startsWith(under) ? pathname.slice(under.length) || "index.html" : null;
  const file = rel === null ? null : path.resolve(root, rel);
  if (file === null || !file.startsWith(root + path.sep) || !existsSync(file) || !statSync(file).isFile()) {
    res.writeHead(404, { "Content-Type": "text/plain" });
    return res.end(`no file ${pathname}\n`);
  }
  res.writeHead(200, { "Content-Type": TYPES[path.extname(file)] ?? "application/octet-stream", "Cache-Control": "no-store" });
  res.end(readFileSync(file));
}).listen(Number(port), "127.0.0.1", () => console.log(`static: ${root} at http://localhost:${port}${under}`));
