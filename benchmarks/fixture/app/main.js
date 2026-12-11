"use strict";

const http = require("node:http");
const limit = 8192;
const invalid = {error: "invalid_items"};

function reply(response, status, body) {
  const document = JSON.stringify(body);
  response.writeHead(status, {"Content-Type": "application/json",
    "Content-Length": Buffer.byteLength(document)});
  response.end(document);
}

const service = http.createServer(async (request, response) => {
  if (request.method === "GET" && request.url === "/health") {
    return reply(response, 200, {status: "ok"});
  }
  if (request.method !== "POST" || request.url !== "/total") {
    return reply(response, 404, {error: "not_found"});
  }
  const chunks = [];
  let size = 0;
  let oversize = false;
  try {
    for await (const chunk of request) {
      size += chunk.length;
      if (size > limit) oversize = true;
      if (!oversize) chunks.push(chunk);
    }
    if (oversize) return reply(response, 400, invalid);
    const {items} = JSON.parse(Buffer.concat(chunks).toString("utf8"));
    if (!Array.isArray(items) || !items.length || items.some(amount =>
      !Number.isSafeInteger(amount) || amount < 0)) return reply(response, 400, invalid);
    const total = items.reduce((sum, amount) => sum + amount, 0);
    if (!Number.isSafeInteger(total)) return reply(response, 400, invalid);
    return reply(response, 200, {total});
  } catch {
    return reply(response, 400, invalid);
  }
});
service.listen(8080, "0.0.0.0");
