"use strict";

const express = require("express");
const { getListings } = require("../controllers/listingsController");

const router = express.Router();

router.get("/listings", getListings);

module.exports = router;
