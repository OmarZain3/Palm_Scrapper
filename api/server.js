"use strict";

const express = require("express");
const cors = require("cors");
const listingsRouter = require("./routes/listings");

const app = express();
const PORT = Number.parseInt(process.env.PORT || "3000", 10);

app.disable("x-powered-by");
app.use(cors());
app.use(express.json());

app.get("/health", (_req, res) => {
  res.json({ ok: true });
});

app.use("/api", listingsRouter);

app.use((_req, res) => {
  res.status(404).json({ error: "Not found" });
});

app.use((err, _req, res, _next) => {
  console.error(err);
  res.status(500).json({ error: "Internal server error" });
});

app.listen(PORT, () => {
  console.log(`Listening on http://localhost:${PORT}`);
});
