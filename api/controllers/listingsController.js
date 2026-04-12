"use strict";

const fs = require("fs");
const path = require("path");

const LISTINGS_PATH = path.join(__dirname, "..", "listings.json");

const DEFAULT_PAGE = 1;
const DEFAULT_LIMIT = 10;
const MAX_LIMIT = 100;

function readListingsFile() {
  if (!fs.existsSync(LISTINGS_PATH)) {
    return { ok: true, data: [], reason: "missing" };
  }
  let raw;
  try {
    raw = fs.readFileSync(LISTINGS_PATH, { encoding: "utf8" });
  } catch {
    return { ok: false, error: "read_failed" };
  }
  if (!raw.trim()) {
    return { ok: true, data: [], reason: "empty" };
  }
  let parsed;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return { ok: false, error: "invalid_json" };
  }
  if (!Array.isArray(parsed)) {
    return { ok: false, error: "invalid_shape" };
  }
  return { ok: true, data: parsed, reason: null };
}

function parsePositiveInt(value, fallback) {
  if (value === undefined || value === null || value === "") {
    return fallback;
  }
  const n = Number.parseInt(String(value), 10);
  if (!Number.isFinite(n) || n < 1) {
    return fallback;
  }
  return n;
}

function parseOptionalNumber(value) {
  if (value === undefined || value === null || value === "") {
    return null;
  }
  const n = Number(String(value).trim());
  if (!Number.isFinite(n)) {
    return null;
  }
  return n;
}

function parseLocationFilter(value) {
  if (value === undefined || value === null) {
    return null;
  }
  const s = String(value).trim();
  if (!s) {
    return null;
  }
  return s;
}

function isValidListingRow(row) {
  return (
    row &&
    typeof row === "object" &&
    typeof row.title === "string" &&
    typeof row.link === "string" &&
    (row.price === null || typeof row.price === "number") &&
    typeof row.location === "string"
  );
}

function normalizeRows(rows) {
  const out = [];
  for (const row of rows) {
    if (!isValidListingRow(row)) {
      continue;
    }
    out.push({
      title: row.title,
      price: row.price === undefined ? null : row.price,
      location: row.location || "",
      link: row.link,
    });
  }
  return out;
}

function getListings(req, res) {
  const fileResult = readListingsFile();
  if (!fileResult.ok) {
    if (fileResult.error === "invalid_json" || fileResult.error === "invalid_shape") {
      return res.status(500).json({ error: "Listings file is not a valid JSON array" });
    }
    return res.status(500).json({ error: "Unable to read listings file" });
  }

  let rows = normalizeRows(fileResult.data);

  const minPrice = parseOptionalNumber(req.query.minPrice);
  const maxPrice = parseOptionalNumber(req.query.maxPrice);
  const locationFilter = parseLocationFilter(req.query.location);

  if (minPrice !== null) {
    rows = rows.filter((r) => r.price !== null && r.price >= minPrice);
  }
  if (maxPrice !== null) {
    rows = rows.filter((r) => r.price !== null && r.price <= maxPrice);
  }
  if (locationFilter !== null) {
    const needle = locationFilter.toLowerCase();
    rows = rows.filter((r) => r.location.toLowerCase().includes(needle));
  }

  const total = rows.length;
  const page = parsePositiveInt(req.query.page, DEFAULT_PAGE);
  let limit = parsePositiveInt(req.query.limit, DEFAULT_LIMIT);
  if (limit > MAX_LIMIT) {
    limit = MAX_LIMIT;
  }

  const start = (page - 1) * limit;
  const results = start >= total ? [] : rows.slice(start, start + limit);

  return res.json({
    total,
    page,
    limit,
    results,
  });
}

module.exports = {
  getListings,
  readListingsFile,
  parsePositiveInt,
  parseOptionalNumber,
};
