#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Centralized path and environment configuration for ZYCG v2."""
import os

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("ZYCG_DATA_DIR", os.path.join(ROOT_DIR, "data"))
OUT_DIR = os.environ.get("ZYCG_OUT_DIR", os.path.join(ROOT_DIR, "outputs"))
WEB_DIR = os.path.join(ROOT_DIR, "web")
VENDOR_DIR = os.path.join(ROOT_DIR, "vendor")
DB_PATH = os.path.join(DATA_DIR, "zycg.db")
PAGES_DIR = os.path.join(DATA_DIR, "pages_cache")

# Reuse existing details_cache if local one doesn't exist
_LOCAL_DETAIL = os.path.join(DATA_DIR, "details_cache")
_LEGACY_DETAIL = "/Users/waterfly/WorkBuddy/2026-06-18-21-04-14/zycg_stats/data/details_cache"
DETAIL_DIR = os.environ.get(
    "ZYCG_DETAIL_DIR",
    _LOCAL_DETAIL if os.path.isdir(_LOCAL_DETAIL) else _LEGACY_DETAIL,
)


def ensure_dirs():
    for d in (DATA_DIR, OUT_DIR, PAGES_DIR):
        os.makedirs(d, exist_ok=True)
